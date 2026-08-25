"""Turn each stopped workflow's transcripts into handoff files.

One file per group of agents, one file per agent, each carrying the verbatim
prompt so the work can be resumed without reconstructing what was asked.

Two things this has to get right, because getting them wrong makes the handoff
worse than nothing:

- These agents wrote files through Bash heredocs, not the Write tool. Extracting
  only Write/Edit tool calls reported "0 files touched" for agents that had
  written six. So shell commands are parsed too, and the result is labelled as
  what it is: inferred from commands, not authoritative.
- A retried agent gets a second transcript but shares the first's journal cache
  key. Listing both made every retry look like abandoned work someone needed to
  pick up. Attempts are grouped by key and the superseded ones are marked.
"""
import json, pathlib, re

BASE = pathlib.Path("/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows")
SCRIPTS = pathlib.Path("/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/workflows/scripts")
OUT = pathlib.Path("/Users/user/hidevideo/docs/handoff")

GROUPS = {
    "wf_cf827926-25f": ("deploy-research", "Current, citable facts about the four deployment targets, so the deploy guide is not written from memory", "COMPLETED — 5/5 agents, 0 errors"),
    "wf_ca2e781d-294": ("go-completion", "Finish the Go control plane: billing in shadow mode, worker readiness reporting, trusted client IP", "STOPPED mid-review — implementation landed and verified green"),
    "wf_92ec4104-dfc": ("spa-completion", "Finish the Phase 3 SPA leftovers: batch upload, the estimate screen, the legacy fallback and its kill-switch, and a Playwright suite", "STOPPED mid-review — implementation landed and verified green"),
    "wf_3abb1e1c-be2": ("local-dev", "Collapse the local stack into one command, including a worker so jobs finish without Beam", "STOPPED mid-verify — implementation landed, first-run verification cut short"),
    "wf_5ac2457d-e04": ("deploy-config", "fly.toml, Beam, Cloudflare, secrets, first-deploy order, smoke test, deploy CI", "STOPPED almost immediately — treat as NOT DONE"),
}

EDIT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
REPO = "/Users/user/hidevideo"

# Paths a shell command wrote to. Heredoc targets and redirections are the
# reliable signals; a bare path mentioned in a grep is not.
WRITE_PATTERNS = [
    re.compile(r"cat\s*>>?\s*([\w./\-]+)"),
    re.compile(r"tee\s+(?:-a\s+)?([\w./\-]+)"),
    re.compile(r"sed\s+-i\s*(?:''|\"\")?\s+[^|]*?\s([\w./\-]+)\s*$", re.MULTILINE),
    re.compile(r"""pathlib\.Path\(\s*["']([\w./\-]+)["']\s*\)\s*\.write_text"""),
    re.compile(r"""Path\(\s*["']([\w./\-]+)["']\s*\)\s*\.write_text"""),
    re.compile(r"""p\s*=\s*pathlib\.Path\(\s*["']([\w./\-]+)["']\s*\)"""),
    re.compile(r"mkdir\s+-p\s+([\w./\-]+)"),
]
VERIFY = re.compile(r"\b(go test|go build|go vet|gofmt|npm run|pytest|python -m pytest|tomllib)\b")
INTERESTING_EXT = (".go", ".py", ".ts", ".tsx", ".js", ".mjs", ".md", ".yml", ".yaml", ".json", ".toml", ".css", ".sh", ".html")

def load(path):
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows

def blocks(msg):
    c = (msg or {}).get("content")
    if isinstance(c, list):
        return c
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return []

def scan(path):
    rows = load(path)
    prompt, files, cmds, structured, turns = "", [], [], None, 0
    for r in rows:
        msg = r.get("message") or {}
        if r.get("type") == "user" and not prompt:
            for b in blocks(msg):
                if b.get("type") == "text":
                    prompt = b["text"]; break
        if r.get("type") == "assistant":
            turns += 1
        for b in blocks(msg):
            if b.get("type") != "tool_use":
                continue
            name, inp = b.get("name"), b.get("input") or {}
            if name in EDIT_TOOLS and inp.get("file_path"):
                files.append(inp["file_path"])
            elif name == "StructuredOutput":
                structured = inp
            elif name == "Bash" and inp.get("command"):
                c = inp["command"]
                for pat in WRITE_PATTERNS:
                    files.extend(pat.findall(c))
                if VERIFY.search(c):
                    cmds.append(c.strip().splitlines()[0][:220])
    clean, seen = [], set()
    for f in files:
        f = f.replace(REPO + "/", "").lstrip("./")
        if not f or f in seen:
            continue
        if not (f.endswith(INTERESTING_EXT) or "/" in f):
            continue
        seen.add(f); clean.append(f)
    return prompt, clean, cmds[-14:], structured, turns

def title_of(prompt, fallback):
    m = re.search(r"^TASK:\s*(.+)$", prompt, re.MULTILINE)
    if m:
        return m.group(1).strip().rstrip(".")
    # Verification agents all share one opening sentence, so titling them by it
    # makes a whole group indistinguishable. The claim under test is what
    # actually identifies one.
    if "Try to REFUTE" in prompt:
        c = re.search(r"^Claim:\s*(.+)$", prompt, re.MULTILINE)
        w = re.search(r"^(?:Where|File):\s*(.+)$", prompt, re.MULTILINE)
        if c:
            where = f" [{w.group(1).strip()}]" if w else ""
            return f"Refute:{where} {c.group(1).strip()}"[:150]
    for pat in (r"^(Be the hostile[^.]*)", r"^(Try to REFUTE[^\n]*)", r"^(Review the[^.]*)",
                r"^(Fact-check[^.]*)", r"^(One question about[^.]*)",
                r"^You are (the completeness critic[^.]*)", r"^(TARGET:.+)$"):
        m = re.search(pat, prompt, re.MULTILINE)
        if m:
            return m.group(1).strip()[:110]
    return fallback

def slug(text):
    return (re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:56] or "agent").rstrip("-")

OUT.mkdir(parents=True, exist_ok=True)
index = []

for run_id, (name, desc, status) in GROUPS.items():
    d = BASE / run_id
    if not d.exists():
        continue
    gdir = OUT / name
    gdir.mkdir(parents=True, exist_ok=True)
    for stale in gdir.glob("*.md"):
        stale.unlink()

    keys, results = {}, {}
    jpath = d / "journal.jsonl"
    for r in (load(jpath) if jpath.exists() else []):
        aid = r.get("agentId")
        if r.get("key"):
            keys[aid] = r["key"]
        if r.get("type") == "result":
            results[aid] = r.get("result")

    attempts = {}
    for ap in sorted(d.glob("agent-*.jsonl"), key=lambda p: p.stat().st_mtime):
        aid = ap.stem.replace("agent-", "")
        attempts.setdefault(keys.get(aid, aid), []).append((aid, ap))

    script = next(iter(sorted(SCRIPTS.glob(f"*{run_id}.js"))), None)
    rows, n = [], 0

    for key, group in attempts.items():
        winner = next((g for g in group if g[0] in results), None) or group[-1]
        superseded = [g[0] for g in group if g[0] != winner[0]]
        aid, ap = winner
        prompt, files, cmds, structured, turns = scan(ap)
        result = results.get(aid) or structured
        title = title_of(prompt, f"agent {aid[:8]}")
        n += 1
        fname = f"{n:02d}-{slug(title)}.md"
        state = "completed" if aid in results else ("returned, unrecorded" if structured else "INTERRUPTED — did not return")

        body = [f"# {title}", "",
                f"- **Group:** `{name}` (workflow run `{run_id}`)",
                f"- **Agent id:** `{aid}`",
                f"- **State when the workflow was stopped:** {state}",
                f"- **Assistant turns:** {turns}",
                f"- **Full transcript:** `{ap}`"]
        if superseded:
            body.append(f"- **Superseded attempts** (same task, retried): {', '.join('`'+s+'`' for s in superseded)}")
        body.append("")

        body += ["## Files it appears to have written", "",
                 "_Inferred from its shell commands and edit calls — these agents wrote through"
                 " heredocs, so this is a good approximation rather than an authoritative list._", ""]
        body += ([f"- `{f}`" for f in files] if files else
                 ["_None. Either a read-only lens (review or verification), or interrupted before writing._"])
        body.append("")

        if cmds:
            body += ["## Verification it actually ran", "", "```"] + cmds + ["```", ""]
        if result:
            body += ["## What it returned", "", "```json",
                     json.dumps(result, indent=2, default=str)[:24000], "```", ""]
        else:
            body += ["## What it returned", "",
                     "_Nothing — interrupted before returning. Its work is whatever is in the files"
                     " above plus its transcript._", ""]
        body += ["## The prompt it was given", "",
                 "Verbatim, so this task can be handed to a fresh agent as-is.", "",
                 "````text", prompt.strip(), "````", ""]
        (gdir / fname).write_text("\n".join(body), encoding="utf-8")
        rows.append((fname, title, state, len(files)))

    g = [f"# Handoff — {name}", "", f"**{desc}**", "", f"- **Status:** {status}",
         f"- **Workflow run id:** `{run_id}`", f"- **Agent calls:** {len(rows)}"]
    if script:
        g += [f"- **Script:** `{script}`", "",
              "Resume the whole group with:", "", "```",
              f'Workflow({{scriptPath: "{script}", resumeFromRunId: "{run_id}"}})', "```", "",
              "Agents whose prompt is unchanged replay from cache, so a resume re-runs only what",
              "did not finish."]
    g += ["", f"- **Transcripts:** `{d}`", "", "## Agents in this group", "",
          "| File | Task | State | Files |", "|---|---|---|---|"]
    for fname, title, state, nf in rows:
        g += [f"| [`{fname}`]({fname}) | {title[:88]} | {state} | {nf} |"]
    g += ["", "## How to pick this up", "",
          "Every agent file carries the verbatim prompt it was given, so a single piece of work can",
          "be handed to a fresh agent without reconstructing the ask. To resume the group, use the",
          "command above.", ""]
    (gdir / "GROUP.md").write_text("\n".join(g), encoding="utf-8")
    index.append((name, desc, status, len(rows)))

print("groups:", len(index))
for name, _, _, n in index:
    print(f"  {name}: {n} agent files")
