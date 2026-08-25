"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ConfigForm, ModulePicker } from "@/components/ConfigForm";
import { ApiError, api, type ProcessResult } from "@/lib/api";
import {
  fetchSchema,
  initialValues,
  submittableValues,
  UnsupportedSchema,
  type ConfigSchema,
  type ConfigValues,
  type SchemaModule,
} from "@/lib/schema";
import { useSession } from "@/lib/session";

/**
 * Configure a module and queue a job.
 *
 * The form is not written here — it is fetched. `/api/config-schema` decides
 * which modules this account may configure and what each control is called,
 * which is what keeps the real model names out of this bundle entirely. This
 * screen only holds the answers and posts them.
 */
export default function ProcessPage() {
  const router = useRouter();
  const { user } = useSession();

  const [schema, setSchema] = useState<ConfigSchema | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [values, setValues] = useState<ConfigValues>({});
  const [uploadId, setUploadId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [queued, setQueued] = useState<ProcessResult | null>(null);

  // The upload to run on travels in the URL, so the page is reloadable and the
  // upload screen can hand off to it. Read from location rather than
  // useSearchParams, which a static export has to wrap in Suspense for no
  // benefit in a client-only app.
  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("upload");
    if (fromUrl !== null) setUploadId(fromUrl);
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
            : "Não foi possível carregar o formulário.",
        );
      },
    );
    return () => controller.abort();
  }, [user]);

  const module: SchemaModule | null = useMemo(() => {
    if (schema === null || selected === null) return null;
    return schema.modules.find((item) => item.id === selected) ?? null;
  }, [schema, selected]);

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
      setQueued(null);
    },
    [schema],
  );

  const change = useCallback((name: string, value: unknown) => {
    setValues((current) => ({ ...current, [name]: value }));
  }, []);

  async function submit() {
    if (module === null) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const result = await api.process({
        ...submittableValues(module, values),
        video_id: uploadId,
        hide_mode: module.id,
      });
      setQueued(result);
    } catch (cause) {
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

  return (
    <>
      <header className="appbar">
        <strong>HideVideo</strong>
        <span className="who">{user.username}</span>
        <button className="link" type="button" onClick={() => router.push("/upload/")}>
          Enviar arquivo
        </button>
      </header>

      <main className="page">
        <h2>Processar</h2>

        {loadError !== null && (
          <p className="error" role="alert">
            {loadError}
          </p>
        )}

        {schema === null && loadError === null && <p className="notice">Carregando o formulário…</p>}

        {schema !== null && schema.modules.length === 0 && (
          <p className="notice">
            Nenhum módulo liberado para esta conta. Fale com um administrador.
          </p>
        )}

        {schema !== null && schema.modules.length > 0 && (
          <>
            <ModulePicker
              modules={schema.modules}
              selected={selected ?? ""}
              onSelect={selectModule}
              disabled={submitting}
            />

            <div className="field">
              <label htmlFor="upload-id">Arquivo enviado</label>
              <input
                id="upload-id"
                type="text"
                value={uploadId}
                placeholder="ID do envio"
                disabled={submitting}
                onChange={(event) => setUploadId(event.target.value)}
              />
              <p className="notice small">
                O identificador que a tela de envio devolveu.
              </p>
            </div>

            {module !== null && (
              <ConfigForm
                module={module}
                values={values}
                onChange={change}
                disabled={submitting}
              />
            )}

            {submitError !== null && (
              <p className="error" role="alert">
                {submitError}
              </p>
            )}

            {queued !== null && (
              <section className="panel" aria-live="polite">
                <h3>Trabalho na fila</h3>
                <dl className="facts">
                  <dt>Identificador</dt>
                  <dd>
                    <code>{queued.job_id}</code>
                  </dd>
                  <dt>Estado</dt>
                  <dd>{queued.status === "queued" ? "Na fila" : "Aguardando distribuição"}</dd>
                  <dt>Execução</dt>
                  <dd>{queued.execution_route}</dd>
                </dl>
                {queued.execution_reasons.length > 0 && (
                  <ul className="reasons">
                    {queued.execution_reasons.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                )}
                <div className="actions">
                  {/*
                    The upload travels along so the job screen can show the two
                    side by side; /api/status does not report which upload a job
                    ran on.
                  */}
                  <button
                    className="primary"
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

            <div className="actions">
              <button
                className="primary"
                type="button"
                disabled={submitting || uploadId === "" || module === null}
                onClick={() => void submit()}
              >
                {submitting ? "Enviando…" : "Processar"}
              </button>
            </div>
          </>
        )}
      </main>
    </>
  );
}
