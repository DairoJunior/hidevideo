/**
 * Watching a job.
 *
 * Three transports, tried in order, because the one that works depends on what
 * sits between the browser and the API:
 *
 * 1. **Server-sent events** (`/api/progress/{id}/events`). Plain HTTP, so it
 *    survives proxies that will not carry an Upgrade, and `EventSource`
 *    reconnects on its own using the `retry:` the server sends.
 * 2. **WebSocket** (`/ws/progress/{id}`). Kept because the API serves it
 *    bit-compatibly for the legacy client, and it is the better transport
 *    where an intermediary buffers event streams despite `X-Accel-Buffering`.
 * 3. **Polling** `/api/status/{id}`. Always works. Costs a request a second.
 *
 * The demotion rule is the subtle part: a transport is abandoned only if it
 * never delivered a frame. Once one has worked, a later drop is a network
 * event, not evidence that the transport is unavailable — and `EventSource`
 * in particular reports the *server closing a finished stream* as an error,
 * so demoting on any error would move every completed job to the next
 * transport for no reason.
 */

import { request, type MediaInfo } from "./api";

/** The states a job can be in. Three of them stop. */
export type JobState =
  | "pending"
  | "queued"
  | "processing"
  | "completed"
  | "failed"
  /**
   * Refused by content screening rather than broken. HV5 screens the media and
   * a refusal is a terminal decision, not an error — the schema has carried the
   * state since migration 0009 and the API returns it, but this union did not
   * list it, so `isTerminal` said false and the screen waited for a job that
   * had already stopped.
   */
  | "blocked"
  | "cancelled"
  | "interrupted"
  | "expired";

/**
 * One progress frame, the shape both streams emit and the poll is mapped onto,
 * so a consumer sees one thing whichever transport is carrying it.
 */
export interface ProgressFrame {
  job_id: string;
  status: JobState;
  percent: number;
  stage: string;
  frame_current: number;
  frame_total: number;
  message: string;
  /** Present on a failed job, and on a blocked one as the masked reason. */
  error?: string;
}

export type Transport = "sse" | "websocket" | "poll";

/**
 * A job that vanished mid-stream — deleted, or expired out from under the
 * watcher. The server sends `{error, status: "not_found"}`, which has none of
 * the other fields, so it is recognised by its status rather than parsed as a
 * frame.
 */
export class JobVanished extends Error {
  constructor(message: string) {
    super(message || "Este processamento não existe mais. Ele pode ter expirado: a mídia é apagada após 24 h.");
    this.name = "JobVanished";
  }
}

/** The three the API's stream loop closes on. The rest are terminal in the
 * schema but that loop does not close on them, so neither does this — see
 * `jobs.Snapshot.Terminal` in the control plane, which is the same list. */
export function isTerminal(status: JobState): boolean {
  return status === "completed" || status === "failed" || status === "blocked";
}

export interface WatchOptions {
  onFrame: (frame: ProgressFrame, transport: Transport) => void;
  /** Called once, when the job stops moving. */
  onDone?: (frame: ProgressFrame) => void;
  /** Called for a failure the watcher cannot recover from. */
  onError?: (error: Error) => void;
}

const POLL_INTERVAL_MS = 1000;

const apiOrigin = process.env.NEXT_PUBLIC_API_ORIGIN ?? "";

function streamURL(path: string): string {
  return `${apiOrigin}${path}`;
}

/**
 * Where the WebSocket lives.
 *
 * Derived from the API origin so a build pointed at another control plane
 * still connects, and from the page's protocol otherwise — `wss:` on a secure
 * page, because a browser refuses a plain `ws:` from one.
 */
function socketURL(jobId: string): string {
  const base =
    apiOrigin === "" ? window.location.origin : apiOrigin;
  const url = new URL(`/ws/progress/${encodeURIComponent(jobId)}`, base);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

/**
 * Decide what an incoming payload is.
 *
 * Returns null for anything unrecognised rather than throwing: a heartbeat, a
 * future field, or a frame from a newer server should not tear down a stream
 * that is otherwise working.
 */
function readPayload(raw: string): ProgressFrame | JobVanished | null {
  let decoded: unknown;
  try {
    decoded = JSON.parse(raw);
  } catch {
    return null;
  }
  if (decoded === null || typeof decoded !== "object") return null;

  const payload = decoded as Record<string, unknown>;
  if (payload["status"] === "not_found") {
    return new JobVanished(String(payload["error"] ?? ""));
  }
  if (typeof payload["job_id"] !== "string" || typeof payload["status"] !== "string") {
    return null;
  }
  return {
    job_id: payload["job_id"],
    status: payload["status"] as JobState,
    percent: numberOr(payload["percent"], 0),
    stage: String(payload["stage"] ?? ""),
    frame_current: numberOr(payload["frame_current"], 0),
    frame_total: numberOr(payload["frame_total"], 0),
    message: String(payload["message"] ?? ""),
    ...(typeof payload["error"] === "string" ? { error: payload["error"] } : {}),
  };
}

function numberOr(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

/**
 * Watch a job until it stops, and return a function that stops watching.
 *
 * Every transport is torn down by that function, including the timers, so a
 * component leaving the screen leaves nothing behind.
 */
export function watchJob(jobId: string, options: WatchOptions): () => void {
  let stopped = false;
  let cleanup: (() => void) | null = null;

  /**
   * Install a transport's teardown, running the previous one first.
   *
   * Every rung assigns `cleanup`, and a plain assignment loses the rung it
   * replaces: a WebSocket that demoted to polling was never closed, and the
   * poll timer that overwrote its teardown became the only thing the caller's
   * stop function could reach. Anything the demotion left running then ran for
   * the life of the page.
   */
  const handOverTo = (next: () => void) => {
    const previous = cleanup;
    cleanup = next;
    previous?.();
  };

  const finish = (frame: ProgressFrame) => {
    if (stopped) return;
    stopped = true;
    cleanup?.();
    options.onDone?.(frame);
  };

  const fail = (error: Error) => {
    if (stopped) return;
    stopped = true;
    cleanup?.();
    options.onError?.(error);
  };

  /** Hand a payload to the caller, and stop if the job has stopped. */
  const deliver = (payload: ProgressFrame | JobVanished | null, transport: Transport) => {
    if (stopped || payload === null) return;
    if (payload instanceof JobVanished) {
      fail(payload);
      return;
    }
    options.onFrame(payload, transport);
    if (isTerminal(payload.status)) finish(payload);
  };

  // --- the ladder ---------------------------------------------------------

  const startPolling = () => {
    if (stopped) return;
    let inFlight = false;

    const tick = async () => {
      if (stopped || inFlight) return;
      inFlight = true;
      try {
        const status = await request<{
          job_id: string;
          status: JobState;
          progress: {
            percent: number;
            stage: string;
            frame_current: number;
            frame_total: number;
            message: string;
          };
          error: string | null;
        }>(`/api/status/${encodeURIComponent(jobId)}`);

        deliver(
          {
            job_id: status.job_id,
            status: status.status,
            percent: status.progress.percent,
            stage: status.progress.stage,
            frame_current: status.progress.frame_current,
            frame_total: status.progress.frame_total,
            message: status.progress.message,
            ...(status.error === null ? {} : { error: status.error }),
          },
          "poll",
        );
      } catch {
        // A blip is not the end of the poll; the next tick asks again. There
        // is nothing left to fall back to, so giving up here would strand a
        // job that is still running.
      } finally {
        inFlight = false;
      }
    };

    const timer = setInterval(() => void tick(), POLL_INTERVAL_MS);
    handOverTo(() => clearInterval(timer));
    void tick();
  };

  const startWebSocket = () => {
    if (stopped) return;
    let socket: WebSocket;
    try {
      socket = new WebSocket(socketURL(jobId));
    } catch {
      startPolling();
      return;
    }

    handOverTo(() => socket.close());

    socket.onmessage = (event) => {
      deliver(readPayload(String(event.data)), "websocket");
    };
    // Single-shot. A failing socket fires `onerror` and then `onclose`, and
    // both are the same event as far as this is concerned — without the guard
    // the pair started two poll loops, and only the second one was reachable
    // from the teardown.
    let handedOver = false;
    const drop = () => {
      if (stopped || handedOver) return;
      handedOver = true;
      // No distinction to draw here, unlike the event stream: polling is the
      // last rung, so a socket that never connected and one that dropped
      // after working both end up in the same place.
      startPolling();
    };
    socket.onerror = drop;
    socket.onclose = drop;
  };

  const startEventStream = () => {
    if (typeof EventSource === "undefined") {
      startWebSocket();
      return;
    }
    let delivered = false;
    let handedOver = false;
    const source = new EventSource(
      streamURL(`/api/progress/${encodeURIComponent(jobId)}/events`),
      // Same-origin in the deployed shape, so this only matters to a build
      // pointed at another control plane — where the session cookie is the
      // whole point.
      { withCredentials: true },
    );
    handOverTo(() => source.close());

    source.onmessage = (event) => {
      delivered = true;
      deliver(readPayload(event.data), "sse");
    };

    source.onerror = () => {
      if (stopped) return;
      if (delivered) {
        // The server closes the stream when the job finishes, and EventSource
        // reports that as an error before reconnecting on its own. Demoting
        // here would move every finished job to the next transport. Let it
        // reconnect; a terminal job just re-reads and closes again.
        return;
      }
      if (handedOver) return;
      handedOver = true;
      startWebSocket();
    };
  };

  startEventStream();

  return () => {
    if (stopped) return;
    stopped = true;
    cleanup?.();
  };
}

// --- results --------------------------------------------------------------

/** What `/api/results` reports once the job has stopped. */
export interface JobResults {
  job_id: string;
  status: JobState;
  results?: Record<string, unknown> | null;
  error?: string | null;
  progress?: { percent: number; stage: string };
}

export function fetchResults(jobId: string, signal?: AbortSignal): Promise<JobResults> {
  return request<JobResults>(
    `/api/results/${encodeURIComponent(jobId)}`,
    signal ? { signal } : {},
  );
}

/**
 * Where the media lives.
 *
 * All three answer 302 to a signed bucket URL that the browser fetches
 * directly, so a multi-gigabyte download never passes through the API. They
 * are addresses rather than fetches for exactly that reason: put them in an
 * `href` or a `src` and let the browser follow the redirect.
 */
export const media = {
  /** The finished file, as a download with its real name. */
  download(jobId: string): string {
    return streamURL(`/api/export/${encodeURIComponent(jobId)}`);
  },
  /**
   * The finished file at a resolution that has already been prepared.
   *
   * Only ever called after the rescale task completed: this route hands out
   * bytes and never starts work, so asking for a resolution nobody prepared is
   * a 404 rather than a wait.
   */
  downloadAt(jobId: string, resolution: string): string {
    return streamURL(
      `/api/export/${encodeURIComponent(jobId)}?resolution=${encodeURIComponent(resolution)}`,
    );
  },
  /** The finished file, for playing or showing in place. */
  result(jobId: string): string {
    return streamURL(`/api/stream/${encodeURIComponent(jobId)}`);
  },
  /** What was uploaded, for showing the two side by side. */
  original(uploadId: string): string {
    return streamURL(`/api/video/original/${encodeURIComponent(uploadId)}`);
  },
};

/** Whether the media facts describe something to show in an <img> or a <video>. */
export function looksLikeImage(info: MediaInfo | null | undefined): boolean {
  if (info === null || info === undefined) return false;
  // A probe reports `duration_sec` for a video and does not for a still —
  // `get_video_info` in engine/core/video_io.py is where the name comes from.
  // This checked `duration`, which no probe has ever emitted, so it answered
  // "image" for every video it was given. Nothing calls it yet, which is the
  // only reason that was invisible.
  return !("duration_sec" in info);
}
