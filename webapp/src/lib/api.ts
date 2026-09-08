/**
 * The one place this app talks to the control plane.
 *
 * Same origin in production: Cloudflare routes `/` to Pages and `/api` to the
 * Go app on Fly, so the session cookie the API sets is sent automatically and
 * there is no token for this code to hold, store or leak. During local
 * development the two are also behind one proxy, for the same reason —
 * anything else would need CORS and a cookie that is no longer SameSite=Strict.
 */

/** How the API reports a failure: FastAPI's envelope, which Go reproduces. */
interface ErrorEnvelope {
  detail?: string | { message?: string };
}

/**
 * A failed request. Carries the status so callers can act on the ones that
 * mean something specific — 401 (log in again), 409 (a decision the user has
 * to make), 429 (a quota) — without parsing strings.
 */
export class ApiError extends Error {
  readonly status: number;
  /** The decoded body, for the few endpoints that answer with a structure. */
  readonly body: unknown;

  constructor(status: number, message: string, body: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }

  /** The session is gone or was never there. */
  get isUnauthenticated(): boolean {
    return this.status === 401;
  }

  /** The database is unreachable or on the wrong schema; it will come back. */
  get isMaintenance(): boolean {
    return this.status === 503;
  }
}

/**
 * Where the API lives. Empty means "same origin", which is the deployed shape;
 * NEXT_PUBLIC_API_ORIGIN exists so a developer can point a local build at a
 * control plane running somewhere else.
 */
const apiOrigin = process.env.NEXT_PUBLIC_API_ORIGIN ?? "";

function url(path: string): string {
  return `${apiOrigin}${path}`;
}

/** Read a user-facing message out of whatever the API returned. */
function messageFrom(body: unknown, status: number): string {
  const envelope = body as ErrorEnvelope | null;
  const detail = envelope?.detail;

  if (typeof detail === "string" && detail.length > 0) return detail;
  if (detail && typeof detail === "object" && typeof detail.message === "string") {
    return detail.message;
  }
  // Nothing usable in the body — say something true rather than inventing a
  // reason the server did not give.
  return `A requisição falhou (${status}).`;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Sent as JSON. Omit for a request with no body. */
  body?: unknown;
  /**
   * Sent as-is, for the one endpoint that takes bytes rather than JSON: the
   * legacy chunk append. Mutually exclusive with `body`.
   */
  bytes?: BodyInit;
  signal?: AbortSignal;
}

/**
 * Perform a request and decode it.
 *
 * Every call goes through here so that the cookie policy, the error shape and
 * the JSON handling are decided once. A non-2xx response throws an ApiError
 * rather than returning a result the caller has to remember to check.
 */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, bytes, signal } = options;

  const payload: Pick<RequestInit, "headers" | "body"> =
    bytes !== undefined
      ? { headers: { "Content-Type": "application/octet-stream" }, body: bytes }
      : body === undefined
        ? {}
        : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };

  const init: RequestInit = {
    method,
    // The session is an httpOnly cookie; without this it is simply not sent.
    credentials: "same-origin",
    // Spread rather than assigned undefined: exactOptionalPropertyTypes draws
    // a distinction between "absent" and "present but undefined", and a
    // Content-Type on a bodyless request is not the same as no header.
    ...payload,
    ...(signal ? { signal } : {}),
  };

  let response: Response;
  try {
    response = await fetch(url(path), init);
  } catch (cause) {
    // fetch only rejects for network-level failures, which are worth
    // distinguishing from anything the server said.
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(
      0,
      "Sem resposta do servidor. Verifique sua conexão e tente de novo.",
      null,
    );
  }

  // 204 and friends carry nothing to decode.
  const raw = await response.text();
  let decoded: unknown = null;
  if (raw.length > 0) {
    try {
      decoded = JSON.parse(raw);
    } catch {
      // A body that is not JSON is only meaningful on an error path, where the
      // status is what matters.
      decoded = null;
    }
  }

  if (!response.ok) {
    throw new ApiError(response.status, messageFrom(decoded, response.status), decoded);
  }
  return decoded as T;
}

// --- the shapes the API actually returns ---------------------------------

/** A module the product offers. The ids are the contract with the engine. */
export type ModuleId =
  | "hide_video_1"
  | "hide_video_2"
  | "hide_video_3"
  | "hide_video_4"
  | "hide_video_5"
  | "hide_image_1"
  | "hide_image_2";

/**
 * The client-facing projection of an account.
 *
 * `allowed_modules` is the *effective* set — an admin's is always complete,
 * whatever is stored for them — so this can be rendered directly.
 */
export interface User {
  id: string;
  username: string;
  role: "admin" | "user";
  created_at: string;
  active: boolean;
  totp_enabled: boolean;
  allowed_modules: ModuleId[];
}

/**
 * A login either succeeds or asks for the second factor. The API answers 200
 * both ways, so the two are distinguished by shape rather than status.
 */
export type LoginResult = { user: User } | { twofa_required: true };

export function needsSecondFactor(result: LoginResult): result is { twofa_required: true } {
  return "twofa_required" in result;
}

// --- uploads ---------------------------------------------------------------

/**
 * Where an upload is. Both transports report the same names, because both
 * write the same `uploads` row.
 *
 * `uploaded_unverified` is the state that shapes the client: completing an
 * upload assembles the object but does not inspect it. A worker does that, out
 * of band, and until its verdict lands the file cannot be processed.
 */
export type UploadState =
  | "multipart_uploading"
  | "multipart_completing"
  | "uploaded_unverified"
  | "available"
  | "rejected"
  | "deleted";

/**
 * What a worker measured about the media once it had opened it: dimensions,
 * duration, frame rate. Left loosely typed because the probe owns the shape
 * and the screens that show it read named fields defensively.
 */
export type MediaInfo = Record<string, unknown>;

/** A part the bucket has already accepted. */
export interface UploadedPart {
  part_number: number;
  etag: string;
  size?: number;
}

/** What `start` and the status poll both return. */
export interface MultipartView {
  upload_id: string;
  part_size: number;
  expected_parts: number;
  completed_parts: UploadedPart[];
  state: UploadState;
  /** Present once the verdict is in and the file was accepted. */
  media_info?: MediaInfo;
  /** Present once the verdict is in and the file was refused. */
  validation_error?: string;
}

/** One part the browser may PUT straight to the bucket. */
export interface SignedPart {
  part_number: number;
  url: string;
  expires_in: number;
}

/**
 * The answer to completing a multipart upload. `media_info` is deliberately
 * empty here — the probe has not run yet — so the client polls the status
 * endpoint until the state settles.
 */
export interface MultipartCompletion {
  upload_id: string;
  state: UploadState;
  size: number;
  media_info: MediaInfo;
}

/** The legacy chunked upload, which is still what a local stack uses. */
export interface ResumableStart {
  upload_id: string;
  chunk_size: number;
  committed_offset: number;
}

export interface ResumableStatus {
  upload_id: string;
  filename: string;
  kind: "video" | "image";
  size: number;
  committed_offset: number;
  expected_size: number;
  state: UploadState;
  media_info: MediaInfo;
}

/**
 * What the server can do, asked rather than assumed.
 *
 * `direct_r2_upload` decides which upload transport this client uses, and it
 * is genuinely not knowable from here: the flag is off in a local environment
 * by policy — `engine/environment_policy.py` refuses to start otherwise — and
 * on in production. Guessing from a status code would mean discovering it by
 * failing a request first.
 */
export interface Readiness {
  ready: boolean;
  reason: string;
  revision: string | null;
  direct_r2_upload: boolean;
  desktop_pairing: boolean;
}

/**
 * A queued job. `status` is the state the row is really in: `queued` once the
 * worker platform has it, `pending` when dispatch did not go through and the
 * reconciler will pick it up — not an error, and worth not reporting as one.
 */
export interface ProcessResult {
  job_id: string;
  status: "queued" | "pending";
  message: string;
  execution_route: string;
  execution_reasons: string[];
}

// --- where a job runs -----------------------------------------------------

/**
 * The route a person asked for. `auto` is what the API applies to an omitted
 * key, and what this client sends unless someone chose otherwise.
 */
export type RequestedRoute = "auto" | "local" | "cloud";

/**
 * The route the policy chose. `unavailable` is not a place: it is the refusal
 * that comes back when local execution was insisted on by a client that cannot
 * do it, and it arrives with 409 rather than 200.
 */
export type SelectedRoute = "local" | "cloud" | "unavailable";

/**
 * A routing decision, and the policy explaining itself.
 *
 * `reasons` is the part worth rendering. Each sentence is one requirement the
 * local profile failed, written server side in Portuguese, and it names
 * thresholds this client has no way to know — a browser cannot see how much
 * VRAM the machine has, which is exactly why the policy is asked instead of
 * guessed at. They are shown as handed over and never paraphrased here.
 *
 * `policy_version` is copied onto the job's config, so a decision can still be
 * explained after the policy has moved on.
 */
export interface RouteDecision {
  policy_version: number;
  requested_route: RequestedRoute;
  selected_route: SelectedRoute;
  local_supported: boolean;
  reasons: string[];
}

/**
 * A refusal with its reasoning attached: the 409 body that both
 * `/api/runtime/recommend` and `/api/process` answer with when a module cannot
 * run where it was asked to.
 *
 * It rides inside FastAPI's `detail`, which Go reproduces, so `ApiError`
 * already carries `message`. This type exists for the half a message cannot
 * carry — the decision, and with it the reasons that make the refusal
 * actionable rather than mysterious.
 */
export interface RouteConflict {
  message: string;
  decision: RouteDecision;
}

/**
 * Read a route refusal out of a failed request, or null when that is not what
 * went wrong.
 *
 * Shape-checked rather than trusted on the status alone: 409 is also how a
 * full queue, an unverified upload and a reference face that has not been
 * embedded yet answer, and rendering one of those as a routing decision would
 * put an empty reasons list where an actionable sentence belongs.
 */
export function asRouteConflict(cause: unknown): RouteConflict | null {
  if (!(cause instanceof ApiError) || cause.status !== 409) return null;

  const detail = (cause.body as { detail?: unknown } | null)?.detail;
  if (typeof detail !== "object" || detail === null) return null;

  const { message, decision } = detail as { message?: unknown; decision?: unknown };
  if (typeof message !== "string" || message === "") return null;
  if (typeof decision !== "object" || decision === null) return null;
  if (!Array.isArray((decision as { reasons?: unknown }).reasons)) return null;

  return { message, decision: decision as RouteDecision };
}

/**
 * What a client declares about itself, in the classes the policy compares
 * against.
 *
 * From a browser every number is zero and every list empty. That is the honest
 * report rather than a gap in the probe: a page cannot measure the machine it
 * runs on, and the server refuses to describe its own hardware as if it were
 * the client's. A desktop build measures its own and sends that instead, which
 * is why this is asked for rather than assumed.
 */
export interface CapabilityReport {
  schema_version: number;
  /** `web` here; a desktop client reports itself differently. */
  client_type: string;
  cpu_class: number;
  memory_class_gib: number;
  disk_class_gib: number;
  /** `unknown` when nothing was detected, which is the web report's only value. */
  accelerator: string;
  vram_class_gib: number;
  ffmpeg: boolean;
  encoders: string[];
  /** Which model artifacts are present locally. These are names, so nothing
   * renders them. */
  models: string[];
}


// --- job history -----------------------------------------------------------

/**
 * One row of a person's own processing history.
 *
 * `module_id` says which module ran; what it is *called* is role-dependent and
 * comes from /api/config-schema, so nothing here needs a name table.
 *
 * `expired` is derived by the API rather than by each screen comparing
 * artifact states it would have to know about: it means the media is gone
 * while the record — and so the configuration — remains.
 */
export interface JobSummary {
  job_id: string;
  module_id: ModuleId;
  status: string;
  percent: number;
  filename: string;
  kind: "video" | "image" | "";
  queued_at: string;
  started_at: string | null;
  completed_at: string | null;
  artifact_state: "available" | "expired" | "deleted" | "missing" | "";
  expires_at: string | null;
  expired: boolean;
  error: string | null;
}

/** The totals behind the history screen's stat row, counted in the database. */
export interface JobCounts {
  total: number;
  active: number;
  this_month: number;
}

export interface JobList {
  jobs: JobSummary[];
  counts: JobCounts;
}

/** A summary plus the configuration the job ran with, so it can be repeated. */
export interface JobDetail extends JobSummary {
  config: Record<string, unknown> | null;
}

// --- the operator surface -------------------------------------------------

/**
 * Everything below is admin-only, and the API enforces that on every route.
 * The client hides it too, which is a courtesy rather than a control: a
 * regular user who calls these directly is refused with 403 regardless of what
 * this app chooses to render.
 */

export interface PoolDepth {
  pool: string;
  pending: number;
  queued: number;
  processing: number;
}

export interface ActiveJob {
  job_id: string;
  module_id: string;
  pool: string;
  worker_id: string;
  percent: number;
  attempt: number;
  started_at: string | null;
}

export interface QueueStatus {
  pending_jobs: number;
  queued_jobs: number;
  processing_jobs: number;
  /** Admitted but never handed to a platform — what the reconciler sweeps. */
  undispatched_jobs: number;
  pools: PoolDepth[];
  active: ActiveJob[];
  oldest_pending_at: string | null;
  workers: { worker_id: string; active_jobs: number; lease_expires_at: string | null }[];
}

export interface ModelRelease {
  id: string;
  release: string;
  status: string;
  active: boolean;
  artifact_count: number;
  total_size_bytes: number;
  created_at: string | null;
  promoted_at: string | null;
}

export interface WorkerModel {
  worker_id: string;
  model_key: string;
  version: string;
  state: string;
  message: string;
  verified_at: string | null;
  last_heartbeat: string | null;
}

export interface ReleaseEvent {
  id: number;
  release_id: string | null;
  event_type: string;
  worker_id: string | null;
  created_at: string | null;
}

export interface ModelStatus {
  releases: ModelRelease[];
  workers: WorkerModel[];
  events: ReleaseEvent[];
}

/** The words the API requires, per action. Not a yes/no dialog on purpose. */
export const RELEASE_CONFIRMATION = {
  promote: "PROMOVER",
  rollback: "REVERTER",
} as const;

/** What the API returns once a person has confirmed a desktop client. */
/**
 * Short compute that is not a pipeline run: a re-encode, an export rescale, a
 * reference-face embedding.
 *
 * The control plane dispatches rather than processes, so none of these can be
 * answered inside the request that asks for one. What comes back is a task,
 * and the client waits for it.
 */
export interface MediaTask {
  task_id: string;
  kind: "compress" | "rescale" | "reference_face";
  state: "pending" | "queued" | "completed" | "failed";
  /** Present once the task has completed; its shape depends on the kind. */
  result?: Record<string, unknown>;
  error?: string;
  /** How long the server suggests waiting before asking again. */
  poll_after_ms?: number;
}

/** What a finished compression reports. */
export interface CompressResult {
  compressed: boolean;
  original_size_mb: number;
  new_size_mb: number;
  saved_mb: number;
  saved_percent: number;
  message: string;
}

/** A media task that ended in failure. Carries the reason the worker gave. */
export class MediaTaskFailed extends Error {
  readonly task: MediaTask;

  constructor(task: MediaTask) {
    super(task.error ?? "A tarefa não pôde ser concluída.");
    this.name = "MediaTaskFailed";
    this.task = task;
  }
}

export interface DesktopAuthorization {
  code: string;
  state: string;
  callback_uri: string;
  expires_in: number;
}

export interface DesktopSession {
  session_id: string;
  client_name: string;
  created_at: string;
  last_used_at: string;
  expires_at: string;
}

export const api = {
  login(username: string, password: string, totpCode?: string): Promise<LoginResult> {
    return request<LoginResult>("/api/auth/login", {
      method: "POST",
      body: {
        username,
        password,
        ...(totpCode === undefined ? {} : { totp_code: totpCode }),
      },
    });
  },

  logout(): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>("/api/auth/logout", { method: "POST" });
  },

  me(signal?: AbortSignal): Promise<{ user: User }> {
    return request<{ user: User }>("/api/auth/me", signal ? { signal } : {});
  },

  /**
   * Readiness doubles as the capability document. Unauthenticated on purpose —
   * it is a probe endpoint — so it can be asked before anything else.
   */
  readiness(signal?: AbortSignal): Promise<Readiness> {
    return request<Readiness>("/health/ready", signal ? { signal } : {});
  },

  // --- processing ----------------------------------------------------------

  /**
   * Queue a job. The body is the module's parameters plus the upload to run
   * them on; the server fills its own default for anything omitted, which is
   * why the form sends only the fields it actually showed.
   */
  process(config: Record<string, unknown>, signal?: AbortSignal): Promise<ProcessResult> {
    return request<ProcessResult>("/api/process", {
      method: "POST",
      body: config,
      ...(signal ? { signal } : {}),
    });
  },


  // --- job history ---------------------------------------------------------

  /**
   * The caller's own jobs, newest first.
   *
   * Always the caller's own, even for an admin: this answers "what have I
   * run", and the whole-queue view is `adminQueue`.
   */
  listJobs(
    options: { limit?: number; offset?: number } = {},
    signal?: AbortSignal,
  ): Promise<JobList> {
    const query = new URLSearchParams();
    if (options.limit !== undefined) query.set("limit", String(options.limit));
    if (options.offset !== undefined) query.set("offset", String(options.offset));
    const suffix = query.size > 0 ? `?${query}` : "";
    return request<JobList>(`/api/jobs${suffix}`, signal ? { signal } : {});
  },

  /**
   * One job, with the configuration it ran with.
   *
   * Answers 404 both for a job that does not exist and for one belonging to
   * someone else, so a caller cannot tell the two apart.
   */
  job(jobId: string, signal?: AbortSignal): Promise<JobDetail> {
    return request<JobDetail>(
      `/api/jobs/${encodeURIComponent(jobId)}`,
      signal ? { signal } : {},
    );
  },

  // --- where a job runs ----------------------------------------------------

  /**
   * What this client can do, as the policy will read it.
   *
   * Worth asking rather than hardcoding "a browser can do nothing": the same
   * screens run inside the desktop client, which answers this from a real
   * probe of a real machine.
   */
  capabilities(signal?: AbortSignal): Promise<CapabilityReport> {
    return request<CapabilityReport>(
      "/api/runtime/capabilities",
      signal ? { signal } : {},
    );
  },

  /**
   * Ask where a job would run, before anyone pays for a container.
   *
   * The module and the requested route are the whole body — no part of the
   * configuration reaches the policy — so this is cheap, and the answer is
   * advisory: `/api/process` evaluates the same policy again on the way in, so
   * nothing can be smuggled past a panel showing something else.
   *
   * Answers 409 for a local request this client cannot honour. That is a
   * refusal to render, not an error to swallow: `asRouteConflict` pulls the
   * decision out of it.
   */
  recommendRoute(
    moduleId: ModuleId,
    requestedRoute: RequestedRoute,
    signal?: AbortSignal,
  ): Promise<RouteDecision> {
    return request<RouteDecision>("/api/runtime/recommend", {
      method: "POST",
      body: { module_id: moduleId, requested_route: requestedRoute },
      ...(signal ? { signal } : {}),
    });
  },

  // --- media tasks ---------------------------------------------------------

  /**
   * Re-encode an upload smaller.
   *
   * The old route did the ffmpeg run inside this request and answered with the
   * sizes. Now the sizes arrive with the task's verdict, and asking twice while
   * one is running returns the one that is running rather than paying for a
   * second.
   */
  compress(uploadId: string): Promise<MediaTask> {
    return request<MediaTask>(`/api/compress/${encodeURIComponent(uploadId)}`, {
      method: "POST",
    });
  },

  /**
   * Ask for a finished result at another resolution.
   *
   * A POST, because the GET that downloads it must stay safe: a rescale starts
   * a container, and a prefetch or a link preview would otherwise bill the
   * account for one.
   */
  prepareRescale(jobId: string, resolution: string): Promise<MediaTask> {
    return request<MediaTask>(`/api/export/${encodeURIComponent(jobId)}/rescale`, {
      method: "POST",
      body: { resolution },
    });
  },

  /**
   * Turn an already-uploaded photo into the embedding an impersonation run
   * compares against. The photo goes through the ordinary upload path first;
   * this is only the compute.
   */
  referenceFace(uploadId: string): Promise<MediaTask> {
    return request<MediaTask>("/api/reference-face", {
      method: "POST",
      body: { upload_id: uploadId },
    });
  },

  /** Where a waiting client asks. */
  mediaTask(taskId: string, signal?: AbortSignal): Promise<MediaTask> {
    return request<MediaTask>(
      `/api/media-tasks/${encodeURIComponent(taskId)}`,
      signal ? { signal } : {},
    );
  },

  // --- desktop pairing -------------------------------------------------------

  /**
   * Confirm a desktop client, on behalf of the signed-in person.
   *
   * The API answers with the single-use code rather than redirecting to the
   * client's loopback listener, because a 303 would be a redirect the page's
   * own `form-action 'self'` policy refuses. The page navigates instead — what
   * reaches the desktop client is the same callback either way.
   */
  authorizeDesktop(
    input: {
      pkce_challenge: string;
      public_key: string;
      state_hash: string;
      callback_uri: string;
      client_name: string;
    },
  ): Promise<DesktopAuthorization> {
    return request<DesktopAuthorization>("/api/desktop/authorize", {
      method: "POST",
      body: input,
    });
  },

  /** The desktop clients paired to this account. */
  desktopSessions(signal?: AbortSignal): Promise<{ sessions: DesktopSession[] }> {
    return request<{ sessions: DesktopSession[] }>(
      "/api/desktop/sessions",
      signal ? { signal } : {},
    );
  },

  revokeDesktopSession(sessionId: string): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(
      `/api/desktop/sessions/${encodeURIComponent(sessionId)}`,
      { method: "DELETE" },
    );
  },

  // --- admin ---------------------------------------------------------------

  /** Every account. Admin-only, and the API says so on every call. */
  listUsers(signal?: AbortSignal): Promise<{ users: User[] }> {
    return request<{ users: User[] }>("/api/auth/users", signal ? { signal } : {});
  },

  createUser(input: {
    username: string;
    password: string;
    role: "admin" | "user";
    allowed_modules: ModuleId[];
  }): Promise<{ user: User }> {
    return request<{ user: User }>("/api/auth/users", { method: "POST", body: input });
  },

  /**
   * Change which modules an account may run.
   *
   * An admin's grants are always complete whatever is stored, so this is only
   * meaningful for a regular user — the screen says as much rather than
   * offering a control that does nothing.
   */
  setUserModules(userId: string, modules: ModuleId[]): Promise<{ user: User }> {
    return request<{ user: User }>(
      `/api/auth/users/${encodeURIComponent(userId)}/modules`,
      { method: "PATCH", body: { allowed_modules: modules } },
    );
  },

  deleteUser(userId: string): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api/auth/users/${encodeURIComponent(userId)}`, {
      method: "DELETE",
    });
  },

  adminQueue(signal?: AbortSignal): Promise<QueueStatus> {
    return request<QueueStatus>("/api/admin/workers", signal ? { signal } : {});
  },

  adminModels(signal?: AbortSignal): Promise<ModelStatus> {
    return request<ModelStatus>("/api/admin/models", signal ? { signal } : {});
  },

  /**
   * Change which release the workers run.
   *
   * The API additionally requires the acting admin to have a second factor
   * enrolled and the request to be same-origin; neither is something this
   * client can satisfy on its own, which is the point.
   */
  changeRelease(
    action: "promote" | "rollback",
    releaseId: string,
  ): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api/admin/models/${action}`, {
      method: "POST",
      body: { release_id: releaseId, confirmation: RELEASE_CONFIRMATION[action] },
    });
  },

  // --- direct-to-bucket upload ---------------------------------------------

  multipartStart(
    input: {
      filename: string;
      size: number;
      media_type: string;
      kind: "video" | "image";
      idempotency_key: string;
    },
    signal?: AbortSignal,
  ): Promise<MultipartView> {
    return request<MultipartView>("/api/multipart/start", {
      method: "POST",
      body: input,
      ...(signal ? { signal } : {}),
    });
  },

  multipartStatus(uploadId: string, signal?: AbortSignal): Promise<MultipartView> {
    return request<MultipartView>(
      `/api/multipart/${encodeURIComponent(uploadId)}`,
      signal ? { signal } : {},
    );
  },

  multipartSign(
    uploadId: string,
    partNumbers: number[],
    signal?: AbortSignal,
  ): Promise<{ parts: SignedPart[] }> {
    return request<{ parts: SignedPart[] }>(
      `/api/multipart/${encodeURIComponent(uploadId)}/parts/sign`,
      { method: "POST", body: { part_numbers: partNumbers }, ...(signal ? { signal } : {}) },
    );
  },

  multipartComplete(
    uploadId: string,
    parts: { part_number: number; etag: string }[],
    signal?: AbortSignal,
  ): Promise<MultipartCompletion> {
    return request<MultipartCompletion>(
      `/api/multipart/${encodeURIComponent(uploadId)}/complete`,
      { method: "POST", body: { parts }, ...(signal ? { signal } : {}) },
    );
  },

  multipartAbort(uploadId: string): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api/multipart/${encodeURIComponent(uploadId)}`, {
      method: "DELETE",
    });
  },

  // --- legacy chunked upload -----------------------------------------------

  resumableStart(
    input: { filename: string; size: number; media_type: string },
    signal?: AbortSignal,
  ): Promise<ResumableStart> {
    return request<ResumableStart>("/api/uploads/start", {
      method: "POST",
      body: input,
      ...(signal ? { signal } : {}),
    });
  },

  /**
   * Append at an offset. A 409 carries the offset the server actually has, so
   * a client that lost track can resume rather than start again.
   */
  resumableChunk(
    uploadId: string,
    offset: number,
    chunk: Blob,
    signal?: AbortSignal,
  ): Promise<{ upload_id: string; committed_offset: number }> {
    return request<{ upload_id: string; committed_offset: number }>(
      `/api/uploads/${encodeURIComponent(uploadId)}/chunk?offset=${offset}`,
      { method: "PUT", bytes: chunk, ...(signal ? { signal } : {}) },
    );
  },

  resumableStatus(uploadId: string, signal?: AbortSignal): Promise<ResumableStatus> {
    return request<ResumableStatus>(
      `/api/uploads/${encodeURIComponent(uploadId)}`,
      signal ? { signal } : {},
    );
  },

  /**
   * Assemble and inspect. Unlike the direct path this probes the file inline,
   * so it either returns a usable upload or fails — there is nothing to wait
   * for afterwards.
   */
  resumableComplete(
    uploadId: string,
    signal?: AbortSignal,
  ): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>(
      `/api/uploads/${encodeURIComponent(uploadId)}/complete`,
      { method: "POST", ...(signal ? { signal } : {}) },
    );
  },

  resumableAbort(uploadId: string): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api/uploads/${encodeURIComponent(uploadId)}`, {
      method: "DELETE",
    });
  },
};

/**
 * Wait for a media task to finish.
 *
 * Polling rather than a stream: these are seconds of ffmpeg plus a cold start,
 * and a task reports once rather than continuously — there is nothing for a
 * stream to carry between the start and the answer. The interval comes from
 * the server so every screen does not invent its own.
 *
 * Throws MediaTaskFailed for a task that failed, so a caller can tell "it did
 * not work" from "the request did not arrive" without inspecting a state
 * string.
 */
export async function waitForMediaTask(
  task: MediaTask,
  options: { signal?: AbortSignal; timeoutMs?: number } = {},
): Promise<MediaTask> {
  const deadline = Date.now() + (options.timeoutMs ?? 15 * 60 * 1000);
  let current = task;

  while (current.state !== "completed" && current.state !== "failed") {
    if (Date.now() > deadline) {
      // Long enough that reaching it means something is wrong rather than
      // slow — the reconciler gives up well before this.
      throw new Error(
        "A tarefa demorou mais do que o esperado. Ela pode ainda terminar; recarregue em alguns instantes.",
      );
    }
    await delay(current.poll_after_ms ?? 1000, options.signal);
    current = await api.mediaTask(current.task_id, options.signal);
  }

  if (current.state === "failed") throw new MediaTaskFailed(current);
  return current;
}

function delay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}
