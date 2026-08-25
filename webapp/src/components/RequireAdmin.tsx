"use client";

import { useSession } from "@/lib/session";

/**
 * Renders an operator-only screen, and nothing at all for anyone else.
 *
 * Worth being clear about what this is and is not. It is **not** the access
 * control — the API refuses every admin route to a non-admin with a 403,
 * reading the role from the account on each request rather than from the
 * session token, so an admin who is demoted loses the surface immediately.
 * This is what stops a regular user being shown a page whose every request
 * would fail, and it stops the operator screens from being a discoverable part
 * of the product for people they are not for.
 *
 * A client-side check alone would be decoration: the bundle is public, the
 * routes are guessable, and `role` here came from the same API that enforces
 * the rule anyway.
 */
export function RequireAdmin({ children }: { children: React.ReactNode }) {
  const { user } = useSession();

  if (user === undefined) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }

  // Signed out and signed in without the role are told different things: one
  // is a step to take, the other is not.
  if (user === null) {
    return (
      <div className="centered">
        <p className="notice">Entre para continuar.</p>
      </div>
    );
  }

  if (user.role !== "admin") {
    return (
      <div className="centered">
        <p className="notice" role="alert">
          Esta área é restrita a administradores.
        </p>
      </div>
    );
  }

  return <>{children}</>;
}
