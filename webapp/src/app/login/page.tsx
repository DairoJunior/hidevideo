"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ApiError, api, needsSecondFactor } from "@/lib/api";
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
export default function LoginPage() {
  const router = useRouter();
  const { setUser } = useSession();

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
      router.replace("/");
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
    <div className="centered">
      <form className="card" onSubmit={submit}>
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

        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Entrando…" : needsCode ? "Confirmar" : "Entrar"}
        </button>

        {needsCode && (
          <p className="notice" style={{ marginTop: 14, marginBottom: 0 }}>
            <button
              className="link"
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
    </div>
  );
}
