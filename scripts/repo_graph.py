#!/usr/bin/env python3
"""Deterministic, dependency-free repository architecture graph.

The SQLite database is a disposable cache.  Every relationship retains a
file:line evidence pointer, so consumers can distinguish facts from guesses.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

VERSION = "1"
DEFAULT_DB = ".repo-graph/graph.db"
NODE_KINDS = {"repo", "service", "component", "endpoint", "table", "datastore", "topic"}
EDGE_KINDS = {"PART_OF", "EXPOSES", "CALLS", "READS", "WRITES", "PERSISTS_TO", "PRODUCES_TO", "CONSUMES_FROM", "REFERENCES", "DEFINES", "OWNS", "TOUCHED_BY"}
SOURCE_EXTS = {".go", ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".yaml", ".yml", ".toml", ".properties", ".env"}
IGNORED_PARTS = {".git", ".repo-graph", "node_modules", "vendor", "__pycache__", ".next", "out", "dist", "build", "coverage", ".venv", "venv", ".pytest_cache", ".mypy_cache", "artifacts"}
HISTORICAL_PREFIXES = ("docs/superpowers/", "docs/handoff/", "docs/reports/")

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS repositories(id INTEGER PRIMARY KEY, root TEXT UNIQUE NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY, repository_id INTEGER NOT NULL REFERENCES repositories(id), started_at TEXT NOT NULL, finished_at TEXT, mode TEXT NOT NULL, granularity TEXT NOT NULL, commit_sha TEXT, fingerprint TEXT, dirty INTEGER NOT NULL, changed_files INTEGER NOT NULL DEFAULT 0, removed_files INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, repository_id INTEGER NOT NULL REFERENCES repositories(id), path TEXT NOT NULL, sha256 TEXT NOT NULL, last_seen_scan INTEGER NOT NULL REFERENCES scans(id), UNIQUE(repository_id,path));
CREATE TABLE IF NOT EXISTS nodes(id INTEGER PRIMARY KEY, repository_id INTEGER NOT NULL REFERENCES repositories(id), key TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, UNIQUE(repository_id,key));
CREATE TABLE IF NOT EXISTS edges(id INTEGER PRIMARY KEY, repository_id INTEGER NOT NULL REFERENCES repositories(id), src_node INTEGER NOT NULL REFERENCES nodes(id), dst_node INTEGER NOT NULL REFERENCES nodes(id), kind TEXT NOT NULL, file_id INTEGER REFERENCES files(id) ON DELETE CASCADE, evidence TEXT NOT NULL, extractor TEXT NOT NULL, source TEXT NOT NULL, confidence REAL NOT NULL, commit_sha TEXT, fingerprint TEXT, last_seen TEXT NOT NULL, UNIQUE(repository_id,src_node,dst_node,kind,evidence,extractor));
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src_node);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_node);
CREATE INDEX IF NOT EXISTS idx_edges_file ON edges(file_id);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
"""

@dataclass(frozen=True)
class Fact:
    src_kind: str; src_name: str; edge: str; dst_kind: str; dst_name: str
    line: int; extractor: str; confidence: float = 1.0

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def git(root: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=root, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""

def repository_state(root: Path) -> tuple[str, str, bool]:
    commit = git(root, "rev-parse", "HEAD") or "unversioned"
    status = git(root, "status", "--porcelain=v1", "--untracked-files=all")
    fingerprint = hashlib.sha256((commit + "\0" + status).encode()).hexdigest()
    return commit, fingerprint, bool(status)

def eligible(rel: str) -> bool:
    p = Path(rel)
    if any(part in IGNORED_PARTS for part in p.parts): return False
    if rel.startswith(HISTORICAL_PREFIXES): return False
    if rel.startswith("docs/") or rel.endswith((".md", ".html", ".pdf", ".docx")): return False
    if rel.startswith("tests/") or "/testdata/" in rel: return False
    if any(part in {"e2e", "test", "tests"} for part in p.parts): return False
    if p.name.endswith("_test.go") or ".test." in p.name or ".spec." in p.name: return False
    if p.name.startswith(".env") and p.name not in {".env.example", ".env.local.example"}: return False
    return p.suffix.lower() in SOURCE_EXTS or p.name in {"Dockerfile", "Makefile"}

def source_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and eligible(p.relative_to(root).as_posix()))

def component_for(rel: str) -> str:
    first = rel.split("/", 1)[0]
    mapping = {"webapp":"frontend-current", "frontend-next":"frontend-experimental", "frontend":"frontend-legacy", "go":"go-control-plane", "backend":"python-legacy-api", "engine":"ai-engine", "desktop":"desktop-client", "deploy":"deployment", ".github":"deployment"}
    return mapping.get(first, "repository-support")

def service_for(component: str) -> str:
    return {"frontend-current":"web-edge", "frontend-experimental":"web-edge", "frontend-legacy":"python-monolith", "go-control-plane":"control-plane", "python-legacy-api":"python-monolith", "ai-engine":"runpod-workers", "desktop-client":"desktop", "deployment":"platform"}.get(component, "repository")

def node_key(kind: str, name: str) -> str:
    return f"{kind}:{name}"

def endpoint(method: str, path: str, runtime: str) -> str:
    path = path if path.startswith("/") else "/" + path
    return f"{runtime} {method.upper()} {path}"

def string_value(node: ast.AST, constants: dict[str,str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str): return node.value
    if isinstance(node, ast.Name): return constants.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = string_value(node.left, constants), string_value(node.right, constants)
        return a + b if a is not None and b is not None else None
    return None

def extract_python(text: str, rel: str, component: str) -> list[Fact]:
    facts: list[Fact] = []
    try: tree = ast.parse(text)
    except SyntaxError: return facts
    constants: dict[str,str] = {}
    routers: dict[str,str] = {"app":""}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            value = string_value(n.value, constants) if n.value else None
            for t in targets:
                if isinstance(t, ast.Name) and value is not None: constants[t.id] = value
                if isinstance(t, ast.Name) and isinstance(n.value, ast.Call):
                    func = n.value.func
                    fname = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
                    if fname in {"APIRouter", "FastAPI"}:
                        prefix = ""
                        for kw in n.value.keywords:
                            if kw.arg == "prefix": prefix = string_value(kw.value, constants) or ""
                        routers[t.id] = prefix
        if isinstance(n, ast.Call):
            fn = n.func
            fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if fname == "Table" and n.args:
                table = string_value(n.args[0], constants)
                if table: facts += [Fact("component", component, "DEFINES", "table", table, n.lineno, "python-sqlalchemy"), Fact("component", component, "WRITES", "table", table, n.lineno, "python-sqlalchemy", .9)]
            if fname.lower() in {"get", "post", "put", "patch", "delete", "request", "urlopen"} and n.args:
                url = string_value(n.args[0], constants)
                if url and (url.startswith("http://") or url.startswith("https://")):
                    facts.append(Fact("component", component, "CALLS", "endpoint", endpoint(fname, url, "external"), n.lineno, "python-http", .95))
            if fname in {"execute", "exec", "text"} and n.args:
                sql = string_value(n.args[0], constants)
                if sql:
                    for verb, table in re.findall(r"(?i)\b(select\s+.*?\s+from|insert\s+into|update|delete\s+from)\s+([\w.]+)", sql):
                        kind = "READS" if verb.lower().startswith("select") else "WRITES"
                        facts.append(Fact("component", component, kind, "table", table, n.lineno, "python-sql", .9))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in n.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute): continue
                method, owner = dec.func.attr, dec.func.value
                if method not in {"get","post","put","patch","delete","options","head","websocket"} or not dec.args: continue
                router = owner.id if isinstance(owner, ast.Name) else ""
                path = string_value(dec.args[0], constants)
                if path is not None:
                    full = routers.get(router, "") + path
                    facts.append(Fact("component", component, "EXPOSES", "endpoint", endpoint("WS" if method == "websocket" else method, full, "python"), n.lineno, "python-fastapi"))
    # Imports carry router prefixes across files only imperfectly; literal prefix is still deterministic.
    return facts

def extract_go(text: str, rel: str, component: str) -> list[Fact]:
    facts: list[Fact] = []
    route_patterns = [
        re.compile(r'HandleFunc\(\s*"([A-Z]+)\s+([^" ]+)"'),
        re.compile(r'Handle\(\s*"([A-Z]+)\s+([^" ]+)"'),
        re.compile(r'\.Methods\(\s*"([A-Z]+)"\s*\).*?\.Path\(\s*"([^"]+)"'),
    ]
    for i, line in enumerate(text.splitlines(), 1):
        for pat in route_patterns:
            for m in pat.finditer(line): facts.append(Fact("component", component, "EXPOSES", "endpoint", endpoint(m.group(1), m.group(2), "go"), i, "go-net-http"))
        for m in re.finditer(r'http\.NewRequest(?:WithContext)?\([^,]+,\s*"([A-Z]+)"\s*,\s*"([^"]+)"', line):
            facts.append(Fact("component", component, "CALLS", "endpoint", endpoint(m.group(1), m.group(2), "external"), i, "go-http", .95))
        for m in re.finditer(r'https?://[^"\s`]+', line):
            facts.append(Fact("component", component, "REFERENCES", "service", m.group(0).rstrip(".,)"), i, "go-url", .8))
        for verb, table in re.findall(r'(?i)\b(select\s+.*?\s+from|insert\s+into|update|delete\s+from)\s+([\w.]+)', line):
            facts.append(Fact("component", component, "READS" if verb.lower().startswith("select") else "WRITES", "table", table, i, "go-sql", .9))
    return facts

def extract_js(text: str, rel: str, component: str) -> list[Fact]:
    facts: list[Fact] = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r'fetch\(\s*[`\'"]([^`\'"]+)', line):
            raw = m.group(1); method_m = re.search(r'method\s*:\s*[\'"]([A-Z]+)', line)
            facts.append(Fact("component", component, "CALLS", "endpoint", endpoint(method_m.group(1) if method_m else "GET", raw, "client"), i, "js-fetch", .9))
        for m in re.finditer(r'(?:new\s+)?WebSocket\(\s*[`\'"]([^`\'"]+)', line):
            facts.append(Fact("component", component, "CALLS", "endpoint", endpoint("WS", m.group(1), "client"), i, "js-websocket", .95))
        for m in re.finditer(r'https?://[^`\'"\s]+', line):
            facts.append(Fact("component", component, "REFERENCES", "service", m.group(0).rstrip(".,);"), i, "js-url", .8))
    # Next.js filesystem routes are executable configuration.
    m = re.search(r'(?:^|/)src/app/(.+?)/page\.(?:ts|tsx|js|jsx)$', rel)
    if m:
        route = "/" + re.sub(r'/\([^/]+\)', '', m.group(1)).replace("/page", "")
        facts.append(Fact("component", component, "EXPOSES", "endpoint", endpoint("GET", route, "next"), 1, "next-filesystem"))
    return facts

ENV_TOKEN = re.compile(r'\b([A-Z][A-Z0-9_]{2,})\b')
def classify_config(name: str, value: str) -> tuple[str,str] | None:
    upper = name.upper(); low = value.lower()
    if "DATABASE" in upper or low.startswith(("postgres://", "postgresql://")): return "datastore", "Supabase/Postgres" if "supabase" in low or "DATABASE" in upper else value
    if "R2_" in upper or "r2.cloudflarestorage" in low: return "datastore", "Cloudflare R2"
    if "RUNPOD" in upper or "runpod" in low: return "service", "Runpod"
    if "FLY" in upper or "fly.dev" in low: return "service", "Fly.io"
    if "CLOUDFLARE" in upper: return "service", "Cloudflare"
    if "TOPIC" in upper or "QUEUE" in upper: return "topic", name
    if low.startswith(("http://", "https://", "ws://", "wss://")): return "service", value
    return None

def extract_config(text: str, rel: str, component: str) -> list[Fact]:
    facts: list[Fact] = []
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"): continue
        m = re.match(r'\s*([A-Za-z_][\w.-]*)\s*[:=]\s*["\']?([^#"\']+)', line)
        if not m: continue
        name, value = m.group(1), m.group(2).strip().rstrip(",")
        target = classify_config(name, value)
        if target: facts.append(Fact("component", component, "REFERENCES", target[0], target[1], i, "config", .85))
    return facts

def extract(text: str, rel: str, component: str) -> list[Fact]:
    ext = Path(rel).suffix.lower()
    facts = []
    if ext == ".py": facts += extract_python(text, rel, component)
    elif ext == ".go": facts += extract_go(text, rel, component)
    elif ext in {".ts", ".tsx", ".js", ".jsx", ".mjs"}: facts += extract_js(text, rel, component)
    if ext in {".yaml", ".yml", ".toml", ".properties", ".env"} or Path(rel).name in {"Dockerfile", "Makefile"}: facts += extract_config(text, rel, component)
    for i, line in enumerate(text.splitlines(), 1):
        for token in ENV_TOKEN.findall(line):
            target = classify_config(token, "")
            if target: facts.append(Fact("component", component, "REFERENCES", target[0], target[1], i, "env-reference", .75))
    return facts

class Graph:
    def __init__(self, db: Path, root: Path):
        db.parent.mkdir(parents=True, exist_ok=True)
        self.db, self.root = db, root.resolve()
        self.cx = sqlite3.connect(db)
        self.cx.row_factory = sqlite3.Row
        self.cx.executescript(SCHEMA)
        self.cx.execute("INSERT OR IGNORE INTO repositories(root,name) VALUES(?,?)", (str(self.root), self.root.name))
        self.repo_id = self.cx.execute("SELECT id FROM repositories WHERE root=?", (str(self.root),)).fetchone()[0]
        self.cx.commit()
    def node(self, kind: str, name: str, stamp: str) -> int:
        if kind not in NODE_KINDS: raise ValueError(kind)
        key = node_key(kind, name)
        self.cx.execute("INSERT INTO nodes(repository_id,key,kind,name,first_seen,last_seen) VALUES(?,?,?,?,?,?) ON CONFLICT(repository_id,key) DO UPDATE SET last_seen=excluded.last_seen", (self.repo_id,key,kind,name,stamp,stamp))
        return self.cx.execute("SELECT id FROM nodes WHERE repository_id=? AND key=?", (self.repo_id,key)).fetchone()[0]
    def edge(self, fact: Fact, file_id: int, rel: str, stamp: str, commit: str, fp: str):
        if fact.edge not in EDGE_KINDS: raise ValueError(fact.edge)
        src, dst = self.node(fact.src_kind,fact.src_name,stamp), self.node(fact.dst_kind,fact.dst_name,stamp)
        evidence = f"{rel}:{fact.line}"
        self.cx.execute("""INSERT INTO edges(repository_id,src_node,dst_node,kind,file_id,evidence,extractor,source,confidence,commit_sha,fingerprint,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(repository_id,src_node,dst_node,kind,evidence,extractor) DO UPDATE SET confidence=max(confidence,excluded.confidence),source=excluded.source,commit_sha=excluded.commit_sha,fingerprint=excluded.fingerprint,last_seen=excluded.last_seen,file_id=excluded.file_id""", (self.repo_id,src,dst,fact.edge,file_id,evidence,fact.extractor,"deterministic",fact.confidence,commit,fp,stamp))

def scan(args) -> int:
    root, db = Path(args.root).resolve(), Path(args.db)
    if not db.is_absolute(): db = root / db
    graph = Graph(db, root); commit, fp, dirty = repository_state(root); stamp = now()
    granularity = "component" if args.granularity == "auto" else args.granularity
    mode = "fresh" if args.fresh else "refresh"
    if args.fresh:
        graph.cx.execute("DELETE FROM edges WHERE repository_id=?", (graph.repo_id,)); graph.cx.execute("DELETE FROM files WHERE repository_id=?", (graph.repo_id,)); graph.cx.execute("DELETE FROM nodes WHERE repository_id=?", (graph.repo_id,))
    scan_id = graph.cx.execute("INSERT INTO scans(repository_id,started_at,mode,granularity,commit_sha,fingerprint,dirty) VALUES(?,?,?,?,?,?,?)", (graph.repo_id,stamp,mode,granularity,commit,fp,int(dirty))).lastrowid
    old = {r["path"]: (r["id"],r["sha256"]) for r in graph.cx.execute("SELECT id,path,sha256 FROM files WHERE repository_id=?",(graph.repo_id,))}
    current: dict[str,tuple[Path,str]] = {}
    for path in source_files(root):
        rel = path.relative_to(root).as_posix(); digest = hashlib.sha256(path.read_bytes()).hexdigest(); current[rel]=(path,digest)
    removed = sorted(set(old)-set(current)); changed = sorted(rel for rel,(_,sha) in current.items() if rel not in old or old[rel][1] != sha)
    for rel in removed:
        graph.cx.execute("DELETE FROM files WHERE id=?",(old[rel][0],))
    repo_node = graph.node("repo", root.name, stamp)
    for rel in changed:
        path,digest=current[rel]
        if rel in old:
            file_id=old[rel][0]; graph.cx.execute("DELETE FROM edges WHERE file_id=? AND source='deterministic'",(file_id,)); graph.cx.execute("UPDATE files SET sha256=?,last_seen_scan=? WHERE id=?",(digest,scan_id,file_id))
        else:
            file_id=graph.cx.execute("INSERT INTO files(repository_id,path,sha256,last_seen_scan) VALUES(?,?,?,?)",(graph.repo_id,rel,digest,scan_id)).lastrowid
        component=component_for(rel); service=service_for(component)
        base=[Fact("component",component,"PART_OF","service",service,1,"layout"), Fact("component",component,"PART_OF","repo",root.name,1,"layout")]
        platform = None
        if rel.startswith("deploy/cloudflare/"): platform = "Cloudflare"
        elif rel == "fly.toml" or rel.startswith("deploy/fly/"): platform = "Fly.io"
        elif rel.startswith("deploy/runpod/") or rel.startswith("engine/runpod_"): platform = "Runpod"
        if platform: base.append(Fact("component",component,"REFERENCES","service",platform,1,"layout-platform"))
        try: text=path.read_text(encoding="utf-8",errors="replace")
        except OSError: continue
        for fact in base + extract(text,rel,component): graph.edge(fact,file_id,rel,stamp,commit,fp)
    unchanged=set(current)-set(changed)
    if unchanged:
        graph.cx.executemany("UPDATE files SET last_seen_scan=? WHERE repository_id=? AND path=?",((scan_id,graph.repo_id,p) for p in unchanged))
    graph.cx.execute("DELETE FROM nodes WHERE repository_id=? AND id NOT IN (SELECT src_node FROM edges UNION SELECT dst_node FROM edges)",(graph.repo_id,))
    graph.cx.execute("UPDATE scans SET finished_at=?,changed_files=?,removed_files=? WHERE id=?",(now(),len(changed),len(removed),scan_id)); graph.cx.commit()
    print(json.dumps({"scan_id":scan_id,"mode":mode,"granularity":granularity,"commit":commit,"fingerprint":fp,"dirty":dirty,"changed":changed,"removed":removed},ensure_ascii=False,indent=2))
    return 0

def open_graph(args) -> Graph:
    root=Path(args.root).resolve(); db=Path(args.db); return Graph(db if db.is_absolute() else root/db,root)

def stats(args):
    g=open_graph(args); last=g.cx.execute("SELECT * FROM scans WHERE repository_id=? ORDER BY id DESC LIMIT 1",(g.repo_id,)).fetchone()
    kinds={r[0]:r[1] for r in g.cx.execute("SELECT kind,count(*) FROM nodes WHERE repository_id=? GROUP BY kind",(g.repo_id,))}; edges={r[0]:r[1] for r in g.cx.execute("SELECT kind,count(*) FROM edges WHERE repository_id=? GROUP BY kind",(g.repo_id,))}
    print(json.dumps({"scan":dict(last) if last else None,"nodes":kinds,"edges":edges},ensure_ascii=False,indent=2))

def select_node(g: Graph, query: str):
    row=g.cx.execute("SELECT * FROM nodes WHERE repository_id=? AND (key=? OR name=?)",(g.repo_id,query,query)).fetchone()
    if not row: raise SystemExit(f"nó não encontrado: {query}")
    return row

def graph_rows(g: Graph):
    return g.cx.execute("""SELECT e.*,s.key src_key,s.kind src_kind,s.name src_name,d.key dst_key,d.kind dst_kind,d.name dst_name FROM edges e JOIN nodes s ON s.id=e.src_node JOIN nodes d ON d.id=e.dst_node WHERE e.repository_id=? ORDER BY s.key,e.kind,d.key,e.evidence""",(g.repo_id,)).fetchall()

def neighbors(args):
    g=open_graph(args); start=select_node(g,args.node); rows=graph_rows(g); adj=defaultdict(list)
    for r in rows: adj[r["src_node"]].append(r); adj[r["dst_node"]].append(r)
    seen={start["id"]}; frontier=[start["id"]]; output=[]
    for _ in range(args.depth):
        nxt=[]
        for nid in frontier:
            for r in adj[nid][:args.max_fanout]:
                output.append(dict(r)); other=r["dst_node"] if r["src_node"]==nid else r["src_node"]
                if other not in seen: seen.add(other); nxt.append(other)
        frontier=nxt
    print(json.dumps({"start":start["key"],"nodes":len(seen),"edges":output},ensure_ascii=False,indent=2))

def subgraph(args):
    g=open_graph(args); patterns=args.files; ids=set()
    for r in g.cx.execute("SELECT id,path FROM files WHERE repository_id=?",(g.repo_id,)):
        if any(r["path"]==p or fnmatch.fnmatch(r["path"],p) for p in patterns):
            ids.update(x[0] for x in g.cx.execute("SELECT src_node FROM edges WHERE file_id=? UNION SELECT dst_node FROM edges WHERE file_id=?",(r["id"],r["id"])))
    rows=graph_rows(g); adj=defaultdict(list)
    for r in rows: adj[r["src_node"]].append(r); adj[r["dst_node"]].append(r)
    seen=set(ids); chosen={}; frontier=list(ids)
    for _ in range(args.depth+1):
        nxt=[]
        for nid in frontier:
            for r in adj[nid][:args.max_fanout]:
                chosen[r["id"]]=r; other=r["dst_node"] if r["src_node"]==nid else r["src_node"]
                if other not in seen: seen.add(other); nxt.append(other)
        frontier=nxt
    print(json.dumps({"files":patterns,"node_ids":sorted(seen),"edges":[dict(chosen[k]) for k in sorted(chosen)]},ensure_ascii=False,indent=2))

def gaps(args):
    g=open_graph(args); gaps=[]
    for r in g.cx.execute("""SELECT n.key,n.kind,n.name FROM nodes n LEFT JOIN edges e1 ON e1.src_node=n.id LEFT JOIN edges e2 ON e2.dst_node=n.id WHERE n.repository_id=? GROUP BY n.id HAVING count(e1.id)+count(e2.id)<=1 ORDER BY n.key""",(g.repo_id,)): gaps.append({"type":"low-connectivity","node":r["key"]})
    for r in graph_rows(g):
        if "${" in r["dst_name"] or r["dst_name"].startswith("/") and r["kind"]=="CALLS": gaps.append({"type":"unresolved-call","evidence":r["evidence"],"target":r["dst_name"]})
    print(json.dumps({"gaps":gaps},ensure_ascii=False,indent=2))

def import_edges(args):
    g=open_graph(args); commit,fp,_=repository_state(g.root); stamp=now(); payload=json.load(open(args.input,encoding="utf-8")); count=0
    scan_id=g.cx.execute("SELECT max(id) FROM scans WHERE repository_id=?",(g.repo_id,)).fetchone()[0]
    if scan_id is None:
        scan_id=g.cx.execute("INSERT INTO scans(repository_id,started_at,finished_at,mode,granularity,commit_sha,fingerprint,dirty) VALUES(?,?,?,?,?,?,?,?)",(g.repo_id,stamp,stamp,"import","component",commit,fp,1)).lastrowid
    virtual=g.cx.execute("SELECT id FROM files WHERE repository_id=? AND path=?",(g.repo_id,"<imported>")).fetchone()
    if virtual: fid=virtual[0]
    else: fid=g.cx.execute("INSERT INTO files(repository_id,path,sha256,last_seen_scan) VALUES(?,?,?,?)",(g.repo_id,"<imported>",hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest(),scan_id)).lastrowid
    for item in payload:
        fact=Fact(item["src_kind"],item["src"],item["kind"],item["dst_kind"],item["dst"],int(item.get("line",1)),item.get("extractor","import"),float(item.get("confidence",.5)))
        graph_source=item.get("source","imported"); g.edge(fact,fid,item.get("file","<imported>"),stamp,commit,fp); g.cx.execute("UPDATE edges SET source=? WHERE repository_id=? AND evidence=? AND extractor=?",(graph_source,g.repo_id,f"{item.get('file','<imported>')}:{fact.line}",fact.extractor)); count+=1
    g.cx.commit(); print(json.dumps({"imported":count}))

def merge(args):
    g=open_graph(args); total=0
    for other in args.inputs:
        cx=sqlite3.connect(other); cx.row_factory=sqlite3.Row
        rows=cx.execute("""SELECT s.kind src_kind,s.name src,d.kind dst_kind,d.name dst,e.kind,e.evidence,e.extractor,e.source,e.confidence FROM edges e JOIN nodes s ON s.id=e.src_node JOIN nodes d ON d.id=e.dst_node""").fetchall()
        stamp=now(); commit,fp,_=repository_state(g.root)
        scan_id=g.cx.execute("SELECT max(id) FROM scans WHERE repository_id=?",(g.repo_id,)).fetchone()[0]
        if scan_id is None:
            scan_id=g.cx.execute("INSERT INTO scans(repository_id,started_at,finished_at,mode,granularity,commit_sha,fingerprint,dirty) VALUES(?,?,?,?,?,?,?,?)",(g.repo_id,stamp,stamp,"merge","component",commit,fp,1)).lastrowid
        fid=g.cx.execute("INSERT OR IGNORE INTO files(repository_id,path,sha256,last_seen_scan) VALUES(?,?,?,?)",(g.repo_id,f"<merge:{Path(other).name}>",hashlib.sha256(Path(other).read_bytes()).hexdigest(),scan_id)).lastrowid or g.cx.execute("SELECT id FROM files WHERE repository_id=? AND path=?",(g.repo_id,f"<merge:{Path(other).name}>")).fetchone()[0]
        for r in rows:
            ev=r["evidence"].rsplit(":",1); fact=Fact(r["src_kind"],r["src"],r["kind"],r["dst_kind"],r["dst"],int(ev[-1]) if ev[-1].isdigit() else 1,r["extractor"],r["confidence"]); g.edge(fact,fid,ev[0],stamp,commit,fp); total+=1
    g.cx.commit(); print(json.dumps({"merged":total}))

def export(args):
    g=open_graph(args); rows=graph_rows(g)
    if args.format=="json": output=json.dumps([dict(r) for r in rows],ensure_ascii=False,indent=2)
    else:
        node_ids={}; lines=["flowchart LR"]
        for r in rows:
            for side in ("src","dst"):
                key=r[f"{side}_key"]
                if key not in node_ids: node_ids[key]=f"n{len(node_ids)+1}"; lines.append(f'  {node_ids[key]}["{r[f"{side}_name"].replace(chr(34), chr(39))}"]')
            lines.append(f'  {node_ids[r["src_key"]]} -->|{r["kind"]}| {node_ids[r["dst_key"]]}')
        output="\n".join(lines)+"\n"
    if args.output: Path(args.output).write_text(output,encoding="utf-8")
    else: print(output,end="")

def parser():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--root",default="."); p.add_argument("--db",default=DEFAULT_DB)
    sub=p.add_subparsers(dest="command",required=True)
    s=sub.add_parser("scan"); s.add_argument("--fresh",action="store_true"); s.add_argument("--granularity",choices=["auto","service","component"],default="auto"); s.set_defaults(func=scan)
    for name,func in (("stats",stats),("gaps",gaps)):
        q=sub.add_parser(name); q.set_defaults(func=func)
    n=sub.add_parser("neighbors"); n.add_argument("node"); n.add_argument("--depth",type=int,default=1); n.add_argument("--max-fanout",type=int,default=20); n.set_defaults(func=neighbors)
    sg=sub.add_parser("subgraph"); sg.add_argument("--files",nargs="+",required=True); sg.add_argument("--depth",type=int,default=1); sg.add_argument("--max-fanout",type=int,default=20); sg.set_defaults(func=subgraph)
    ie=sub.add_parser("import-edges"); ie.add_argument("input"); ie.set_defaults(func=import_edges)
    m=sub.add_parser("merge"); m.add_argument("inputs",nargs="+"); m.set_defaults(func=merge)
    e=sub.add_parser("export"); e.add_argument("--format",choices=["json","mermaid"],default="mermaid"); e.add_argument("--output"); e.set_defaults(func=export)
    return p

def main():
    args=parser().parse_args(); return args.func(args) or 0
if __name__=="__main__": raise SystemExit(main())
