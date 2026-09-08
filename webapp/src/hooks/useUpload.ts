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
  watchValidation,
  type UploadProgress,
  type UploadResult,
  type UploadTransport,
} from "@/lib/upload";
import type { MediaInfo } from "@/lib/api";

export type UploadStatus = "idle" | "working" | "done" | "error";

/**
 * What a worker has said about the file, once the upload itself is finished.
 *
 * `null` while there is no upload to have a verdict about. `pending` is not a
 * failure and not a wait — the upload is done and usable; a worker has simply
 * not opened the file yet, and may never, because the worker tier is allowed
 * to be absent.
 */
export type UploadValidation = "pending" | "passed" | "rejected" | null;

export interface UploadController {
  status: UploadStatus;
  progress: UploadProgress | null;
  result: UploadResult | null;
  error: string | null;
  validation: UploadValidation;
  /** Why the worker refused the file, when it did. */
  validationError: string | null;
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
  const [validation, setValidation] = useState<UploadValidation>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const controller = useRef<AbortController | null>(null);
  // Kept so a cancel can release the upload on the server, not just stop the
  // browser: the two are different things, and only one of them frees quota.
  // The file travels with it because releasing an upload also has to forget
  // that it could be resumed.
  //
  // Cleared at assembly, not at resolution. Past that point the reservation is
  // a real object, and releasing it would throw away every byte just sent.
  const opened = useRef<{ id: string; transport: UploadTransport; file: File } | null>(null);
  const watching = useRef<(() => void) | null>(null);
  const live = useRef(true);

  const stopWatching = useCallback(() => {
    watching.current?.();
    watching.current = null;
  }, []);

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      // Leaving the screen stops the transfer. The upload row stays — it can
      // be resumed — but nothing should keep uploading into a page that is
      // gone.
      controller.current?.abort();
      watching.current?.();
      watching.current = null;
    };
  }, []);

  const start = useCallback((file: File) => {
    controller.current?.abort();
    stopWatching();
    const attempt = new AbortController();
    controller.current = attempt;
    opened.current = null;

    setStatus("working");
    setProgress(null);
    setResult(null);
    setError(null);
    setValidation(null);
    setValidationError(null);

    void uploadFile(file, {
      signal: attempt.signal,
      onStarted: (id, transport) => {
        opened.current = { id, transport, file };
      },
      onAssembled: () => {
        opened.current = null;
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
        setValidation(finished.validation);

        // The upload is already done; this only fills in the facts, and only
        // if a worker ever gets to the file.
        if (finished.validation !== "pending") return;
        watching.current = watchValidation(finished.uploadId, {
          settled: (mediaInfo: MediaInfo | null) => {
            if (!live.current) return;
            setResult((prev) => (prev === null ? prev : { ...prev, mediaInfo, validation: "passed" }));
            setValidation("passed");
          },
          rejected: (reason: string) => {
            if (!live.current) return;
            setValidation("rejected");
            setValidationError(reason);
          },
        });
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
  }, [stopWatching]);

  const cancel = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    stopWatching();

    const open = opened.current;
    opened.current = null;
    if (open !== null) {
      void abortUpload(open.id, open.transport);
      forgetResume(open.file);
    }

    setStatus("idle");
    setProgress(null);
    setError(null);
    setValidation(null);
    setValidationError(null);
  }, [stopWatching]);

  const reset = useCallback(() => {
    stopWatching();
    setStatus("idle");
    setProgress(null);
    setResult(null);
    setError(null);
    setValidation(null);
    setValidationError(null);
  }, [stopWatching]);

  return {
    status, progress, result, error, validation, validationError,
    start, cancel, reset,
  };
}
