"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useJobProgress } from "@/hooks/useJobProgress";
import { media, type Transport } from "@/lib/progress";
import { useSession } from "@/lib/session";

/**
 * Watch a job, then compare and download what it produced.
 *
 * The job and the upload it ran on both travel in the URL, so this screen is
 * reloadable and shareable — a job can take tens of minutes and nobody should
 * have to keep a tab in exactly the state that opened it.
 *
 * The upload id is only needed for the left half of the comparison. Without it
 * the result is still shown and still downloadable; `/api/status` does not
 * report which upload a job ran on, and adding it would change a payload the
 * legacy client also reads while both are live.
 */
export default function JobPage() {
  const router = useRouter();
  const { user } = useSession();

  const [jobId, setJobId] = useState<string | null>(null);
  const [uploadId, setUploadId] = useState<string | null>(null);
  const [readParams, setReadParams] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setJobId(params.get("id"));
    setUploadId(params.get("upload"));
    setReadParams(true);
  }, []);

  useEffect(() => {
    if (user === null) router.replace("/login/");
  }, [user, router]);

  const { frame, transport, results, error, done } = useJobProgress(jobId);

  if (user === undefined || !readParams) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  const failed = frame?.status === "failed";
  const completed = frame?.status === "completed";
  const reason = frame?.error ?? results?.error ?? null;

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
        <h2>Processamento</h2>

        {jobId === null ? (
          <p className="notice">
            Nenhum trabalho informado. Volte à tela de processamento.
          </p>
        ) : (
          <>
            <dl className="facts">
              <dt>Trabalho</dt>
              <dd>
                <code>{jobId}</code>
              </dd>
              {frame !== null && (
                <>
                  <dt>Estado</dt>
                  <dd>{describeState(frame.status)}</dd>
                </>
              )}
            </dl>

            {error !== null && (
              <p className="error" role="alert">
                {error}
              </p>
            )}

            {frame === null && error === null && (
              <p className="notice">Conectando ao acompanhamento…</p>
            )}

            {frame !== null && !done && (
              <section className="panel" aria-live="polite">
                <p className="notice">{frame.stage || frame.message || "Processando…"}</p>
                {/*
                  A job that has not started has no percentage to show yet, and
                  an indeterminate bar says "waiting" where a bar at zero says
                  "stuck". Same reasoning as the upload screen's validation wait.
                */}
                {frame.status === "pending" || frame.status === "queued" ? (
                  <progress className="bar" />
                ) : (
                  <progress className="bar" value={frame.percent} max={100} />
                )}
                <p className="notice small">
                  {Math.round(frame.percent)}%
                  {frame.frame_total > 0 &&
                    ` · quadro ${frame.frame_current} de ${frame.frame_total}`}
                  {transport !== null && ` · ${describeTransport(transport)}`}
                </p>
              </section>
            )}

            {failed && (
              <p className="error" role="alert">
                {reason ?? "O processamento falhou."}
              </p>
            )}

            {completed && (
              <>
                <section className="panel">
                  <h3>Resultado</h3>
                  {/*
                    Both of these are 302s to a signed bucket URL, so the media
                    is fetched straight from the bucket and never passes through
                    the API. That is the whole reason the export routes redirect
                    rather than stream.
                  */}
                  <div className="comparison">
                    {uploadId !== null && (
                      <figure>
                        <figcaption>Original</figcaption>
                        <Preview src={media.original(uploadId)} />
                      </figure>
                    )}
                    <figure>
                      <figcaption>Protegido</figcaption>
                      <Preview src={media.result(jobId)} />
                    </figure>
                  </div>
                  {uploadId === null && (
                    <p className="notice small">
                      O arquivo original não foi informado, então apenas o resultado é
                      exibido.
                    </p>
                  )}
                </section>

                <div className="actions">
                  {/*
                    A plain link, not a fetch: the download is a navigation that
                    the browser follows to the bucket, and the filename rides
                    inside the signed URL because a redirect cannot set a header.
                  */}
                  <a className="primary button-link" href={media.download(jobId)}>
                    Baixar
                  </a>
                  <button className="link" type="button" onClick={() => router.push("/upload/")}>
                    Processar outro
                  </button>
                </div>
              </>
            )}
          </>
        )}
      </main>
    </>
  );
}

/**
 * Show the media without knowing what it is.
 *
 * The URL is a redirect, so its content type is not knowable until it has been
 * followed, and the job's own record does not say whether it produced a still
 * or a video. A `<video>` that turns out to hold an image fails silently, so
 * this starts as one and falls back to an `<img>` — which is the cheap way to
 * be right both times.
 */
function Preview({ src }: { src: string }) {
  const [isVideo, setIsVideo] = useState(true);

  if (isVideo) {
    return (
      <video className="preview" src={src} controls playsInline onError={() => setIsVideo(false)} />
    );
  }
  return <img className="preview" src={src} alt="" />;
}

function describeState(status: string): string {
  switch (status) {
    case "pending":
      return "Aguardando distribuição";
    case "queued":
      return "Na fila";
    case "processing":
      return "Processando";
    case "completed":
      return "Concluído";
    case "failed":
      return "Falhou";
    case "cancelled":
      return "Cancelado";
    case "interrupted":
      return "Interrompido";
    case "expired":
      return "Expirado";
    default:
      return status;
  }
}

/**
 * Named on screen because the three are not equivalent: polling updates once a
 * second and only after a round trip, so a bar that looks slow there may not be.
 */
function describeTransport(transport: Transport): string {
  switch (transport) {
    case "sse":
      return "tempo real";
    case "websocket":
      return "tempo real (websocket)";
    case "poll":
      return "consulta periódica";
  }
}
