# The queue and callback contract

The rebuild plan says to freeze this. Here it is.

Two languages have to agree on it: a Go control plane that dispatches work and
never performs it, and Python workers that perform work and hold no database
credentials at all. Everything below is the surface between them. A divergence
here does not produce an error — it produces a row nothing claims, an object
nothing points at, or a user watching a progress bar that will never move.

This document describes the contract as it stands at Alembic revision **0011**.
When it changes, this file changes in the same commit, because the two sides of
it are in different languages and nothing else can hold them together.

---

## The shape of the whole thing

    Go control plane                     worker platform (Beam)
    ────────────────                     ──────────────────────
    admits the work                      runs it
    writes every row                     writes nothing
    holds the database credential        holds none
    holds the bucket credential          holds its own bucket credential

           ── HTTP POST, bearer token ──▶   enqueue
           ◀── HTTP POST, shared secret ──   verdict

Postgres is the durable ledger; the platform's queue is where work waits. The
control plane's only statement to the platform is "this is now someone else's
problem", and the callbacks are how it comes back.

### Why workers have no database credentials

This is the constraint that shapes every other decision. The worker fleet scales
to zero and back; a burst of containers each opening a connection would exhaust
the database's pool and take the control plane down with it. So a worker is given
everything it needs in its task payload, and the enforcement is not a code review
— **the worker images carry no database credentials**, so a worker that tries to
look something up cannot.

The practical consequence, and the one that has caught this project twice: any
time a worker needs to know something, the answer is to put it in the payload,
never to have the worker fetch it. Both times it was a reference-face embedding.

---

## Three kinds of work

Each is a separate deployment with its own URL, because the platform gives every
decorated function its own stub — two functions in one app are still two
endpoints.

| Kind | Handler | Pool | What it does |
|---|---|---|---|
| Pipeline run | `process_cpu`, `process_cuda`, `process_whisper` | cpu, cuda, whisper | The product: perturb a video or an image |
| Upload validation | `validate_upload` | cpu | Probe uploaded bytes before anything may read them |
| Media task | `media_task_cpu`, `media_task_cuda` | cpu, cuda | Short compute that is not a pipeline run |

All of them live in `engine/beam_app.py`. The Go side of the dispatch is
`go/internal/dispatch/dispatch.go`.

### Pool routing

A module's pool is decided by what it needs, not by what it is. The table is
duplicated in three places on purpose — `POOL_MODULES` in `engine/beam_app.py`,
`poolByModule` in `go/internal/httpapi/process.go`, and `POOL_BY_MODULE` in
migration 0010 — and a test reads the worker's copy with `ast` and compares it,
because a migration must keep producing the same SQL forever and importing a
value that later changes would silently rewrite history.

    cpu      hide_video_2, hide_image_1, hide_image_2, compress
    cuda     hide_video_1, hide_video_3, hide_video_5
    whisper  hide_video_4

The pool is recorded on the row at admission, so dispatch has nothing left to
decide.

---

## Enqueue: what the control plane sends

The request shape is the platform's documented public contract — the invocation
snippet its own SDK prints for a deployment: `POST`, a JSON body of the handler's
keyword arguments, a bearer token. The field names below **are** the handler's
parameter names. Renaming one on either side breaks the other.

### A pipeline run

```json
{
  "job_id":    "<uuid>",
  "owner_id":  "<uuid>",
  "video_id":  "<upload uuid>",
  "input_key": "uploads/<owner>/<upload>/original.mp4",
  "config":    { "hide_mode": "hide_video_1", "schema_version": 1, "...": "..." },
  "attempt":   0
}
```

`input_key` exists because the worker cannot look up where the upload lives.
`attempt` is the re-dispatch count, and the worker is told it so a retry does not
look like a first try in its own logs.

`config` carries the whole admitted job configuration, including the fields the
control plane resolved on the worker's behalf:

| Field | Why the control plane has to put it there |
|---|---|
| `face_reference_image_key` | The reference photo's object key. A worker cannot resolve an upload id. |
| `face_reference_embedding_key` | The embedding produced by a `reference_face` media task. |
| `execution_route`, `execution_reasons`, `execution_policy_version` | So a routing decision can be explained after the policy has moved on. |

### An upload validation

```json
{
  "upload_id":     "<uuid>",
  "object_key":    "uploads/<owner>/<upload>/original.mp4",
  "kind":          "video",
  "expected_size": 12345678
}
```

`expected_size` is what the client declared at reservation. The worker compares
it three ways — the bucket's reported size, the file on disk, and the bytes it
actually streamed — and rejects a mismatch, because a size that disagrees with
the declaration is the cheapest signal that something is wrong.

### A media task

```json
{
  "task_id": "<uuid>",
  "kind":    "compress" | "rescale" | "reference_face",
  "params":  { "input_key": "...", "output_key": "...", "...": "..." }
}
```

`params` is everything the kind needs, resolved at admission:

| Kind | Params | Pool |
|---|---|---|
| `compress` | `input_key`, `output_key` | cpu |
| `rescale` | `input_key`, `output_key`, `width`, `height`, `filename` | cpu |
| `reference_face` | `input_key`, `output_key` | cuda |

`width` and `height` arrive as integers the control plane parsed out of a bounded
`WxH` pattern, and the worker formats them into the ffmpeg filter itself. Nothing
a user typed reaches a filter string.

### The response

Whatever the platform returns, the only field read is a task id — `task_id`, or
`id`. **An accepted task with no id recorded is still an accepted task**: the
response body's shape is not part of the documented contract, so losing the id
costs only the ability to cross-reference it in the platform's dashboard. The
reconciler tracks `dispatched_at` either way.

---

## Verdicts: what the worker sends back

Every callback is a `POST` to the control plane carrying
`Authorization: Bearer $HIDEVIDEO_INTERNAL_API_TOKEN`, compared in constant time.
These routes must never be reachable through the public edge.

| Route | Sent by | Body |
|---|---|---|
| `/internal/jobs/{id}/progress` | any pipeline handler | `worker_id`, `percent`, `stage` |
| `/internal/jobs/{id}/complete` | any pipeline handler | `worker_id`, `object_key`, `byte_size`, `checksum`, `payload` |
| `/internal/jobs/{id}/fail` | any pipeline handler | `worker_id`, `error_message` |
| `/internal/uploads/{id}/validated` | `validate_upload` | `worker_id`, `byte_size`, `checksum`, `media_facts` |
| `/internal/uploads/{id}/rejected` | `validate_upload` | `worker_id`, `reason` |
| `/internal/media-tasks/{id}/complete` | `media_task_*` | `worker_id`, `result` |
| `/internal/media-tasks/{id}/fail` | `media_task_*` | `worker_id`, `reason` |

Unknown fields are refused rather than ignored: a worker and a control plane that
disagree about the callback shape should be loud.

### Progress is best-effort; verdicts are not

This distinction is deliberate and it is the reason the two are implemented
differently in `engine/beam_app.py`.

A lost **progress** post is cosmetic — the next one supersedes it — so it is
swallowed. A lost **verdict** strands the work forever: an upload sits
`uploaded_unverified` with its bytes in the bucket and nothing able to process
them; a media task sits `queued` with a user watching it. So a failed verdict post
**raises**, which makes the platform retry the whole task. That is only safe
because every verdict is idempotent (below) and every handler is deterministic and
writes to a key derived from its subject, so running one twice produces the same
object.

### Every verdict is idempotent, and says whether it applied

Each verdict route answers `{"applied": true|false}` with a **200 either way**.

`applied: false` means the row had already left the state the write was guarded
on — a retried callback, which the platform produces whenever a post did not land.
It is not an error: the worker's job is done, and returning one would make it
retry forever.

The guard is always in the SQL, never a read followed by a write:

```sql
update hidevideo.media_tasks
   set state = 'completed', ...
 where id = $1 and state in ('pending', 'queued')
```

Two concurrent verdicts both try; one row is affected; the other is told
`applied: false`. A read-then-write would let both proceed.

---

## State machines

### A job

    pending ──dispatch accepted──▶ queued ──first progress──▶ processing ──▶ completed
       │                             │                            │            failed
       └──── the reconciler sweeps ──┴────────────────────────────┘            blocked

- **`pending`** means admitted but not yet handed to the platform. A job whose
  dispatch failed is *left* pending — it has no `dispatched_at`, which is exactly
  what the reconciler sweeps — rather than failed outright. Before the reconciler
  existed, an undispatched job was invisible work nothing would ever claim, and
  failing it was the lesser evil.
- **`queued`** means the platform has it. There is no lease: the platform owns
  worker liveness, so the reconciler watches `dispatched_at` instead.
- **`processing`** is entered by the *first progress callback*. That callback is
  the only evidence a worker picked the job up, and it is the equivalent of the
  lease claim the old Postgres-polling worker performed.
- **`blocked`** is terminal like `failed`, but it is a policy decision rather than
  a fault, so it carries a stable reason code instead of a diagnostic.
- Nothing may move a job out of a terminal state.

### An upload

    multipart_uploading ─▶ multipart_completing ─▶ uploaded_unverified ─▶ available
                                                            │
                                                            └──▶ rejected (object deleted)

An upload is not processable until `available`. `POST /api/process` refuses
anything else: dispatching a job for unvalidated bytes means paying for a
container to open a file that may have been rejected. A rejected upload has its
object deleted by the worker — the bytes failed validation, so nothing may read
them, and leaving them costs storage.

### A media task

    pending ──dispatch accepted──▶ queued ──▶ completed
                                          └─▶ failed

There is deliberately no `processing`: a media-task worker reports once and never
reports progress, so a state nothing writes would still be a state everything
reading the table has to handle.

---

## Invariants that must survive any change here

These are the properties the Postgres lease queue had, which the plan required be
ported rather than dropped.

1. **At-most-once completion.** Every terminal write is guarded on a non-terminal
   state. A retried callback cannot complete a job twice, and cannot resurrect a
   failed one.
2. **Crash safety without a lease.** The platform owns liveness; the reconciler
   owns the gap between the two systems. It sweeps `pending` (never dispatched),
   `queued` (accepted, never started) and `processing` (went quiet) on separate
   timeouts, all of them deliberately generous — sweeping early restarts a job
   that was working and throws away the GPU time it had already spent.
3. **Retries with a dead-letter path.** A job carries `attempt_count` against
   `max_attempts`; when they run out it is failed with a reason rather than
   retried forever. Media tasks count too, and lower, because a user is waiting on
   one right now. Upload validation deliberately does *not* count: it is a cheap
   deterministic probe, its worker deletes the object when it genuinely fails, and
   a file that keeps timing out is an operational problem rather than a user error.
4. **Priority and queue order.** `priority` desc, then `queue_sequence`, on a
   partial index over `pending`.
5. **Per-user and global quotas**, taken under a transaction-scoped advisory lock.
   The lock number is shared with the Python enqueue path *on purpose*: the two
   stacks have to serialise against each other, not merely against themselves, or
   two concurrent admissions — one per stack — both read the quota as free.
6. **One sweeper.** The reconciler holds a session-level advisory lock on a single
   acquired connection, so two instances cannot re-dispatch the same job.
7. **The row is the record of what exists.** Nothing deletes an object the
   database still points at. A compression writes to a *new* key, the control plane
   repoints the row guarded on the key it was asked to replace, and only then is
   the superseded object deleted. A worker deleting first would lose the media
   whenever its callback did not land.

---

## Object key layout

Keys are built by the control plane and never from anything a user supplied. A
filename reaching a download header is a different value entirely.

    uploads/<owner>/<upload>/original<ext>
    results/<owner>/<job>/attempt-<n>/output<ext>
    media/<owner>/<subject>/<name><ext>

The media key is derived from the *subject* rather than the task id, so a
re-dispatched task overwrites its own output instead of leaving one orphan per
attempt.

---

## Changing this contract

The parts that are pinned by tests, and where:

| What | Pinned by |
|---|---|
| The pool table, in all three copies | `tests/test_beam_dispatch_schema.py` (reads `POOL_MODULES` with `ast`) |
| The dispatch payload field names | `go/internal/dispatch/contract_test.go` |
| Media-task states and kinds, Go against the migration | `tests/test_media_tasks_migration.py` |
| The public failure-message table, across both languages | `go/internal/labels/labels_test.go` (`TestPublicErrorMessagesMatchPython`, which reads the keys out of `labels.py`) |
| The Alembic revision both stacks gate on | `tests/test_media_tasks_migration.py` |

A change that is safe to make in one release: adding a field to a payload that
the other side ignores. A change that is not: renaming a field, narrowing a state
set, or tightening a guard — each needs both stacks deployed together, and the
migration ordered before the rollout that reads it.
