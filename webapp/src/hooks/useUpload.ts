"use client";

/**
 * One upload at a time, as a piece of screen state.
 *
 * The uploader itself knows nothing about React; this holds the parts a
 * component needs — where it is, what went wrong, how to stop it — and makes
 * sure a component that goes away does not leave a transfer running or set
 * state on something unmounted.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import {
  abortUpload,
  uploadFile,
  type UploadProgress,
  type UploadResult,
  type UploadTransport,
} from "@/lib/upload";

export type UploadStatus = "idle" | "working" | "done" | "error";

export interface UploadController {
  status: UploadStatus;
  progress: UploadProgress | null;
  result: UploadResult | null;
  error: string | null;
  /** Begin. Replaces whatever the previous attempt left behind. */
  start: (file: File) => void;
  /** Stop the transfer and release the upload server side. */
  cancel: () => void;
  /** Back to an empty form, without touching the server. */
  reset: () => void;
}

export function useUpload(): UploadController {
  const [status, setStatus] = useState<UploadStatus>("idle");
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const controller = useRef<AbortController | null>(null);
  // Kept so a cancel can release the upload on the server, not just stop the
  // browser: the two are different things, and only one of them frees quota.
  const opened = useRef<{ id: string; transport: UploadTransport } | null>(null);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      // Leaving the screen stops the transfer. The upload row stays — it can
      // be resumed — but nothing should keep uploading into a page that is
      // gone.
      controller.current?.abort();
    };
  }, []);

  const start = useCallback((file: File) => {
    controller.current?.abort();
    const attempt = new AbortController();
    controller.current = attempt;
    opened.current = null;

    setStatus("working");
    setProgress(null);
    setResult(null);
    setError(null);

    void uploadFile(file, {
      signal: attempt.signal,
      onStarted: (id, transport) => {
        opened.current = { id, transport };
      },
      onProgress: (update) => {
        if (live.current && !attempt.signal.aborted) setProgress(update);
      },
    }).then(
      (finished) => {
        if (!live.current || attempt.signal.aborted) return;
        opened.current = null;
        setResult(finished);
        setStatus("done");
      },
      (cause: unknown) => {
        if (!live.current) return;
        // A cancel is not a failure, and the screen has already been put back
        // to idle by whoever asked for it.
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(messageFor(cause));
        setStatus("error");
      },
    );
  }, []);

  const cancel = useCallback(() => {
    controller.current?.abort();
    controller.current = null;

    const open = opened.current;
    opened.current = null;
    if (open !== null) void abortUpload(open.id, open.transport);

    setStatus("idle");
    setProgress(null);
    setError(null);
  }, []);

  const reset = useCallback(() => {
    setStatus("idle");
    setProgress(null);
    setResult(null);
    setError(null);
  }, []);

  return { status, progress, result, error, start, cancel, reset };
}

/**
 * Every error this can produce already carries a sentence meant for a person —
 * the API's `detail`, the worker's rejection reason, the unsupported-format
 * message. Only a genuinely unknown throw needs one invented.
 */
function messageFor(cause: unknown): string {
  if (cause instanceof ApiError) return cause.message;
  if (cause instanceof Error && cause.message !== "") return cause.message;
  return "Não foi possível enviar o arquivo.";
}
