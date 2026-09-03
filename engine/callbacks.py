"""Delivering a verdict to the control plane, and what happens when it cannot be.

A worker holds no database credential. Everything it learns — a job finished,
an upload is valid, a compression produced these bytes — reaches the system as
an HTTP callback to `/internal/*`, and a callback that does not land is work
that did not happen as far as anything else is concerned.

That makes the delivery itself worth a module. Two distinctions carry it:

**Transient against permanent.** A refused connection, a timeout, a 502 while
the control plane rolls over, a 429 — all of those are worth trying again, and
trying again is nearly free next to the work whose result is being reported. A
401 is not: the token is wrong and will still be wrong in four seconds. A 404
is not: the job does not exist. Retrying those turns a clear misconfiguration
into a slow one, so they fail immediately and loudly.

**Retried here against retried by the platform.** The retries in this file cost
one HTTP request each. A platform-level retry re-runs the whole task, which for
a pipeline job means minutes of GPU. So the ladder is: try to deliver a few
times over about fifteen seconds; if that fails, raise `CallbackDeliveryError`,
which is the *only* exception this system asks Runpod to retry a task for. Every
`@task_queue` in `engine/runpod_handler.py` lists exactly that type in `retry_for`,
and it has to be exactly that type — Runpod's runner compares with
`type(error) is listed`, not `isinstance`, so a base class in that list catches
nothing and `Exception` in that list catches nothing at all.

A repeated verdict is safe to send. The control plane answers a callback for a
job, upload or task that has already reached a terminal state with a 200 and
`applied: false`, so a delivery that succeeded but whose response was lost costs
one redundant request rather than a contradiction.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)


class CallbackDeliveryError(Exception):
    """The control plane could not be reached, after retrying.

    The one exception type this system asks the worker platform to retry a task
    for. It means the work may well have succeeded and nothing knows: running
    the task again is the only way to find out, and it is what the platform is
    asked to do.
    """


class CallbackRefused(Exception):
    """The control plane answered, and its answer was no.

    A wrong token, an unknown job, a body it will not accept. Retrying changes
    nothing, so this is terminal by design and is deliberately absent from
    `retry_for`.
    """


# Statuses worth trying again. 429 is the platform asking for exactly that;
# 408 and 425 are the two 4xx that describe timing rather than the request; 5xx
# is the control plane being restarted, redeployed or briefly overwhelmed, all
# of which end.
_RETRYABLE_STATUSES = frozenset({408, 425, 429})

# Five attempts over roughly fifteen seconds of waiting: 1, 2, 4, 8. Long
# enough to cross a Fly rollout, short enough that a genuinely unreachable API
# does not hold a GPU container for a minute before the platform can retry it.
# No jitter: this is a handful of workers reporting independent events, not a
# fleet stampeding one endpoint on a shared schedule.
_ATTEMPTS = 5
_BACKOFF_SECONDS = 1.0
_BACKOFF_CAP_SECONDS = 8.0


def deliver(
    url: str,
    payload: dict,
    *,
    token: str,
    timeout: float,
    attempts: int = _ATTEMPTS,
    sleep=time.sleep,
) -> None:
    """POST a verdict, retrying what is worth retrying.

    Raises `CallbackRefused` if the control plane answered and refused, and
    `CallbackDeliveryError` if it could not be reached within `attempts`.
    Returns None on success, because there is nothing in the response any
    caller here needs.
    """
    body = json.dumps(payload).encode("utf-8")
    last: Exception | None = None

    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout):
                return
        except urllib.error.HTTPError as error:
            if not (error.code in _RETRYABLE_STATUSES or error.code >= 500):
                # Read the body before the handle closes: the control plane
                # says why in it, and a refusal with no reason is a support
                # ticket rather than a log line.
                detail = ""
                try:
                    detail = error.read().decode("utf-8", "replace")[:500]
                except Exception:  # pragma: no cover - the handle may be spent
                    pass
                raise CallbackRefused(f"{url} answered {error.code}: {detail}") from error
            last = error
        except (urllib.error.URLError, OSError) as error:
            # A refused connection, a DNS failure or a timeout can arrive as
            # URLError or as a bare OSError depending on where it happened, and
            # the two are not reliably distinguishable at this level.
            last = error

        if attempt < attempts:
            delay = min(_BACKOFF_SECONDS * (2 ** (attempt - 1)), _BACKOFF_CAP_SECONDS)
            logger.warning(
                "callback to %s failed (attempt %d/%d): %s; retrying in %.1fs",
                url, attempt, attempts, last, delay,
            )
            sleep(delay)

    raise CallbackDeliveryError(f"{url} unreachable after {attempts} attempts: {last}")


def deliver_best_effort(url: str, payload: dict, *, token: str, timeout: float) -> None:
    """POST something whose loss costs nothing, once.

    Progress is the only caller. The next report supersedes this one, so a
    dropped frame is a bar that moves late — while a raise here would end a job
    that was about to succeed. Retrying would not even help: by the time a
    retry landed, the percentage in it would be stale.
    """
    try:
        deliver(url, payload, token=token, timeout=timeout, attempts=1)
    except (CallbackDeliveryError, CallbackRefused) as error:
        logger.debug("progress callback to %s dropped: %s", url, error)
