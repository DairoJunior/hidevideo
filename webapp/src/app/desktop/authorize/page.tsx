"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";

/**
 * Confirm a desktop client.
 *
 * The installed app opens this page in the system browser and then blocks on a
 * loopback listener. It is the one screen a native client depends on, and the
 * reason the whole flow exists: the browser is where the person is already
 * signed in, so the desktop app never sees a password or a 2FA code.
 *
 * Everything on screen arrives in the query string, put there by the client:
 * its name, its public key, the PKCE challenge, the state hash, and the
 * loopback address to come back to. None of it is trusted — the API validates
 * all five, and refuses any callback that is not exactly
 * `http://127.0.0.1:<port>/callback`, because the authorization code travels in
 * that URL.
 *
 * The confirmation is deliberately a button and not an effect. This is the
 * moment a person grants a program access to their account, and a page that
 * did it on load would grant it to whatever opened the page.
 */
export default function DesktopAuthorizePage() {
  const router = useRouter();
  const { user } = useSession();

  useDocumentTitle("Autorizar aplicativo");

  const [params, setParams] = useState<URLSearchParams | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [handedOff, setHandedOff] = useState(false);

  useEffect(() => {
    setParams(new URLSearchParams(window.location.search));
  }, []);

  useEffect(() => {
    if (user === null && params !== null) {
      // Come back here afterwards: the desktop client is still waiting, and
      // sending someone to a bare login loses the request it was making.
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      router.replace(`/login/?next=${next}`);
    }
  }, [user, params, router]);

  if (user === undefined || params === null) {
    return (
      <main className="centered">
        <p className="notice">Carregando…</p>
      </main>
    );
  }
  if (user === null) return null;

  const clientName = params.get("client_name") ?? "";
  const callbackURI = params.get("callback_uri") ?? "";
  const pkceChallenge = params.get("pkce_challenge") ?? "";
  const publicKey = params.get("public_key") ?? "";
  const stateHash = params.get("state_hash") ?? "";

  const complete =
    clientName !== "" && callbackURI !== "" && pkceChallenge !== "" &&
    publicKey !== "" && stateHash !== "";

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      const granted = await api.authorizeDesktop({
        pkce_challenge: pkceChallenge,
        public_key: publicKey,
        state_hash: stateHash,
        callback_uri: callbackURI,
        client_name: clientName,
      });

      // Hand the code to the client's listener. A plain navigation, because a
      // fetch would deliver it to this page rather than to the process waiting
      // on that port — and because the API's own 303 would be refused by this
      // page's `form-action 'self'` policy.
      setHandedOff(true);
      window.location.href =
        `${granted.callback_uri}?code=${encodeURIComponent(granted.code)}` +
        `&state=${encodeURIComponent(granted.state)}`;
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "Não foi possível autorizar este aplicativo.",
      );
      setBusy(false);
    }
  }

  return (
    <main className="centered">
      <section className="card elev-sm auth-card">
        <p className="eyebrow">CONEXÃO SEGURA</p>
        <h1>Autorizar {clientName || "aplicativo"}</h1>

        {!complete ? (
          <p className="error" role="alert">
            Este endereço está incompleto. Abra a autorização pelo próprio
            aplicativo em vez de colar o link.
          </p>
        ) : (
          <>
            <p className="subtitle">
              Conectar o aplicativo local à conta <strong>{user.username}</strong>.
              Sua senha e seu código de verificação não são enviados ao aplicativo.
            </p>

            <dl className="facts">
              <dt>Aplicativo</dt>
              <dd>{clientName}</dd>
              <dt>Vai responder em</dt>
              {/*
                Shown because it is the one piece a person can sanity-check: the
                API refuses anything that is not a loopback address, and seeing
                it here is what makes that refusal legible rather than magic.
              */}
              <dd>
                <code>{callbackURI}</code>
              </dd>
            </dl>

            {error !== null && (
              <p className="error" role="alert">
                {error}
              </p>
            )}

            <button className="btn btn-primary btn-block" type="button" disabled={busy} onClick={() => void confirm()}>
              {handedOff ? "Voltando ao aplicativo…" : busy ? "Autorizando…" : "Autorizar este aplicativo"}
            </button>

            <p className="notice footnote">
              A autorização expira em 60 segundos e só pode ser usada uma vez.
            </p>
          </>
        )}
      </section>
    </main>
  );
}
