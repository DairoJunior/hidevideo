"use client";

/**
 * Where the job will run, and why.
 *
 * The last thing above the submit button, because that is the moment the
 * answer matters: a cloud run starts a paid container, and a module this
 * machine cannot run has to be refused here rather than discovered by a 409
 * after the fact. Nothing on this screen decides anything — the policy does,
 * server side, and it explains itself in the reasons this renders as given.
 */

import { useEffect, useState } from "react";
import {
  api,
  type CapabilityReport,
  type RequestedRoute,
  type RouteConflict,
} from "@/lib/api";
import type { RouteRecommendation } from "@/hooks/useRouteRecommendation";

/**
 * The three answers the API accepts, in the order the legacy screen offered
 * them. `auto` first because it is the default the server applies and the only
 * one nobody has to reason about.
 */
const CHOICES: { value: RequestedRoute; label: string; sub: string; hint: string }[] = [
  {
    value: "auto",
    label: "Automático",
    sub: "Recomendado",
    hint: "Escolhe a opção mais estável e rápida.",
  },
  {
    value: "local",
    label: "Este computador",
    sub: "Mais privado",
    hint: "Evita o envio quando o módulo é compatível.",
  },
  {
    value: "cloud",
    label: "Nuvem",
    sub: "GPU dedicada",
    hint: "Usa a fila segura e os workers dedicados.",
  },
];

/**
 * The route as a word for a person, whether it came from a recommendation or
 * from a job that is already queued.
 *
 * An unknown value is returned as it is: this client can be older than the
 * policy, and a route it has no word for is still true — inventing one would
 * be worse than showing the server's.
 */
export function describeRoute(route: string): string {
  switch (route) {
    case "local":
      return "Este computador";
    case "cloud":
      return "Nuvem";
    case "unavailable":
      return "Indisponível";
    default:
      return route;
  }
}

/**
 * Pick a route and see what the policy makes of it.
 *
 * The recommendation is passed in rather than fetched here, because the screen
 * that submits the job needs the same answer: a refusal is the one case where
 * "Processar" must not be offered.
 */
export function ExecutionRoute({
  requested,
  recommendation,
  disabled,
  onSelect,
}: {
  requested: RequestedRoute;
  recommendation: RouteRecommendation;
  disabled: boolean;
  onSelect: (route: RequestedRoute) => void;
}) {
  const { decision, refusal, loading, error } = recommendation;

  return (
    <section className="config-group rule-top">
      <div>
        <div className="card-kicker">Desempenho e privacidade</div>
        <h3 className="section-title">Onde processar este arquivo?</h3>
      </div>

      {/*
        All three stay selectable. The legacy screen disabled "este computador"
        as soon as a decision said local was unsupported, which hid the reasons
        — the person was left with a control they could not use and no sentence
        explaining it. Choosing it now produces the refusal, which is the
        information they were missing.
      */}
      <div className="route-grid" role="group" aria-label="Onde processar este arquivo?">
        {CHOICES.map((choice) => (
          <button
            key={choice.value}
            type="button"
            className="hv-pick hv-pick-flat"
            aria-pressed={requested === choice.value}
            disabled={disabled}
            onClick={() => onSelect(choice.value)}
          >
            <strong>{choice.label}</strong>
            <span className="sub">{choice.sub}</span>
            <small>{choice.hint}</small>
          </button>
        ))}
      </div>

      {/*
        One live region for whichever state the answer lands in. Two — one per
        state — would each announce their own appearance and disappearance, so
        a screen reader would hear the wait and the answer as unrelated events.
      */}
      <div role="status">
        {loading && <p className="route-explain">Analisando recursos e disponibilidade…</p>}
        {!loading && decision !== null && refusal === null && (
          <>
            <p className="route-explain">
              Este processamento vai rodar em: <strong>{describeRoute(decision.selected_route)}</strong>
            </p>
            {/*
              A list rather than the legacy screen's joined sentence: each
              reason is a separate requirement, and run together they read as
              one long complaint nobody finishes.
            */}
            {decision.reasons.length > 0 && (
              <ul className="reasons">
                {decision.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>

      {refusal !== null && <RouteRefusal conflict={refusal} />}

      {error !== null && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <ClientCapabilities />
    </section>
  );
}

/**
 * A refusal, rendered the way the policy gave it: the sentence, then every
 * requirement that failed.
 *
 * Used for both 409s — the recommendation's and `/api/process`'s — because they
 * are the same body from the same policy, and the second one is the case the
 * SPA used to show as a bare line of text.
 */
export function RouteRefusal({ conflict }: { conflict: RouteConflict }) {
  return (
    <div className="error" role="alert">
      <p className="route-explain">{conflict.message}</p>
      {conflict.decision.reasons.length > 0 && (
        <ul className="reasons">
          {conflict.decision.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * What this client declared about itself.
 *
 * Collapsed, and last: the reasons above are the part to act on. It earns its
 * place because from a browser every line reads as an absence, and seeing that
 * next to "acelerador compatível não foi detectado" is what turns the refusal
 * into something explicable rather than a verdict.
 */
function ClientCapabilities() {
  const [report, setReport] = useState<CapabilityReport | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    // Silent on failure: this is an explanation, not the decision, and an
    // error here would be one more thing on screen that nobody can act on.
    void api.capabilities(controller.signal).then(
      (answer) => setReport(answer),
      () => {},
    );
    return () => controller.abort();
  }, []);

  if (report === null) return null;

  return (
    <details className="capabilities">
      <summary>O que este cliente declara</summary>
      <dl className="facts">
        <dt>Cliente</dt>
        <dd>{report.client_type === "web" ? "Navegador" : report.client_type}</dd>
        <dt>Acelerador</dt>
        <dd>{report.accelerator === "unknown" ? "sem declaração" : report.accelerator}</dd>
        <dt>Memória</dt>
        <dd>{describeClass(report.memory_class_gib)}</dd>
        <dt>Espaço temporário</dt>
        <dd>{describeClass(report.disk_class_gib)}</dd>
        <dt>VRAM</dt>
        <dd>{describeClass(report.vram_class_gib)}</dd>
        <dt>FFmpeg</dt>
        <dd>{report.ffmpeg ? "disponível" : "sem declaração"}</dd>
      </dl>
    </details>
  );
}

/**
 * A capability class as text. Zero means the client declared nothing rather
 * than "zero gibibytes", and the wording is genderless so it reads correctly
 * under every label above.
 */
function describeClass(gib: number): string {
  return gib > 0 ? `${gib} GiB` : "sem declaração";
}
