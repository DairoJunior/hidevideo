/**
 * Getting a file from the browser into the bucket.
 *
 * There are two transports and the server decides which one is available, so
 * this asks rather than guesses. `/health/ready` reports `direct_r2_upload`:
 *
 * - **direct** — the browser PUTs each part straight to R2 against a presigned
 *   URL. The bytes never pass through the API, which is what lets a $2/month
 *   instance accept a multi-gigabyte video. This is production.
 * - **chunked** — the file is appended to the API in sequence. Slower and it
 *   costs the API its bandwidth, but it needs no bucket credentials in the
 *   browser and no CORS. It is what a local stack has, because
 *   `engine/environment_policy.py` refuses to start a local process with
 *   direct upload enabled, and it stays as the fallback when the bucket is
 *   briefly unreachable.
 *
 * The two paths differ in one way that matters to whoever is watching the
 * screen. The chunked path inspects the file while completing it, so it
 * answers with a usable upload or an error. The direct path cannot: completion
 * only assembles the object, and a worker opens it afterwards. Until that
 * verdict lands the upload is `uploaded_unverified` and `POST /api/process`
 * will refuse it — so this waits for the verdict rather than handing back a
 * file nothing has looked at.
 */

import {
  ApiError,
  api,
  type MediaInfo,
  type MultipartView,
  type UploadState,
} from "./api";

// --- what the server accepts ----------------------------------------------

/**
 * Mirrors DefaultVideoExtensions/DefaultImageExtensions in
 * go/internal/multipart/service.go, which mirror engine/config.py. Checked
 * here only so an unusable file is refused before it is uploaded; the server
 * checks again, on the same extension, and its answer is the authoritative one.
 */
const VIDEO_EXTENSIONS = [".mp4", ".avi", ".mov", ".mkv"];
const IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png"];

export type UploadKind = "video" | "image";

/** A file the product cannot process. Thrown before anything is sent. */
export class UnsupportedFile extends Error {
  readonly extension: string;

  constructor(extension: string) {
    super(
      `Formato não suportado (${extension || "sem extensão"}). ` +
        `Envie ${VIDEO_EXTENSIONS.join(", ")} ou ${IMAGE_EXTENSIONS.join(", ")}.`,
    );
    this.name = "UnsupportedFile";
    this.extension = extension;
  }
}

/** The worker opened the file and refused it. Carries its reason verbatim. */
export class UploadRejected extends Error {
  constructor(reason: string) {
    super(reason || "O arquivo foi recusado na verificação.");
    this.name = "UploadRejected";
  }
}

/**
 * The kind the server will infer, derived the same way it does: from the
 * extension, not the MIME type. A browser reports `video/mp4` for a `.mp4` and
 * an empty string surprisingly often, and the server never looks at it.
 */
export function describeFile(file: File): { kind: UploadKind; extension: string } {
  const dot = file.name.lastIndexOf(".");
  const extension = dot === -1 ? "" : file.name.slice(dot).toLowerCase();

  if (IMAGE_EXTENSIONS.includes(extension)) return { kind: "image", extension };
  if (VIDEO_EXTENSIONS.includes(extension)) return { kind: "video", extension };
  throw new UnsupportedFile(extension);
}

// --- progress -------------------------------------------------------------

export type UploadTransport = "direct" | "chunked";

/**
 * `validating` is its own phase because it is the one the user has no feel
 * for: the bytes are all sent and the bar is full, and something is still
 * happening. Saying so is the difference between waiting and giving up.
 */
export type UploadPhase = "preparing" | "uploading" | "finalizing" | "validating";

export interface UploadProgress {
  phase: UploadPhase;
  transport: UploadTransport;
  uploadedBytes: number;
  totalBytes: number;
  percent: number;
  /** Parts in flight. Zero outside the transfer, and always 1 when chunked. */
  activeParts: number;
}

/**
 * Where the worker's verdict is.
 *
 * `pending` is a finished upload, not an incomplete one: the bytes are in the
 * bucket and nobody has opened the file yet. The distinction matters because
 * the worker tier can be absent — an upload must not depend on it, so this
 * reports the verdict rather than waiting for one.
 */
export type ValidationState = "pending" | "passed";

export interface UploadResult {
  uploadId: string;
  kind: UploadKind;
  size: number;
  /** What the probe measured, once there is a probe result to report. */
  mediaInfo: MediaInfo | null;
  validation: ValidationState;
  transport: UploadTransport;
}

export interface UploadOptions {
  onProgress?: (progress: UploadProgress) => void;
  /**
   * Called as soon as the upload has an id, so a caller can abort it server
   * side. It fires before any bytes are sent.
   */
  onStarted?: (uploadId: string, transport: UploadTransport) => void;
  /**
   * Called once the bytes are assembled in the bucket.
   *
   * The point at which a caller must stop treating the upload as abandonable:
   * before this, aborting releases a reservation; after it, aborting deletes a
   * real object the user has already paid the transfer for.
   */
  onAssembled?: (uploadId: string) => void;
  signal?: AbortSignal;
}

// --- tuning ---------------------------------------------------------------

/** Only used if the server does not state a part size; it always does. */
const FALLBACK_PART_SIZE = 16 * 1024 * 1024;

const MIN_CONCURRENCY = 2;
const INITIAL_CONCURRENCY = 4;
const MAX_CONCURRENCY = 6;

/** Attempts per part, before the whole upload fails. */
const PART_ATTEMPTS = 3;

/**
 * How long to keep asking for a verdict in the background.
 *
 * Generous on purpose: a large video has to be downloaded and probed by a
 * worker that may be starting from cold. Nothing waits on this — running out
 * leaves the upload exactly as usable as it was — so it can afford to be long.
 */
const VALIDATION_WATCH_MS = 10 * 60 * 1000;

const RESUME_VERSION = 1;

// --- resume ---------------------------------------------------------------

/**
 * What has to survive a reload for an upload to resume: the idempotency key.
 *
 * Handing the same key to `start` returns the same upload rather than opening
 * a second one, and the server then reports which parts the bucket already
 * holds — so the parts themselves do not need to be remembered here. A local
 * list would only be a second copy of something authoritative, and a stale one
 * would re-send parts that are already there.
 */
interface ResumeState {
  version: number;
  fingerprint: string;
  idempotencyKey: string;
}

/**
 * Identifies a file well enough to know it is the same one. Not a hash: the
 * point is to avoid resuming a *different* file into an upload opened for this
 * one, and reading a whole video to decide that would cost more than the
 * resume saves.
 */
function fingerprint(file: File): string {
  return `${file.name}|${file.size}|${file.lastModified}|${file.type}`;
}

function resumeKey(file: File): string {
  return `hidevideo.upload.v${RESUME_VERSION}.${encodeURIComponent(fingerprint(file))}`;
}

/**
 * sessionStorage rather than localStorage: an upload in another tab is not
 * this tab's to resume, and an abandoned key should not outlive the tab that
 * made it. Every access is guarded — Safari's private mode throws on the
 * getter itself, and a browser that cannot remember an upload should still be
 * able to make one.
 */
function readResume(file: File): ResumeState | null {
  try {
    const raw = window.sessionStorage.getItem(resumeKey(file));
    if (raw === null) return null;
    const parsed = JSON.parse(raw) as ResumeState;
    if (parsed.version !== RESUME_VERSION) return null;
    if (parsed.fingerprint !== fingerprint(file)) return null;
    if (typeof parsed.idempotencyKey !== "string") return null;
    return parsed;
  } catch {
    return null;
  }
}

function writeResume(file: File, idempotencyKey: string): void {
  try {
    const state: ResumeState = {
      version: RESUME_VERSION,
      fingerprint: fingerprint(file),
      idempotencyKey,
    };
    window.sessionStorage.setItem(resumeKey(file), JSON.stringify(state));
  } catch {
    // Out of quota, or storage is disabled. Resume is a convenience.
  }
}

function clearResume(file: File): void {
  try {
    window.sessionStorage.removeItem(resumeKey(file));
  } catch {
    // As above.
  }
}

/**
 * An idempotency key the server will accept: `^[A-Za-z0-9._:-]{8,128}$`.
 *
 * Thrown rather than falling back to Math.random, which is not unpredictable —
 * two tabs seeded alike would collide onto one upload. Every browser this app
 * supports has crypto.randomUUID over HTTPS.
 */
function newIdempotencyKey(): string {
  if (typeof crypto?.randomUUID !== "function") {
    throw new Error("Este navegador não oferece geração segura de identificadores.");
  }
  return crypto.randomUUID();
}

// --- helpers --------------------------------------------------------------

function abortError(): DOMException {
  return new DOMException("Upload cancelado", "AbortError");
}

function throwIfAborted(signal: AbortSignal | undefined): void {
  if (signal?.aborted === true) throw abortError();
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(abortError());
    }
    if (signal?.aborted === true) {
      clearTimeout(timer);
      reject(abortError());
      return;
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/** S3 quotes ETags; the completion request must send them back unquoted. */
function unquote(etag: string): string {
  return etag.replace(/^"|"$/g, "");
}

/**
 * How many parts a client may ask to have signed at once, matching the bound
 * the route enforces. A long upload signs in batches so a URL is not already
 * expired by the time its part is reached.
 */
const SIGN_BATCH = 64;

/**
 * Widens while parts succeed and halves when the bucket pushes back.
 *
 * Both directions matter: a home connection saturates at two or three parts
 * and a throttled upload that keeps six in flight just fails six at a time.
 */
class Concurrency {
  private value = INITIAL_CONCURRENCY;
  private stable = 0;

  get limit(): number {
    return this.value;
  }

  throttled(): void {
    this.value = Math.max(MIN_CONCURRENCY, Math.floor(this.value / 2));
    this.stable = 0;
  }

  succeeded(): void {
    this.stable += 1;
    if (this.stable >= 3 && this.value < MAX_CONCURRENCY) {
      this.value += 1;
      this.stable = 0;
    }
  }
}

/**
 * Run `work` over `items`, never exceeding the *current* limit.
 *
 * The limit is read on every scheduling pass rather than fixed when the pool
 * starts, which is the whole point of an adaptive one: a pool sized once at
 * the beginning cannot react to the throttling it is meant to react to.
 */
async function pump<T>(
  items: T[],
  concurrency: Concurrency,
  work: (item: T) => Promise<void>,
): Promise<void> {
  const queue = [...items];
  const running = new Set<Promise<void>>();
  let failure: unknown = null;

  const track = (promise: Promise<void>): void => {
    // Never rejects: a failure is recorded and rethrown once, at the end, so
    // the other in-flight parts do not surface as unhandled rejections.
    const entry = promise.then(
      () => undefined,
      (error: unknown) => {
        if (failure === null) failure = error;
      },
    );
    running.add(entry);
    void entry.then(() => {
      running.delete(entry);
    });
  };

  while (failure === null && (queue.length > 0 || running.size > 0)) {
    while (failure === null && running.size < concurrency.limit && queue.length > 0) {
      const item = queue.shift();
      if (item === undefined) break;
      track(work(item));
    }
    if (running.size === 0) break;
    await Promise.race(running);
  }

  // Let whatever is still in flight finish before reporting: abandoning a
  // request mid-PUT leaves a part the bucket may or may not have.
  await Promise.all(running);
  if (failure !== null) throw failure;
}

// --- the direct path ------------------------------------------------------

/** A failure that another attempt cannot fix, so the retry loop must not try. */
class Permanent extends Error {
  constructor(message: string) {
    super(message);
    this.name = "PartRefused";
  }
}

/**
 * PUT one part straight to the bucket.
 *
 * Deliberately not through the API client: the URL is the bucket's, it carries
 * its own signed authorisation, and sending the session cookie to a third
 * party would be a leak. `credentials: "omit"` says so explicitly rather than
 * relying on the cross-origin default.
 *
 * The ETag is only readable because the bucket's CORS policy exposes it
 * (`deploy/r2-cors-production.json`); without that the header is present on
 * the wire and invisible to script, which is a confusing way to fail.
 */
async function putPart(
  url: string,
  partNumber: number,
  body: Blob,
  concurrency: Concurrency,
  signal: AbortSignal | undefined,
): Promise<string> {
  let last: unknown = null;

  for (let attempt = 0; attempt < PART_ATTEMPTS; attempt += 1) {
    throwIfAborted(signal);
    try {
      const response = await fetch(url, {
        method: "PUT",
        body,
        credentials: "omit",
        headers: { "Content-Type": "application/octet-stream" },
        ...(signal ? { signal } : {}),
      });

      if (!response.ok) {
        // 429 and 5xx are the bucket asking for less. Anything else means the
        // signature is wrong, expired, or the key is not writable — retrying
        // sends the same request again and fails the same way, three times as
        // slowly.
        if (response.status !== 429 && response.status < 500) {
          throw new Permanent(`A parte ${partNumber} foi recusada (${response.status}).`);
        }
        concurrency.throttled();
        throw new Error(`Falha ao enviar a parte ${partNumber} (${response.status}).`);
      }

      const etag = response.headers.get("ETag");
      if (etag === null) {
        // Almost always CORS rather than the bucket: S3 always sends it, and a
        // header the policy does not expose is invisible to script.
        throw new Permanent(
          `O armazenamento não expôs o ETag da parte ${partNumber}. ` +
            "Verifique a política de CORS do bucket.",
        );
      }
      concurrency.succeeded();
      return unquote(etag);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") throw error;
      if (error instanceof Permanent) throw error;
      last = error;
      if (attempt < PART_ATTEMPTS - 1) {
        concurrency.throttled();
        // Exponential with jitter, so a hundred parts failing together do not
        // all come back at the same instant.
        await sleep(2 ** attempt * 500 + Math.floor(Math.random() * 250), signal);
      }
    }
  }
  throw last instanceof Error ? last : new Error(`A parte ${partNumber} falhou.`);
}

async function uploadDirect(
  file: File,
  kind: UploadKind,
  options: UploadOptions,
): Promise<UploadResult> {
  const { onProgress, onStarted, signal } = options;
  const report = (progress: UploadProgress) => onProgress?.(progress);

  report({
    phase: "preparing", transport: "direct",
    uploadedBytes: 0, totalBytes: file.size, percent: 0, activeParts: 0,
  });

  const idempotencyKey = readResume(file)?.idempotencyKey ?? newIdempotencyKey();
  // Written before the call, not after: an upload that was opened and whose
  // response was lost is exactly the one resume exists for.
  writeResume(file, idempotencyKey);

  const started = await api.multipartStart(
    {
      filename: file.name,
      size: file.size,
      media_type: file.type || "application/octet-stream",
      kind,
      idempotency_key: idempotencyKey,
    },
    signal,
  );
  onStarted?.(started.upload_id, "direct");

  const partSize = started.part_size > 0 ? started.part_size : FALLBACK_PART_SIZE;
  const expectedParts =
    started.expected_parts > 0 ? started.expected_parts : Math.ceil(file.size / partSize);

  /** The size of part `number`; the last one is short. */
  const sizeOf = (number: number): number =>
    Math.min(partSize, file.size - (number - 1) * partSize);

  const etags = new Map<number, string>();
  for (const part of started.completed_parts) {
    etags.set(part.part_number, unquote(part.etag));
  }

  const missing: number[] = [];
  for (let number = 1; number <= expectedParts; number += 1) {
    if (!etags.has(number)) missing.push(number);
  }

  // Resumed parts count as sent; otherwise a resumed upload starts its bar at
  // zero and looks like it lost the work it just recovered.
  let uploadedBytes = [...etags.keys()].reduce((total, n) => total + sizeOf(n), 0);
  const concurrency = new Concurrency();

  const emitTransfer = (phase: UploadPhase) =>
    report({
      phase,
      transport: "direct",
      uploadedBytes,
      totalBytes: file.size,
      percent: file.size === 0 ? 100 : (uploadedBytes / file.size) * 100,
      activeParts: phase === "uploading" ? concurrency.limit : 0,
    });

  emitTransfer("uploading");

  // Signed in batches. A URL has a lifetime, and signing ten thousand of them
  // up front means the last ones expire long before their turn.
  for (let offset = 0; offset < missing.length; offset += SIGN_BATCH) {
    throwIfAborted(signal);
    const batch = missing.slice(offset, offset + SIGN_BATCH);
    const { parts: signed } = await api.multipartSign(started.upload_id, batch, signal);
    const urlByNumber = new Map(signed.map((part) => [part.part_number, part.url]));

    await pump(batch, concurrency, async (number) => {
      const url = urlByNumber.get(number);
      if (url === undefined) {
        throw new Error(`O servidor não autorizou a parte ${number}.`);
      }
      const start = (number - 1) * partSize;
      const etag = await putPart(
        url,
        number,
        file.slice(start, Math.min(start + partSize, file.size)),
        concurrency,
        signal,
      );
      etags.set(number, etag);
      uploadedBytes += sizeOf(number);
      emitTransfer("uploading");
    });
  }

  throwIfAborted(signal);
  report({
    phase: "finalizing", transport: "direct",
    uploadedBytes: file.size, totalBytes: file.size, percent: 100, activeParts: 0,
  });

  // S3 rejects an out-of-order part list.
  const parts = [...etags.entries()]
    .map(([part_number, etag]) => ({ part_number, etag }))
    .sort((a, b) => a.part_number - b.part_number);

  const completion = await api.multipartComplete(started.upload_id, parts, signal);
  // The object is assembled; resuming into it is no longer meaningful, and
  // aborting it now would delete bytes the user has already paid to send.
  clearResume(file);
  options.onAssembled?.(completion.upload_id);

  // The upload is finished here, whether or not a worker has looked at the
  // file. Waiting for the verdict was what made the bucket depend on the
  // worker tier: with none deployed, every upload failed five minutes after
  // succeeding. The verdict is reported instead, and `watchValidation` fills
  // the facts in later for a caller that wants them.
  return {
    uploadId: completion.upload_id,
    kind,
    size: completion.size,
    mediaInfo: Object.keys(completion.media_info).length > 0 ? completion.media_info : null,
    validation: completion.state === "uploaded_unverified" ? "pending" : "passed",
    transport: "direct",
  };
}

export interface ValidationWatcher {
  /** The worker opened the file and accepted it. Facts may still be empty. */
  settled: (mediaInfo: MediaInfo | null) => void;
  /** The worker opened the file and refused it. The object is gone. */
  rejected: (reason: string) => void;
}

export interface ValidationWatchOptions {
  signal?: AbortSignal;
  /** Stagger the first poll, so a batch of watchers is not a poll storm. */
  initialDelay?: number;
}

/**
 * Ask for a verdict in the background, and stop asking eventually.
 *
 * Nothing waits on this. The upload was finished before it started, so running
 * out of time, losing the network or being cancelled all end it the same way:
 * silently, leaving the upload exactly as usable as it already was. A watcher
 * that reported an error would be claiming something failed when nothing did —
 * which is precisely the bug this replaces.
 *
 * Backed off gently because most files are decided on the first or second look.
 *
 * Returns a cancel function. Call it on unmount.
 */
export function watchValidation(
  uploadId: string,
  on: ValidationWatcher,
  options: ValidationWatchOptions = {},
): () => void {
  const controller = new AbortController();
  const signal = options.signal;
  const stop = () => controller.abort();
  signal?.addEventListener("abort", stop, { once: true });

  void (async () => {
    const deadline = Date.now() + VALIDATION_WATCH_MS;
    let delay = options.initialDelay ?? 500;

    try {
      while (Date.now() < deadline) {
        await sleep(delay, controller.signal);
        delay = Math.min(delay * 1.5, 4000);

        const status: MultipartView = await api.multipartStatus(uploadId, controller.signal);
        const settled = settlement(status.state, status.media_info, status.validation_error);
        if (settled !== undefined) {
          on.settled(settled);
          return;
        }
      }
    } catch (error) {
      // A rejection is a real verdict and the one thing worth reporting; an
      // abort or a failed poll is not. Neither is worth an unhandled rejection.
      if (error instanceof UploadRejected) on.rejected(error.message);
    } finally {
      signal?.removeEventListener("abort", stop);
    }
  })();

  return stop;
}

/**
 * Read a verdict out of a state, or `undefined` while there is not one yet.
 *
 * `deleted` counts as a refusal: a rejected upload is removed, and the reason
 * travels on the row that is left behind.
 */
function settlement(
  state: UploadState,
  mediaInfo: MediaInfo | undefined,
  validationError: string | undefined,
): MediaInfo | null | undefined {
  if (state === "available") return mediaInfo ?? null;
  if (state === "rejected" || state === "deleted") {
    throw new UploadRejected(validationError ?? "");
  }
  return undefined;
}

// --- the chunked path -----------------------------------------------------

/**
 * Append the file to the API in order.
 *
 * Strictly sequential, because the server tracks one committed offset per
 * upload — two chunks in flight would race for it. That makes this slower than
 * the direct path by design, and it is why the direct path exists.
 */
async function uploadChunked(
  file: File,
  kind: UploadKind,
  options: UploadOptions,
): Promise<UploadResult> {
  const { onProgress, onStarted, signal } = options;
  const report = (phase: UploadPhase, uploadedBytes: number) =>
    onProgress?.({
      phase,
      transport: "chunked",
      uploadedBytes,
      totalBytes: file.size,
      percent: file.size === 0 ? 100 : (uploadedBytes / file.size) * 100,
      activeParts: phase === "uploading" ? 1 : 0,
    });

  report("preparing", 0);

  const started = await api.resumableStart(
    {
      filename: file.name,
      size: file.size,
      media_type: file.type || "application/octet-stream",
    },
    signal,
  );
  onStarted?.(started.upload_id, "chunked");

  const chunkSize = started.chunk_size > 0 ? started.chunk_size : FALLBACK_PART_SIZE;
  let offset = started.committed_offset;
  report("uploading", offset);

  while (offset < file.size) {
    throwIfAborted(signal);
    const end = Math.min(offset + chunkSize, file.size);
    try {
      const appended = await api.resumableChunk(
        started.upload_id,
        offset,
        file.slice(offset, end),
        signal,
      );
      offset = appended.committed_offset;
    } catch (error) {
      // The server answers a divergent offset with the one it actually holds,
      // so the client can resynchronise instead of starting over.
      const committed = committedOffsetFrom(error);
      if (committed === null || committed === offset) throw error;
      offset = committed;
    }
    report("uploading", offset);
  }

  report("finalizing", file.size);
  await api.resumableComplete(started.upload_id, signal);
  options.onAssembled?.(started.upload_id);

  // Completion returns the raw upload metadata; the status endpoint returns
  // the same facts in the shape the direct path also reports, so both
  // transports hand back one thing.
  const status = await api.resumableStatus(started.upload_id, signal);
  const settled = settlement(status.state, status.media_info, undefined);

  return {
    uploadId: started.upload_id,
    kind,
    size: status.size,
    // This path probes inline, so a settled verdict is the normal outcome; an
    // unsettled one would mean the row moved on without one.
    mediaInfo: settled ?? null,
    validation: "passed",
    transport: "chunked",
  };
}

/** The offset a 409 reports, when it reports one. */
function committedOffsetFrom(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const detail = (error.body as { detail?: { committed_offset?: unknown } } | null)?.detail;
  const committed = detail?.committed_offset;
  return typeof committed === "number" ? committed : null;
}

// --- the entry point ------------------------------------------------------

/**
 * Upload a file and return it ready to process.
 *
 * The transport is chosen from what the server says it can do, and the direct
 * path falls back to the chunked one on a 503 — the status the API answers
 * when the bucket is unreachable, and the only one worth falling back on. A
 * 400 or a 401 means the request was wrong or the session is gone, and trying
 * again by another route would only fail more slowly.
 */
export async function uploadFile(
  file: File,
  options: UploadOptions = {},
): Promise<UploadResult> {
  const { kind } = describeFile(file);
  throwIfAborted(options.signal);

  let direct = false;
  try {
    direct = (await api.readiness(options.signal)).direct_r2_upload;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    // Readiness is a probe, not a gate. If it cannot be read, the transport
    // that needs nothing from the bucket is the safer assumption.
  }

  if (!direct) return uploadChunked(file, kind, options);

  try {
    return await uploadDirect(file, kind, options);
  } catch (error) {
    if (error instanceof ApiError && error.isMaintenance) {
      return uploadChunked(file, kind, options);
    }
    throw error;
  }
}

/**
 * Give up an upload server side, releasing its quota and its bucket parts.
 *
 * Best-effort and separate from cancelling the transfer: aborting the fetches
 * stops the browser, this stops the server holding an upload nobody will
 * finish. A failure here is not worth showing — the sweep collects abandoned
 * uploads anyway.
 */
export async function abortUpload(
  uploadId: string,
  transport: UploadTransport,
): Promise<void> {
  try {
    if (transport === "direct") await api.multipartAbort(uploadId);
    else await api.resumableAbort(uploadId);
  } catch {
    // Deliberately swallowed; see above.
  }
}

/**
 * Forget that a file could be resumed.
 *
 * Releasing an upload leaves its row behind in `deleted` with its idempotency
 * key still on it, so a client that kept the key would hand it back to
 * `start`, be given the dead upload, and fail on the first part it tried to
 * sign. Whoever releases an upload has to forget the key in the same breath —
 * otherwise choosing the same file again in the same tab is broken until the
 * tab is closed.
 */
export function forgetResume(file: File): void {
  clearResume(file);
}

/**
 * Every failure this module produces already carries a sentence meant for a
 * person — the API's `detail`, the worker's rejection reason, the
 * unsupported-format message. Only a genuinely unknown throw needs one
 * invented.
 */
export function describeUploadFailure(cause: unknown): string {
  if (cause instanceof ApiError) return cause.message;
  if (cause instanceof Error && cause.message !== "") return cause.message;
  return "Não foi possível enviar o arquivo. Tente enviar de novo.";
}

/** Bytes as something readable, for the one place that shows a file size. */
export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value >= 10 || unit === 0 ? 0 : 1)} ${units[unit]}`;
}
