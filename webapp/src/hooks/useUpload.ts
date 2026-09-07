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
import {
  abortUpload,
  describeUploadFailure,
  forgetResume,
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
  // The file travels with it because releasing an upload also has to forget
  // that it could be resumed.
  const opened = useRef<{ id: string; transport: UploadTransport; file: File } | null>(null);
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
        opened.current = { id, transport, file };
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
        //
        // The signal is checked as well as the error's shape, and it has to
        // be: an abort usually surfaces as AbortError, but not always. The
        // part pool records the *first* failure it saw and rethrows that one
        // after the rest have unwound, so a part that had already been refused
        // — an expired signature, a 403 — is what comes out of a cancel that
        // followed it. Without this the screen went from idle back to a red
        // error the person had just dismissed, at the moment they were most
        // likely to be cancelling.
        if (attempt.signal.aborted) return;
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(describeUploadFailure(cause));
        setStatus("error");
      },
    );
  }, []);

  const cancel = useCallback(() => {
    controller.current?.abort();
    controller.current = null;

    const open = opened.current;
    opened.current = null;
    if (open !== null) {
      void abortUpload(open.id, open.transport);
      forgetResume(open.file);
    }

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
