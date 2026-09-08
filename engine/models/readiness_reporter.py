"""Model-readiness reporting for workers that hold no database credentials.

`prepare_worker_models()` wants a `model_repository`, and the one the legacy
Postgres-lease worker hands it (`PostgresModelRepository` in
backend/models/artifact_repository.py) writes `worker_model_inventory`
directly. A Runpod container must never open a Postgres connection — the Go
control plane is the sole writer — so this posts the same reports to
`POST /internal/workers/{worker_id}/models` instead, authenticated by the same
shared secret the job, upload and media-task callbacks use. The route writes
the same rows: the operator panel reads that table without knowing which stack
produced a row, so a Runpod container's readiness has to be indistinguishable
from a lease worker's.

Two failures have to be told apart, because they are not the same failure:

  * The report could not be delivered — a refused connection, a timeout, a 5xx.
    Logged, not raised. This container has verified its weights against the
    manifest's checksums and warmed them; it can process work. Blocking it
    because the control plane is having a bad minute would turn an operator
    panel outage into the whole fleet refusing to claim tasks, and every
    dropped report is superseded by the next container start anyway.
  * The control plane understood the report and refused it — any 4xx, or a 200
    saying the release is not the active one. Raised, which
    `prepare_worker_models()` turns into a blocked readiness and `on_start`
    turns into a container that never claims a task. That is the fail-closed
    gate working: weights the control plane has retired are the wrong weights,
    and a rejected shared secret means this container could not report a job's
    completion either, so anything it processed would be lost.

The gate itself is unchanged and still fails closed on everything it always
did — a checksum mismatch, a failed warm-up, a manifest that is not the release
this deploy was configured for.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from urllib.parse import quote

logger = logging.getLogger(__name__)


class ModelReleaseRejected(RuntimeError):
    """The control plane refused this container's model readiness report.

    Distinct from a transport failure on purpose: this one must reach
    `prepare_worker_models()`, which is what keeps the container out of the
    queue.
    """


class HttpModelRepository:
    """`prepare_worker_models()`'s `model_repository`, over HTTP.

    Deliberately the same method names and keyword arguments as
    `PostgresModelRepository`, so the readiness gate cannot tell the two apart
    and neither has to grow a branch for the other.
    """

    def __init__(self, base_url: str, token: str, release: str, timeout: float = 15.0):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._release = release
        self._timeout = timeout

    def active_release(self) -> dict:
        """The release this deploy was configured to run.

        Not a lookup: it is the container's own claim, and it exists so the
        gate can catch the deploy whose image and whose
        `HIDEVIDEO_MODEL_RELEASE` disagree — two independently set things. The
        control plane has the last word, and says it in the answer to the first
        report: a release it has retired, or never seeded, comes back refused
        and the container never claims a task. The claim is checked after the
        sync rather than before it, so a container with the wrong release does
        download weights it will not use — which costs bandwidth once and is
        the price of the worker not being allowed to ask the database anything.
        """
        return {"id": self._release, "release": self._release}

    def record_worker_state(
        self,
        *,
        worker_id: str,
        release_id: str,
        model_key: str,
        version: str,
        state: str,
        observed_sha256: str | None = None,
        message: str = "",
        verified_at=None,
    ) -> None:
        """Report one artifact's state, and act on what the answer says.

        `release_id` is whatever `active_release()` handed out, which here is
        the release string — a worker has never seen a release's uuid, so the
        control plane resolves the name to the row. `verified_at` becomes a
        flag rather than a timestamp: the row's clock belongs to the tier doing
        the write, exactly as it does when Python writes it itself, and a
        container's clock is not something an operator should sort a rollout by.
        """
        payload = {
            "release": release_id,
            # A list of one. The route takes a list because that is the shape a
            # whole pool's manifest has, and this stands in for
            # PostgresModelRepository call for call rather than buffering a
            # pass it cannot see the end of.
            "artifacts": [{
                "model_key": model_key,
                "version": version,
                "state": state,
                "message": message or "",
                "observed_sha256": observed_sha256 or "",
                "verified": verified_at is not None,
            }],
        }

        try:
            answer = self._post(worker_id, payload)
        except urllib.error.HTTPError as error:
            # Checked before URLError, which it subclasses: the whole point is
            # to separate "the control plane answered" from "nothing answered",
            # and catching the parent first would collapse them.
            if 400 <= error.code < 500:
                raise ModelReleaseRejected(
                    f"model_report_refused:{error.code}:{model_key}"
                ) from error
            logger.warning(
                "Model readiness report for %s could not be delivered: HTTP %s",
                model_key, error.code,
            )
            return
        except (urllib.error.URLError, OSError) as error:
            # A timed-out or refused connection can surface as a bare OSError
            # rather than always being wrapped in URLError, so both are caught
            # — the same reason HttpCallbackProgressSink catches both.
            logger.warning(
                "Model readiness report for %s could not be delivered: %s: %s",
                model_key, type(error).__name__, error,
            )
            return

        # Absent means an older control plane that does not answer with the
        # flag. Defaulting to True keeps a rolling deploy of the API from
        # bricking the fleet over a field it has not learned to send yet.
        if not answer.get("release_active", True):
            raise ModelReleaseRejected(f"release_not_active:{release_id}")

    def _post(self, worker_id: str, payload: dict) -> dict:
        request = urllib.request.Request(
            # Quoted because the worker id comes from the environment, and a
            # slash or a space in it would otherwise post to a route that does
            # not exist — a 404 read as a refusal, which is a confusing way to
            # find out about a typo.
            f"{self._base_url}/internal/workers/{quote(worker_id, safe='')}/models",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
        )
        with urllib.request.urlopen(request, timeout=self._timeout) as response:
            body = response.read()
        if not body:
            return {}
        try:
            return json.loads(body)
        except ValueError:
            # A 2xx with a body this cannot parse is still a delivered report;
            # only the release flag is lost, and defaulting it to "active"
            # keeps a working container working.
            logger.warning("Model readiness report answered with a body that is not JSON")
            return {}
