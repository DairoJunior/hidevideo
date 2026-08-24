"use client";

/**
 * Who is signed in, for the whole app.
 *
 * The session itself lives in an httpOnly cookie the browser sends on its own;
 * this holds only what the API said about it, so that every screen does not
 * have to ask again. Nothing here is authoritative — the API decides on every
 * request, and a 401 anywhere collapses this back to signed-out.
 */

import { createContext, useContext } from "react";
import type { ModuleId, User } from "./api";

export interface SessionState {
  /** Undefined while the first /me call is in flight. */
  user: User | null | undefined;
  /** Replace the current user, after a login or a profile change. */
  setUser: (user: User | null) => void;
  /** Ask the API again; used after an action that may have changed the account. */
  refresh: () => Promise<void>;
}

export const SessionContext = createContext<SessionState | null>(null);

export function useSession(): SessionState {
  const session = useContext(SessionContext);
  if (session === null) {
    // A component outside the provider would silently render as signed-out,
    // which is worse than failing loudly during development.
    throw new Error("useSession must be used inside <SessionProvider>");
  }
  return session;
}

/**
 * Whether a user may open a module.
 *
 * The API enforces this too — it has to, since nothing stops a request being
 * made directly — so this is only about not offering something that would be
 * refused.
 */
export function canUseModule(user: User | null | undefined, module: ModuleId): boolean {
  return user?.allowed_modules.includes(module) ?? false;
}
