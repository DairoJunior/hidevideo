# Refute: [scripts/local_worker.py:523-532] WorkQueue validates the DATABASE_URL in `environ` but connects to `database_url or values["DATABASE_URL"]`, 

- **Group:** `local-dev` (workflow run `wf_3abb1e1c-be2`)
- **Agent id:** `a490242d9ef3b533e`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 16
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_3abb1e1c-be2/agent-a490242d9ef3b533e.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "real": false,
  "reasoning": "The code reading is literally accurate but it does not describe a defect that can occur, and the fence it accuses is not the fence the code claims to hold.\n\nWhat the code actually says (/Users/user/hidevideo/scripts/local_worker.py:523-540):\n\n    def __init__(self, database_url: Optional[str] = None, *, engine=None, environ=None):\n        require_local_environment(environ)\n        values = os.environ if environ is None else environ\n        url = database_url or values[\"DATABASE_URL\"]\n        if engine is None:\n            from sqlalchemy import create_engine\n            engine = create_engine(url, pool_size=1, max_overflow=1, pool_pre_ping=True)\n\n`require_local_environment` (lines 157-183) checks `HIDEVIDEO_ENVIRONMENT` then delegates to `validate_environment` in /Users/user/hidevideo/engine/environment_policy.py, which validates `values.get(\"DATABASE_URL\")` against `_LOCAL_HOSTS`. So yes: the mapping's URL is checked, and an explicitly passed `database_url` is not. That much traces.\n\nWhy it is not a real finding:\n\n1. There is no caller, and no way for a user to become one. Grep over the tree gives exactly four `WorkQueue(` sites: `scripts/local_worker.py:1066` (`WorkQueue()`), and three in `tests/test_local_worker.py` (all `engine=`/`environ=` only). `main`'s argparse (lines 1073-1096) has only `--worker-id`, `--kinds`, `--poll-interval`, `--once`, `--recover-after` \u2014 no connection-string flag, and `build_worker` reads none. `compose.local-worker.yml` and `docs/local-worker.md` invoke `python scripts/local_worker.py` with no such argument. The parameter is dead: unused by every caller and by every test. A dead optional parameter is a tidiness point, not a failure.\n\n2. The failure requires a hypothetical in-process caller to deliberately lie to the constructor twice \u2014 hand it a production connection string *and* a local-looking `environ`. That is an author overriding their own dev script, not a fence being defeated. The guarantee the docstring states is \"a caller that imports this module inside a deployed worker gets a NotLocalEnvironment at the moment it tries to obtain a connection\"; that is a statement about the deployment environment, and it holds unchanged with `database_url` present.\n\n3. The same constructor already accepts a strictly broader bypass, by design and by test. `engine=` skips `create_engine` and the URL entirely, so `WorkQueue(engine=create_engine(\"<prod>\"), environ=<local map>)` connects to prod without any URL ever being examined \u2014 a wider hole than the one claimed. `tests/test_local_worker.py:233-245` documents this as intended: \"Passing an engine in does not help: the check runs before the engine is even looked at\" \u2014 i.e. the fence is understood as gating *the environment*, not as sanitizing constructor arguments. Faulting `database_url` for the exact property `engine` has by intent applies a standard the class never adopted.\n\n4. The inline comment the claim reads as an overreaching guarantee is scoped correctly to the branch it explains. \"No 'is it set' check: the gate above has already required a `DATABASE_URL` naming a local host\" justifies the bare `values[\"DATABASE_URL\"]` subscript \u2014 and it is true, since `validate_environment` rejects an empty/absent one via `_require_local_url` (pinned by `test_a_local_stack_still_needs_somewhere_to_look`). It is not a claim that every string reaching `create_engine` was validated.\n\nSo: correct observation about an unused parameter, defensible as a one-line hardening (`if database_url: _require_local_url(...)`, or drop the parameter), but no traceable failure \u2014 no live path, no reachable path, and the design already accepts a larger deliberate-override seam beside it."
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
Try to REFUTE this claim about /Users/user/hidevideo. Read the actual files before answering.
Say real=true only if you can trace the failure yourself.

Where: scripts/local_worker.py:523-532
Claim: WorkQueue validates the DATABASE_URL in `environ` but connects to `database_url or values["DATABASE_URL"]`, so an explicitly passed database_url is never checked against the local-host set the gate exists to enforce.
Claimed failure: `require_local_environment(environ)` at line 524 runs validate_environment over the mapping, then line 532 takes `url = database_url or values["DATABASE_URL"]` and hands it to create_engine. `WorkQueue(database_url="postgresql+psycopg://user:pw@prod-host:5432/db", environ=<a local-looking mapping>)` constructs and connects to prod-host: the gate approved a string the engine never uses. No in-tree caller passes the argument (build_worker uses `WorkQueue()`), so this is a latent hole in the constructor's stated guarantee rather than a live path — but it is the one parameter that reaches create_engine without passing the fence, in the class whose whole reason for holding the fence is that it is the only thing here with a connection string.
````
