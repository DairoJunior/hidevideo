import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import repo_graph as rg


def run_scan(root, fresh=False):
    out = StringIO()
    with redirect_stdout(out):
        rg.scan(Namespace(root=str(root), db=".repo-graph/graph.db", fresh=fresh, granularity="component"))
    return json.loads(out.getvalue())


def make_repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "go").mkdir()
    (tmp_path / "backend").mkdir()
    (tmp_path / "webapp/src/app/upload").mkdir(parents=True)
    (tmp_path / "deploy").mkdir()
    (tmp_path / ".gitignore").write_text(".repo-graph/\n")
    (tmp_path / "go/api.go").write_text('package api\nfunc routes(){ mux.HandleFunc("POST /api/jobs", h) }\n')
    (tmp_path / "backend/routes.py").write_text(
        'from fastapi import APIRouter\nrouter=APIRouter(prefix="/api/items")\n'
        '@router.get("/{item_id}")\ndef item(item_id: str): pass\n'
        'from sqlalchemy import Table, MetaData\nitems=Table("items", MetaData())\n'
    )
    (tmp_path / "webapp/src/app/upload/page.tsx").write_text(
        'fetch("/api/jobs", {method: "POST"}); new WebSocket("/ws/jobs/1")\n'
    )
    (tmp_path / "deploy/app.toml").write_text(
        'DATABASE_URL = "postgresql://example.supabase.co/db"\nR2_ENDPOINT_URL = "https://x.r2.cloudflarestorage.com"\nRUNPOD_URL = "https://api.runpod.ai/v2/x"\n'
    )
    return tmp_path


class RepoGraphTests(unittest.TestCase):
 def setUp(self):
    self.temp = tempfile.TemporaryDirectory()
    self.root = make_repo(Path(self.temp.name))

 def tearDown(self):
    self.temp.cleanup()

 def test_extractors_and_schema(self):
    root = self.root
    result = run_scan(root, fresh=True)
    self.assertTrue(result["changed"])
    cx = sqlite3.connect(root / ".repo-graph/graph.db")
    names = {row[0] for row in cx.execute("select name from nodes")}
    self.assertIn("go POST /api/jobs", names)
    self.assertIn("python GET /api/items/{item_id}", names)
    self.assertIn("items", names)
    self.assertIn("client POST /api/jobs", names)
    self.assertTrue({"Runpod", "Cloudflare R2", "Supabase/Postgres"} <= names)
    self.assertIsNone(cx.execute("select 1 from edges where evidence not like '%:%' limit 1").fetchone())
    self.assertIsNone(cx.execute("select 1 from edges where source != 'deterministic' limit 1").fetchone())


 def test_incremental_idempotence_change_and_removal(self):
    root = self.root
    run_scan(root, fresh=True)
    second = run_scan(root)
    self.assertEqual((second["changed"], second["removed"]), ([], []))
    target = root / "go/api.go"
    target.write_text('package api\nfunc routes(){ mux.HandleFunc("GET /health", h) }\n')
    changed = run_scan(root)
    self.assertEqual(changed["changed"], ["go/api.go"])
    target.unlink()
    removed = run_scan(root)
    self.assertEqual(removed["removed"], ["go/api.go"])
    cx = sqlite3.connect(root / ".repo-graph/graph.db")
    self.assertIsNone(cx.execute("select 1 from edges where evidence like 'go/api.go:%'").fetchone())


 def test_dirty_fingerprint_and_confidence_dedup(self):
    root = self.root
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.test", "commit", "-qm", "base"], cwd=root, check=True)
    clean = run_scan(root, fresh=True)
    self.assertFalse(clean["dirty"])
    (root / "go/api.go").write_text('package api\nfunc routes(){ mux.HandleFunc("POST /api/jobs", h) }\n// dirty\n')
    dirty = run_scan(root)
    self.assertTrue(dirty["dirty"])
    self.assertNotEqual(dirty["fingerprint"], clean["fingerprint"])
    g = rg.Graph(root / ".repo-graph/graph.db", root)
    stamp = rg.now(); fid = g.cx.execute("select id from files where path='go/api.go'").fetchone()[0]
    fact_low = rg.Fact("component", "go-control-plane", "REFERENCES", "service", "x", 2, "same", .3)
    fact_high = rg.Fact("component", "go-control-plane", "REFERENCES", "service", "x", 2, "same", .9)
    g.edge(fact_low, fid, "go/api.go", stamp, "x", "x"); g.edge(fact_high, fid, "go/api.go", stamp, "x", "x"); g.cx.commit()
    self.assertEqual(g.cx.execute("select confidence from edges where extractor='same'").fetchone()[0], .9)


 def test_neighbors_subgraph_fanout_gaps_and_mermaid(self):
    root = self.root; run_scan(root, fresh=True)
    base = dict(root=str(root), db=".repo-graph/graph.db")
    out = StringIO()
    with redirect_stdout(out): rg.neighbors(Namespace(**base, node="component:go-control-plane", depth=1, max_fanout=1))
    self.assertEqual(len(json.loads(out.getvalue())["edges"]), 1)
    out = StringIO()
    with redirect_stdout(out): rg.subgraph(Namespace(**base, files=["go/*.go"], depth=1, max_fanout=2))
    self.assertTrue(json.loads(out.getvalue())["edges"])
    out = StringIO()
    with redirect_stdout(out): rg.gaps(Namespace(**base))
    self.assertIn("gaps", json.loads(out.getvalue()))
    out = StringIO()
    with redirect_stdout(out): rg.export(Namespace(**base, format="mermaid", output=None))
    self.assertTrue(out.getvalue().startswith("flowchart LR"))


if __name__ == "__main__":
    unittest.main()
