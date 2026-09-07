"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, api, type User } from "@/lib/api";
import { SessionContext } from "@/lib/session";

/**
 * Resolves who is signed in, once, and holds it for the app.
 *
 * The session is an httpOnly cookie, so this cannot read it — it asks the API.
 * Until that answers, `user` is undefined, which is a third state the screens
 * need: rendering a signed-out view during the first round trip would flash a
 * login form at someone who is already signed in.
 */
export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const { user: current } = await api.me(signal);
      setUser(current);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      // A 401 is the normal signed-out answer, not a failure worth surfacing.
      // Anything else — the API being down, the schema mismatched — also
      // leaves the app signed out, and the screen that needs data will say so.
      if (!(error instanceof ApiError)) throw error;
      setUser(null);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const value = useMemo(
    () => ({ user, setUser, refresh: async () => { await load(); } }),
    [user, load],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
