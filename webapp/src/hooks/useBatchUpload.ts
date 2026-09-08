"use client";

/**
 * Many uploads at once, as a piece of screen state.
 *
 * `useUpload` holds one transfer. This holds up to twenty, and the difference
 * is not the count — it is that a batch cannot fail as a unit. Nineteen good
 * videos must survive the twentieth being a `.txt`, so every file carries its
 * own status, its own progress and its own error, and the run itself never
 * rejects: a failure is written onto the file it belongs to and the pool moves
 * on to the next one.
 *
 * Two things are the server's, not this hook's, and they shape everything
 * below: an upload reservation counts against the account's incomplete-upload
 * quota from the moment it is opened until it is completed, and a released
 * reservation is the only way to give one back. That is why the window is
 * narrow and why a file that fails is released immediately instead of being
 * left resumable.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  abortUpload,
  describeFile,
  describeUploadFailure,
  forgetResume,
  uploadFile,
  watchValidation,
  type UploadProgress,
  type UploadResult,
  type UploadTransport,
} from "@/lib/upload";
import type { UploadValidation } from "@/hooks/useUpload";

/**
 * How many files one batch takes.
 *
 * Twenty, because that is what the product already promises: `MAX_BATCH_SIZE`
 * in `frontend/js/upload.js`, pinned by `tests/test_batch_limit_frontend.py`.
 * The refusal below is that page's sentence too — a user who has seen one of
 * these screens should not be told a different number by the other.
 */
export const MAX_BATCH_SIZE = 20;

/**
 * How many files upload at the same time.
 *
 * Two, and it is the quota that decides it rather than the bandwidth.
 * `HIDEVIDEO_MAX_INCOMPLETE_UPLOADS_PER_USER` defaults to three
 * (`go/internal/config/config.go`), and `uploads.Store.ReserveMultipart`
 * refuses the reservation past it with `ErrTooManyIncomplete` — a 400 whose
 * message is about the account and not about the file that happened to ask.
 * Twenty at once would earn seventeen of those; three would sit exactly on the
 * ceiling, so the same account uploading in another tab would push this batch
 * over it. Two leaves a slot spare.
 *
 * The bandwidth argument points the same way. The direct transport already
 * runs up to six parts of a single file in parallel and halves that when the
 * bucket pushes back, so two files is already a dozen PUTs in flight; adding
 * files past that does not move more bytes, it only makes every bar crawl and
 * postpones the moment the first file is usable.
 */
const CONCURRENCY = 2;

/** Where one file in the batch is. */
export type BatchItemStatus = "queued" | "working" | "done" | "error" | "cancelled";

/** One file in the batch, with everything a card shows about it. */
export interface BatchItem {
  /**
   * React's key. Not the file name and not the index: two chosen files can
   * share a name, and a key that repeats makes one card render over the other.
   */
  id: string;
  file: File;
  status: BatchItemStatus;
  progress: UploadProgress | null;
  result: UploadResult | null;
  /** This file's own reason, never the batch's. */
  error: string | null;
  /**
   * Where this file's verdict is. `pending` is a finished upload nobody has
   * opened yet — usable, and not waiting on anything.
   */
  validation: UploadValidation;
  validationError: string | null;
}

/** `working` while anything is queued or in flight; `settled` once nothing is. */
export type BatchStatus = "idle" | "working" | "settled";

export interface BatchController {
  items: BatchItem[];
  status: BatchStatus;
  /** Send these files, replacing whatever a previous batch left on screen. */
  start: (files: File[]) => void;
  /** Re-run only the files that failed or were cancelled. */
  retryFailed: () => void;
  /** Stop everything in flight and release what it had reserved. */
  cancel: () => void;
  /** Back to an empty screen. Releases anything still open first. */
  reset: () => void;
}

/**
 * Trim a selection to what a batch accepts, with the sentence to show when it
 * had to be trimmed.
 *
 * Exported so a screen can say so at the moment of choosing rather than after
 * the send button; `start` applies the same limit anyway, because a caller that
 * skipped this must still not be able to open twenty-five reservations.
 *
 * The excess is dropped and the rest is kept, which is what the legacy page
 * did: refusing the whole selection would punish someone for a count they can
 * fix by looking at the list.
 */
export function limitSelection(files: File[]): { files: File[]; refusal: string | null } {
  if (files.length <= MAX_BATCH_SIZE) return { files, refusal: null };
  return {
    files: files.slice(0, MAX_BATCH_SIZE),
    refusal: `Máximo de ${MAX_BATCH_SIZE} vídeos por vez. Você selecionou ${files.length}.`,
  };
}

export function useBatchUpload(): BatchController {
  const [items, setItems] = useState<BatchItem[]>([]);

  /**
   * The list lives in a ref and is mirrored into state, rather than living in
   * state.
   *
   * A pool of workers has to read and write the same list while it runs. Doing
   * that through `items` would give every worker the snapshot its closure was
   * created with, so the last one to report would overwrite the other nineteen
   * files' progress with the values they had when it started.
   */
  const entries = useRef<BatchItem[]>([]);
  const controller = useRef<AbortController | null>(null);
  const live = useRef(true);
  const sequence = useRef(0);

  /**
   * The uploads this hook has opened and not finished, by item id.
   *
   * Each one is a reservation the account is being charged a quota slot for,
   * so this is the list of what has to be released — on a cancel, on a
   * failure, and on the way out of the screen.
   */
  const opened = useRef(new Map<string, { id: string; transport: UploadTransport; file: File }>());

  /**
   * Background verdict watchers, by item id.
   *
   * One per finished-but-unverified upload. Nothing waits on these — they fill
   * in the facts, or report a refusal, whenever a worker gets to the file.
   */
  const watchers = useRef(new Map<string, () => void>());

  const stopWatching = useCallback(() => {
    for (const cancelWatch of watchers.current.values()) cancelWatch();
    watchers.current.clear();
  }, []);

  const publish = useCallback(() => {
    // Copied on the way out, so the array React is rendering is never the one
    // the pool is about to rebuild under it.
    if (live.current) setItems([...entries.current]);
  }, []);

  const patch = useCallback(
    (id: string, changes: Partial<Omit<BatchItem, "id" | "file">>) => {
      entries.current = entries.current.map((entry) =>
        entry.id === id ? { ...entry, ...changes } : entry,
      );
      publish();
    },
    [publish],
  );

  /**
   * Hand back every reservation this hook still holds.
   *
   * Aborting the fetches only stops the browser; the server goes on holding an
   * upload nobody will finish, and with a quota of three a screenful of
   * abandoned reservations means the account's next upload is refused for a
   * reason nothing on screen explains. Best-effort by nature — `abortUpload`
   * swallows its own failures and the server's sweep collects whatever a
   * closing tab could not send.
   */
  const release = useCallback(() => {
    for (const open of opened.current.values()) {
      void abortUpload(open.id, open.transport);
      forgetResume(open.file);
    }
    opened.current.clear();
    stopWatching();
  }, [stopWatching]);

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      controller.current?.abort();
      release();
    };
  }, [release]);

  /**
   * One file, start to finish. Never rejects: whatever happens is recorded on
   * the item, because a throw here would take the pool — and the other files —
   * down with it.
   */
  const runOne = useCallback(
    async (entry: BatchItem, attempt: AbortController): Promise<void> => {
      try {
        // Refuse an unusable file before it is sent, exactly as the single-file
        // screen does. Here it also has to be *visible*: the legacy page
        // filtered these out of the selection before counting it, and a file
        // that vanishes without a word is how someone processes nineteen videos
        // and never notices the twentieth was never sent.
        describeFile(entry.file);
      } catch (cause) {
        patch(entry.id, { status: "error", error: describeUploadFailure(cause) });
        return;
      }

      patch(entry.id, { status: "working", progress: null, error: null });

      try {
        const finished = await uploadFile(entry.file, {
          signal: attempt.signal,
          onStarted: (id, transport) => {
            // A reservation that is handed over after the cancel has already
            // swept has to be released here, by the only code that will ever
            // hold its id: `uploadFile` is about to throw on the aborted
            // signal, and the catch below looks the upload up in this map and
            // would find nothing. Narrow, but it is the window a user opens by
            // dropping twenty files and immediately pressing Cancelar, and
            // what leaks through it is quota slots.
            if (attempt.signal.aborted) {
              void abortUpload(id, transport);
              forgetResume(entry.file);
              return;
            }
            opened.current.set(entry.id, { id, transport, file: entry.file });
          },
          onAssembled: () => {
            // A reservation stops being releasable at assembly, not at
            // resolution. Past this line the id names a real object in the
            // bucket, and the catch below would delete it — which is what
            // happened to every batch upload while the verdict was awaited
            // here and the worker tier did not exist.
            opened.current.delete(entry.id);
          },
          onProgress: (update) => {
            if (live.current && !attempt.signal.aborted) patch(entry.id, { progress: update });
          },
        });
        if (!live.current || attempt.signal.aborted) return;
        patch(entry.id, {
          status: "done", result: finished, progress: null,
          validation: finished.validation,
        });

        if (finished.validation === "pending") {
          // Staggered, because twenty of these starting together would be a
          // poll storm against an endpoint that is only filling in a caption.
          watchers.current.set(
            entry.id,
            watchValidation(finished.uploadId, {
              settled: (mediaInfo) => {
                if (!live.current) return;
                watchers.current.delete(entry.id);
                const current = entries.current.find((item) => item.id === entry.id);
                patch(entry.id, {
                  validation: "passed",
                  result: current?.result == null ? null : { ...current.result, mediaInfo, validation: "passed" },
                });
              },
              rejected: (reason) => {
                if (!live.current) return;
                watchers.current.delete(entry.id);
                patch(entry.id, {
                  status: "error", validation: "rejected", validationError: reason, error: reason,
                });
              },
            }, { initialDelay: 2000 }),
          );
        }
      } catch (cause) {
        const open = opened.current.get(entry.id);
        opened.current.delete(entry.id);
        if (open !== undefined) {
          // Released rather than left resumable, which is where this differs
          // from the single-file hook on purpose. One abandoned reservation is
          // a chance to resume; five of them, in a batch of twenty, are three
          // quota slots gone and every file after them refused with
          // `ErrTooManyIncomplete` — a failure that has nothing to do with the
          // file it lands on. Retrying re-sends the bytes, which is the cheaper
          // of the two prices.
          //
          // Only reachable for an upload that never assembled: `onAssembled`
          // takes it out of the map, so a finished object cannot be deleted
          // by a later failure.
          void abortUpload(open.id, open.transport);
          forgetResume(open.file);
        }
        // The signal first, then the error's shape. A cancelled file is
        // cancelled whatever the pool happened to throw on the way out — and
        // it does not always throw AbortError, because it rethrows the first
        // failure it recorded rather than the last one it saw. Reporting that
        // as this file's error would put a red card in a batch the person had
        // just stopped.
        if (
          attempt.signal.aborted ||
          (cause instanceof DOMException && cause.name === "AbortError")
        ) {
          if (live.current) patch(entry.id, { status: "cancelled", progress: null });
          return;
        }
        if (!live.current) return;
        patch(entry.id, {
          status: "error",
          error: describeUploadFailure(cause),
          progress: null,
        });
      }
    },
    [patch],
  );

  /**
   * A pool of `CONCURRENCY` workers over a shared cursor, rather than slicing
   * the list into fixed groups: a batch of one 4 GB video and nineteen small
   * ones would otherwise leave a worker idle for as long as the big one takes.
   */
  const runAll = useCallback(
    async (queue: BatchItem[], attempt: AbortController): Promise<void> => {
      let next = 0;
      const take = (): BatchItem | undefined => {
        const entry = queue[next];
        next += 1;
        return entry;
      };

      const worker = async (): Promise<void> => {
        for (let entry = take(); entry !== undefined; entry = take()) {
          if (attempt.signal.aborted) return;
          await runOne(entry, attempt);
        }
      };

      const workers: Promise<void>[] = [];
      for (let index = 0; index < Math.min(CONCURRENCY, queue.length); index += 1) {
        workers.push(worker());
      }
      await Promise.all(workers);
    },
    [runOne],
  );

  const start = useCallback(
    (chosen: File[]) => {
      controller.current?.abort();
      release();

      const attempt = new AbortController();
      controller.current = attempt;

      const queue = limitSelection(chosen).files.map<BatchItem>((file) => {
        sequence.current += 1;
        return {
          id: `f${sequence.current}`,
          file,
          status: "queued",
          progress: null,
          result: null,
          error: null,
          validation: null,
          validationError: null,
        };
      });

      entries.current = queue;
      publish();
      void runAll(queue, attempt);
    },
    [publish, release, runAll],
  );

  const retryFailed = useCallback(() => {
    // Only from a settled batch. Re-running while files are in flight would
    // need a second pool, and two pools cannot honour one concurrency window.
    if (entries.current.some((entry) => entry.status === "queued" || entry.status === "working")) {
      return;
    }
    const queue = entries.current.filter(
      (entry) => entry.status === "error" || entry.status === "cancelled",
    );
    if (queue.length === 0) return;

    const attempt = new AbortController();
    controller.current = attempt;

    for (const entry of queue) {
      patch(entry.id, { status: "queued", error: null, progress: null });
    }
    void runAll(queue, attempt);
  }, [patch, runAll]);

  const cancel = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    release();

    // The files that did land stay as they are. A cancel is not an undo, and
    // hiding a finished upload would lose the only copy of its id.
    entries.current = entries.current.map((entry) =>
      entry.status === "queued" || entry.status === "working"
        ? { ...entry, status: "cancelled", progress: null }
        : entry,
    );
    publish();
  }, [publish, release]);

  const reset = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    release();
    entries.current = [];
    publish();
  }, [publish, release]);

  const status: BatchStatus =
    items.length === 0
      ? "idle"
      : items.some((entry) => entry.status === "queued" || entry.status === "working")
        ? "working"
        : "settled";

  return { items, status, start, retryFailed, cancel, reset };
}
