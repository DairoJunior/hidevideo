"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api, needsSecondFactor } from "@/lib/api";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";

/**
 * Sign in.
 *
 * Two steps, but only when the account has a second factor: the API answers a
 * correct password with `{twofa_required: true}` and *no* session, so the form
 * asks for the code and posts everything again. Nothing is remembered between
 * the two — the password is re-sent rather than held in a variable across a
 * round trip.
 */
/**
 * Where to go after signing in.
 *
 * Only a path on this site, and never one starting with `//` — that is a
 * protocol-relative URL, so `//evil.example/x` is a different origin wearing a
 * path's clothes. Getting this wrong turns the login page into an open
 * redirect, which is exactly the thing an attacker wants a login page to be.
 */
function safeNext(raw: string | null): string {
  if (raw === null) return "/";
  if (!raw.startsWith("/") || raw.startsWith("//")) return "/";
  return raw;
}

export default function LoginPage() {
  const router = useRouter();
  const { setUser } = useSession();

  useDocumentTitle("Entrar");

  const [next, setNext] = useState("/");

  // The desktop authorize screen sends people here with the request they were
  // making, because a native client is still blocked on its listener and
  // dropping them on the home page loses it.
  useEffect(() => {
    setNext(safeNext(new URLSearchParams(window.location.search).get("next")));
  }, []);

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [totpCode, setTotpCode] = useState("");
  const [needsCode, setNeedsCode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);

    try {
      const result = await api.login(
        username,
        password,
        needsCode ? totpCode : undefined,
      );

      if (needsSecondFactor(result)) {
        // Correct password, no session yet. Ask for the code.
        setNeedsCode(true);
        return;
      }
      setUser(result.user);
      router.replace(next);
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : "Não foi possível entrar.",
      );
      // A wrong code is worth retyping; a wrong password means starting over,
      // because the API will ask for the factor again anyway.
      if (cause instanceof ApiError && cause.status === 401 && needsCode) {
        setTotpCode("");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="centered">
      <form className="card elev-sm auth-card" onSubmit={submit}>
        <h1>HideVideo</h1>
        <p className="subtitle">
          {needsCode ? "Confirme o código do autenticador." : "Entre para continuar."}
        </p>

        {error !== null && (
          <p className="error" role="alert">
            {error}
          </p>
        )}

        {needsCode ? (
          <div className="field">
            <label htmlFor="totp">Código de verificação</label>
            <input
              className="input"
              id="totp"
              name="totp"
              value={totpCode}
              onChange={(event) => setTotpCode(event.target.value)}
              // Six digits from an authenticator: ask the phone keyboard for
              // numbers and let the browser fill it from an SMS/OTP hint.
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={8}
              required
              autoFocus
            />
          </div>
        ) : (
          <>
            <div className="field">
              <label htmlFor="username">Usuário</label>
              <input
                className="input"
                id="username"
                name="username"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
                required
                autoFocus
              />
            </div>
            <div className="field">
              <label htmlFor="password">Senha</label>
              <input
                className="input"
                id="password"
                name="password"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
                required
              />
            </div>
          </>
        )}

        <button className="btn btn-primary btn-block" type="submit" disabled={busy}>
          {busy ? "Entrando…" : needsCode ? "Confirmar" : "Entrar"}
        </button>

        {needsCode && (
          <p className="notice footnote">
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => {
                setNeedsCode(false);
                setTotpCode("");
                setError(null);
              }}
            >
              Usar outra conta
            </button>
          </p>
        )}
      </form>
    </main>
  );
}
