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
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  /** Sent as JSON. Omit for a request with no body. */
  body?: unknown;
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
  const { method = "GET", body, signal } = options;

  const init: RequestInit = {
    method,
    // The session is an httpOnly cookie; without this it is simply not sent.
    credentials: "same-origin",
    // Spread rather than assigned undefined: exactOptionalPropertyTypes draws
    // a distinction between "absent" and "present but undefined", and a
    // Content-Type on a bodyless request is not the same as no header.
    ...(body === undefined
      ? {}
      : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    ...(signal ? { signal } : {}),
  };

  let response: Response;
  try {
    response = await fetch(url(path), init);
  } catch (cause) {
    // fetch only rejects for network-level failures, which are worth
    // distinguishing from anything the server said.
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(0, "Não foi possível falar com o servidor.", null);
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
};
