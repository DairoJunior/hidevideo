"use client";
import { createContext, useEffect, useState, type ReactNode } from "react";
import { apiRequest } from "@/lib/api/client";
import type { SessionUser } from "@/lib/api/contracts";
export type SessionState = { status: "loading" | "authenticated" | "anonymous"; user: SessionUser | null };
export const SessionContext = createContext<SessionState>({ status: "loading", user: null });
export function SessionProvider({ children }: { children: ReactNode }) { const [state, setState] = useState<SessionState>({ status: "loading", user: null }); useEffect(() => { const controller = new AbortController(); apiRequest<{ user: SessionUser }>("/api/auth/me", { signal: controller.signal }).then(({ user }) => setState({ status: "authenticated", user })).catch(() => { if (!controller.signal.aborted) setState({ status: "anonymous", user: null }); }); return () => controller.abort(); }, []); return <SessionContext.Provider value={state}>{children}</SessionContext.Provider>; }
