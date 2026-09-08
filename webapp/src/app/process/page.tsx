"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ConfigForm, ModulePicker } from "@/components/ConfigForm";
import {
  describeRoute,
  ExecutionRoute,
  RouteRefusal,
} from "@/components/ExecutionRoute";
import { useRouteRecommendation } from "@/hooks/useRouteRecommendation";
import {
  ApiError,
  api,
  asRouteConflict,
  type ProcessResult,
  type RequestedRoute,
  type RouteConflict,
} from "@/lib/api";
import {
  fetchSchema,
  initialValues,
  submittableValues,
  UnsupportedSchema,
  type ConfigSchema,
  type ConfigValues,
  type SchemaModule,
} from "@/lib/schema";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";
import { AppShell } from "@/components/AppShell";
import { StepRail } from "@/components/StepRail";
import { PlatformPicker, PresetSummary } from "@/components/PlatformPicker";
import { applyPlatform, platformById, type PlatformId } from "@/lib/platforms";

/**
 * Configure a module and queue a job.
 *
 * The form is not written here — it is fetched. `/api/config-schema` decides
 * which modules this account may configure and what each control is called,
 * which is what keeps the real model names out of this bundle entirely. This
 * screen only holds the answers and posts them.
 *
 * Where the job runs is not one of those answers — it is not a module
 * parameter — so the route lives here beside the upload id, and the policy is
 * asked about it before anything is submitted. A job that cannot run where it
 * was asked to is refused on this screen, with the policy's own reasons, rather
 * than after a container has been paid for.
 */
export default function ProcessPage() {
  const router = useRouter();
  const { user } = useSession();

  useDocumentTitle("Configurar processamento");

  const [schema, setSchema] = useState<ConfigSchema | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [values, setValues] = useState<ConfigValues>({});
  const [uploadId, setUploadId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [routeConflict, setRouteConflict] = useState<RouteConflict | null>(null);
  const [requestedRoute, setRequestedRoute] = useState<RequestedRoute>("auto");
  const [queued, setQueued] = useState<ProcessResult | null>(null);
  // 2 = choose a module and a route, 3 = configure it. The flow spans /upload
  // (01) and /job (04, 05); these are the two steps that live on this screen.
  const [step, setStep] = useState<2 | 3>(2);
  const [platform, setPlatform] = useState<PlatformId>("meta");
  // Set when this screen was opened from "reprocessar": the job whose answers
  // are being repeated. Its config is applied once the schema has loaded, so
  // the module is known before its fields are filled in.
  const [repeatOf, setRepeatOf] = useState<string | null>(null);

  // The upload to run on travels in the URL, so the page is reloadable and the
  // upload screen can hand off to it. Read from location rather than
  // useSearchParams, which a static export has to wrap in Suspense for no
  // benefit in a client-only app.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get("upload");
    if (fromUrl !== null) setUploadId(fromUrl);
    const repeat = params.get("from");
    if (repeat !== null) setRepeatOf(repeat);
  }, []);

  useEffect(() => {
    if (user === null) router.replace("/login/");
  }, [user, router]);

  useEffect(() => {
    if (user === undefined || user === null) return;
    const controller = new AbortController();

    fetchSchema(controller.signal).then(
      (document) => {
        setSchema(document);
        const first = document.modules[0];
        if (first !== undefined) {
          setSelected(first.id);
          setValues(initialValues(first));
        }
      },
      (cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setLoadError(
          cause instanceof UnsupportedSchema || cause instanceof ApiError
            ? cause.message
            : "Não foi possível carregar o formulário. Recarregue a página para tentar de novo.",
        );
      },
    );
    return () => controller.abort();
  }, [user]);

  /*
   * "Reprocessar com o mesmo preset".
   *
   * Runs after the schema, because the config can only be applied once the
   * module it belongs to is selected — the fields are the module's, and
   * setting them against a different one would be filling in a form that is
   * not on screen.
   *
   * The upload is deliberately not carried over. A job old enough to be worth
   * repeating is usually one whose media has expired, and pointing at a
   * deleted upload would fail at submit with nothing on screen explaining
   * why; the person picks a file and the answers are already filled in.
   */
  useEffect(() => {
    if (repeatOf === null || schema === null) return;
    const controller = new AbortController();

    api.job(repeatOf, controller.signal).then(
      (job) => {
        const target = schema.modules.find((item) => item.id === job.module_id);
        if (target === undefined) {
          // The module ran once but is not offered to this account now.
          setSubmitError("O módulo desse processamento não está liberado para esta conta.");
          return;
        }
        setSelected(target.id);
        // Defaults first, so a field the old config did not mention is the
        // server's current default rather than missing.
        setValues({ ...initialValues(target), ...(job.config ?? {}) });
        setPlatform("custom");
        setStep(3);
      },
      (cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setSubmitError(
          "Não foi possível carregar os parâmetros desse processamento. Configure do zero ou tente de novo.",
        );
      },
    );
    return () => controller.abort();
  }, [repeatOf, schema]);

  const module: SchemaModule | null = useMemo(() => {
    if (schema === null || selected === null) return null;
    return schema.modules.find((item) => item.id === selected) ?? null;
  }, [schema, selected]);

  const recommendation = useRouteRecommendation(module?.id ?? null, requestedRoute, values);

  const selectModule = useCallback(
    (id: string) => {
      if (schema === null) return;
      const next = schema.modules.find((item) => item.id === id);
      if (next === undefined) return;
      setSelected(id);
      // Reset rather than merge: the two modules share field names but not
      // meaning, and carrying a weight across would silently configure the new
      // one from the old one's screen.
      setValues(initialValues(next));
      setSubmitError(null);
      // A refusal names a module, so it stops meaning anything the moment
      // another one is picked.
      setRouteConflict(null);
      setQueued(null);
    },
    [schema],
  );

  // The chosen route survives a change of module on purpose: it is a statement
  // about this computer, not about the module, and re-answering it for every
  // module would be asking the same question again.
  const selectRoute = useCallback((route: RequestedRoute) => {
    setRequestedRoute(route);
    setSubmitError(null);
    setRouteConflict(null);
  }, []);

  const change = useCallback((name: string, value: unknown) => {
    setValues((current) => ({ ...current, [name]: value }));
  }, []);

  async function submit() {
    if (module === null) return;
    setSubmitting(true);
    setSubmitError(null);
    setRouteConflict(null);
    try {
      const result = await api.process({
        ...submittableValues(module, values),
        video_id: uploadId,
        hide_mode: module.id,
        execution_route: requestedRoute,
      });
      setQueued(result);
    } catch (cause) {
      // The server evaluates the same policy on the way in, so a route this
      // screen believed was fine can still be refused here — a slow
      // recommendation, or a policy that moved between the two calls. Rendered
      // as the refusal it is, with its reasons, instead of as one line of text
      // that leaves nothing to act on.
      const refused = asRouteConflict(cause);
      if (refused !== null) {
        setRouteConflict(refused);
        return;
      }
      setSubmitError(
        cause instanceof ApiError ? cause.message : "Não foi possível iniciar o processamento.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  if (user === undefined) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  const platformPreset = platformById(platform);

  return (
    <AppShell>
      <header className="page-header">
        <p className="eyebrow">Processamento</p>
        <h1 className="page-title">O que humanos veem vs. o que a IA vê</h1>
        {/* A segunda frase saiu: era o título dito de novo, com mais palavras. */}
        <p className="page-lead">
          Escolha como proteger a mídia e onde ela vai ser publicada.
        </p>
      </header>

      <StepRail
        current={step}
        reached={3}
        onNavigate={(next) => {
          if (next === 1) router.push("/upload/");
          else if (next === 2 || next === 3) setStep(next);
        }}
      />

      {loadError !== null && (
        <p className="error" role="alert">
          {loadError}
        </p>
      )}

      {schema === null && loadError === null && (
        <p className="notice">Carregando o formulário…</p>
      )}

      {schema !== null && schema.modules.length === 0 && (
        <p className="notice">
          Nenhum módulo liberado para esta conta. Fale com um administrador.
        </p>
      )}

      {schema !== null && schema.modules.length > 0 && (
        <>
          {step === 2 ? (
            <section className="card elev-sm">
              <div>
                <div className="card-kicker">02 · Modo</div>
                <h2 className="section-title">Como proteger</h2>
              </div>

              <ModulePicker
                modules={schema.modules}
                selected={selected ?? ""}
                onSelect={selectModule}
                disabled={submitting}
              />

              {module !== null && (
                <ExecutionRoute
                  requested={requestedRoute}
                  recommendation={recommendation}
                  disabled={submitting}
                  onSelect={selectRoute}
                />
              )}

              <div className="row-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={module === null}
                  onClick={() => setStep(3)}
                >
                  Continuar
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => router.push("/upload/")}
                >
                  Voltar
                </button>
              </div>
            </section>
          ) : null}

          {step === 3 && module !== null ? (
            <section className="card elev-sm">
              <div>
                <div className="card-kicker">03 · Configuração</div>
                <h2 className="section-title">Onde vai publicar?</h2>
                <p className="field-hint">
                  Escolha a plataforma e configuramos o preset. Ajustes finos ficam em
                  opções avançadas.
                </p>
              </div>

              <PlatformPicker
                selected={platform}
                disabled={submitting}
                onSelect={(chosen) => {
                  setPlatform(chosen.id);
                  setValues((current) => applyPlatform(current, chosen));
                }}
              />

              <div className="config-split">
                <div className="config-controls">
                  <ConfigForm
                    module={module}
                    values={values}
                    onChange={change}
                    disabled={submitting}
                  />
                </div>

                <PresetSummary
                  module={module}
                  values={values}
                  platformName={platformPreset.name}
                />
              </div>

              {/*
                The upload id is normally handed over by the upload screen in
                the URL. The box is here for the case where it was not — a
                bookmarked /process/, or a reprocess of a job whose upload is
                still around — rather than as the ordinary way in.
              */}
              {uploadId === "" && (
                <div className="field">
                  <label htmlFor="upload-id">Arquivo enviado</label>
                  <input
                    className="input"
                    id="upload-id"
                    type="text"
                    value={uploadId}
                    placeholder="ID do envio"
                    disabled={submitting}
                    onChange={(event) => setUploadId(event.target.value)}
                  />
                  <p className="field-hint">O identificador que a tela de envio devolveu.</p>
                </div>
              )}

              {routeConflict !== null && <RouteRefusal conflict={routeConflict} />}

              {submitError !== null && (
                <p className="error" role="alert">
                  {submitError}
                </p>
              )}

              {queued !== null && (
                <section className="card elev-sm" aria-live="polite">
                  <div className="card-kicker">Na fila</div>
                  <h3 className="section-title">Processamento na fila</h3>
                  <dl className="facts">
                    <dt>Identificador</dt>
                    <dd>
                      <code>{queued.job_id}</code>
                    </dd>
                    <dt>Estado</dt>
                    <dd>{queued.status === "queued" ? "Na fila" : "Aguardando distribuição"}</dd>
                    <dt>Execução</dt>
                    <dd>{describeRoute(queued.execution_route)}</dd>
                  </dl>
                  {queued.execution_reasons.length > 0 && (
                    <ul className="reasons">
                      {queued.execution_reasons.map((reason) => (
                        <li key={reason}>{reason}</li>
                      ))}
                    </ul>
                  )}
                  <div className="row-actions">
                    {/*
                      The upload travels along so the job screen can show the
                      two side by side; /api/status does not report which
                      upload a job ran on.
                    */}
                    <button
                      className="btn btn-primary"
                      type="button"
                      onClick={() =>
                        router.push(
                          `/job/?id=${encodeURIComponent(queued.job_id)}` +
                            `&upload=${encodeURIComponent(uploadId)}`,
                        )
                      }
                    >
                      Acompanhar
                    </button>
                  </div>
                </section>
              )}

              <div className="row-actions">
                {/*
                  Disabled for a refusal, because the same policy answers
                  /api/process and the request would be refused again — but not
                  while a recommendation is in flight: the debounce means that
                  is true for a moment after every keystroke, and a submit
                  button that flickers is worse than one that submits into an
                  answer the server derives for itself anyway.
                */}
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={
                    submitting || uploadId === "" || recommendation.refusal !== null
                  }
                  onClick={() => void submit()}
                >
                  {submitting ? "Enviando…" : "Processar"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={submitting}
                  onClick={() => setStep(2)}
                >
                  Voltar
                </button>
              </div>
            </section>
          ) : null}
        </>
      )}
    </AppShell>
  );
}
