"use client";

/**
 * A job's progress, as screen state.
 *
 * The watcher itself knows nothing about React; this holds the latest frame,
 * which transport is carrying it, and the results once there are any — and
 * makes sure a component that goes away takes its stream with it.
 */

import { useEffect, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  fetchResults,
  watchJob,
  type JobResults,
  type ProgressFrame,
  type Transport,
} from "@/lib/progress";

export interface JobProgress {
  /** Null until the first frame arrives; the API sends one immediately. */
  frame: ProgressFrame | null;
  /** Which rung of the ladder is carrying it. Worth showing: polling is a
   * degraded mode and a stalled bar means something different there. */
  transport: Transport | null;
  /** Fetched once the job stops, because that is when there is one. */
  results: JobResults | null;
  error: string | null;
  done: boolean;
}

export function useJobProgress(jobId: string | null): JobProgress {
  const [frame, setFrame] = useState<ProgressFrame | null>(null);
  const [transport, setTransport] = useState<Transport | null>(null);
  const [results, setResults] = useState<JobResults | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (jobId === null || jobId === "") return;

    // A new job id is a new watch: clear what belonged to the old one rather
    // than leaving a finished job's results next to a fresh job's progress.
    setFrame(null);
    setTransport(null);
    setResults(null);
    setError(null);
    setDone(false);

    let live = true;
    const controller = new AbortController();

    const stop = watchJob(jobId, {
      onFrame: (next, via) => {
        if (!live) return;
        setFrame(next);
        setTransport(via);
      },
      onDone: (final) => {
        if (!live) return;
        setDone(true);
        // The artifact only exists once the job has stopped, so this is the
        // first moment worth asking for it. A failed job answers with its
        // reason, which the screen shows in place of a result.
        fetchResults(jobId, controller.signal).then(
          (payload) => {
            if (live) setResults(payload);
          },
          (cause: unknown) => {
            if (!live) return;
            if (cause instanceof DOMException && cause.name === "AbortError") return;
            // The job's own outcome is already known from the final frame, so
            // a failure here costs the artifact, not the verdict.
            if (final.status === "completed") {
              setError(
                cause instanceof ApiError
                  ? cause.message
                  : "Não foi possível carregar o resultado.",
              );
            }
          },
        );
      },
      onError: (cause) => {
        if (live) setError(cause.message);
      },
    });

    return () => {
      live = false;
      controller.abort();
      stop();
    };
  }, [jobId]);

  return { frame, transport, results, error, done };
}
