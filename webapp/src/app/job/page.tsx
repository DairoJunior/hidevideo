"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useJobProgress } from "@/hooks/useJobProgress";
import { api, waitForMediaTask } from "@/lib/api";
import { media, type Transport } from "@/lib/progress";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";
import { AppShell } from "@/components/AppShell";
import { StepRail } from "@/components/StepRail";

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

  /*
   * A aba carrega o estado, não só o nome do produto.
   *
   * Esta é a tela que fica aberta enquanto o processamento roda — minutos,
   * numa aba entre outras —, então a porcentagem ali é a única parte desta
   * interface que a pessoa consegue ler sem voltar para cá.
   *
   * Acima dos retornos antecipados, como todo hook: entre o estado de
   * carregamento e a tela pronta, a contagem de hooks tem que ser a mesma.
   */
  useDocumentTitle(tabState(jobId, frame));

  if (user === undefined || !readParams) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  const failed = frame?.status === "failed";
  // Refused, not broken. A separate case because the two are different answers
  // to a user: one says try again, the other says this file will not be
  // processed. The sentence comes from the API's masked label table, so it says
  // the same thing here as it does on the legacy page.
  const blocked = frame?.status === "blocked";
  const completed = frame?.status === "completed";
  // The rescale is video-only — the API refuses it for a still — so the
  // control is not offered for one.
  const isImage = results?.results?.["is_image"] === true;
  const reason = frame?.error ?? results?.error ?? null;

  return (
    <AppShell>
      <header className="page-header">
        <p className="eyebrow">{completed ? "Resultado" : "Processamento"}</p>
        <h1 className="page-title">
          {completed ? "Comparação: humano vs. IA" : "Aplicando a proteção"}
        </h1>
      </header>

      <StepRail
        current={completed ? 5 : 4}
        reached={completed ? 5 : 4}
        onNavigate={(next) => {
          if (next === 1) router.push("/upload/");
          else if (next === 2 || next === 3) router.push("/process/");
        }}
      />

      <section className="card elev-sm">
        <div className="card-kicker">{completed ? "05 · Resultado" : "04 · Processamento"}</div>

        {jobId === null ? (
          <div className="stack">
            <p className="notice">
              Este endereço não diz qual processamento acompanhar.
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => router.push("/process/")}
            >
              Voltar à configuração
            </button>
          </div>
        ) : (
          <>
            <dl className="facts">
              <dt>Processamento</dt>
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

            {/*
              No live region around the whole block. The percentage changes on
              every frame the worker reports, and a polite region holding it
              makes a screen reader read the number out dozens of times during
              a job that runs for minutes. The stage below is the part worth
              announcing, and it changes a handful of times.
            */}
            {frame !== null && !done && (
              <div className="stack">
                {/*
                  A job that has not started has no percentage to show yet, and
                  an indeterminate bar says "waiting" where a bar at zero says
                  "stuck". Same reasoning as the upload screen's validation wait.
                */}
                <div className="bar-track">
                  {frame.status === "pending" || frame.status === "queued" ? (
                    <progress className="hv-bar" aria-label="Progresso do processamento" />
                  ) : (
                    <progress
                      className="hv-bar"
                      aria-label="Progresso do processamento"
                      value={frame.percent}
                      max={100}
                    />
                  )}
                </div>
                <div className="progress-meta">
                  <span className="num">{Math.round(frame.percent)}%</span>
                  <span className="stage" aria-live="polite">
                    {frame.stage || frame.message || "Processando…"}
                  </span>
                </div>
                <p className="field-hint">
                  {frame.frame_total > 0 &&
                    `Quadro ${frame.frame_current} de ${frame.frame_total}`}
                  {frame.frame_total > 0 && transport !== null && " · "}
                  {transport !== null && describeTransport(transport)}
                </p>
              </div>
            )}

            {failed && (
              <p className="error" role="alert">
                {reason ?? "O processamento falhou. Envie o arquivo de novo para tentar outra vez."}
              </p>
            )}

            {blocked && (
              <p className="error" role="alert">
                {reason ?? "Processamento bloqueado por conteúdo sensível."}
              </p>
            )}

            {completed && (
              <>
                {/*
                  Both of these are 302s to a signed bucket URL, so the media
                  is fetched straight from the bucket and never passes through
                  the API. That is the whole reason the export routes redirect
                  rather than stream.
                */}
                <div className="panel-grid">
                  {uploadId !== null && (
                    <div className="hv-panel" data-side="before">
                      <h2>
                        <span className="mark" aria-hidden="true" />O que foi enviado
                      </h2>
                      <div className="hv-frame">
                        <Preview src={media.original(uploadId)} />
                      </div>
                    </div>
                  )}
                  <div className="hv-panel" data-side="after">
                    <h2>
                      <span className="mark" aria-hidden="true" />O que a IA vai ver
                    </h2>
                    <div className="hv-frame">
                      <Preview src={media.result(jobId)} />
                    </div>
                  </div>
                </div>
                {uploadId === null && (
                  <p className="field-hint">
                    O arquivo original não foi informado, então apenas o resultado é exibido.
                  </p>
                )}

                <div className="row-actions export-bar">
                  {/*
                    A plain link, not a fetch: the download is a navigation that
                    the browser follows to the bucket, and the filename rides
                    inside the signed URL because a redirect cannot set a header.
                  */}
                  <a className="btn btn-primary" href={media.download(jobId)}>
                    Baixar
                  </a>
                  <button className="btn btn-secondary" type="button" onClick={() => router.push("/upload/")}>
                    Processar outro
                  </button>
                </div>

                {!isImage && <ResolutionDownload jobId={jobId} />}
              </>
            )}
          </>
        )}
      </section>
    </AppShell>
  );
}

/**
 * Download the result at a smaller resolution.
 *
 * Two steps, deliberately. Asking is a POST, because producing the file starts
 * a worker container and a GET that does that is one a prefetch, a link
 * preview or a browser retry can bill the account for. Only once the task has
 * finished does the download link appear, and that link is the ordinary export
 * route — which by then has bytes to redirect to.
 */
function ResolutionDownload({ jobId }: { jobId: string }) {
  const [resolution, setResolution] = useState<string>(RESOLUTIONS[0]);
  const [state, setState] = useState<"idle" | "working" | "ready" | "error">("idle");
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState<string | null>(null);

  const waiting = useRef<AbortController | null>(null);
  useEffect(() => () => waiting.current?.abort(), []);

  function prepare() {
    const attempt = new AbortController();
    waiting.current?.abort();
    waiting.current = attempt;

    setState("working");
    setError(null);
    setReady(null);

    void api
      .prepareRescale(jobId, resolution)
      .then((task) => waitForMediaTask(task, { signal: attempt.signal }))
      .then(
        () => {
          if (attempt.signal.aborted) return;
          setReady(resolution);
          setState("ready");
        },
        (cause: unknown) => {
          if (attempt.signal.aborted) return;
          setState("error");
          setError(
            cause instanceof Error && cause.message !== ""
              ? cause.message
              : "Não foi possível preparar essa resolução. Tente de novo em alguns instantes.",
          );
        },
      );
  }

  return (
    <section className="card elev-sm">
      <h2>Outra resolução</h2>
      {/* Radios, like every other single-valued choice on this site. */}
      <fieldset className="field">
        <legend>Tamanho</legend>
        <div className="seg" role="radiogroup" aria-label="Resolução de exportação">
          {RESOLUTIONS.map((option) => (
            <label className="seg-opt" key={option}>
              <input
                type="radio"
                name="resolution"
                value={option}
                checked={resolution === option}
                disabled={state === "working"}
                onChange={() => {
                  setResolution(option);
                  // The prepared file is for the size that was prepared;
                  // keeping the link after a change would hand out the wrong
                  // one.
                  setReady(null);
                  setState("idle");
                }}
              />
              <span>{option}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="row-actions">
        {ready === resolution ? (
          <a className="btn btn-primary" href={media.downloadAt(jobId, ready)}>
            Baixar {ready}
          </a>
        ) : (
          <button
            className="btn btn-secondary"
            type="button"
            disabled={state === "working"}
            onClick={prepare}
          >
            {state === "working" ? "Preparando…" : "Preparar"}
          </button>
        )}
      </div>
      {state === "working" && (
        <p className="field-hint" role="status">
          O redimensionamento roda em um worker; isso costuma levar alguns segundos.
        </p>
      )}
      {state === "error" && error !== null && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

/**
 * The sizes offered. Fixed rather than free-form: each one is an ffmpeg filter
 * on a worker, and a list is the honest shape of "the ones we will produce".
 */
const RESOLUTIONS = ["1920x1080", "1280x720", "854x480", "640x360"] as const;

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

/**
 * O que a aba diz, em uma linha.
 *
 * A ordem é a da leitura de quem passa os olhos: primeiro o número que muda,
 * depois o estado. Um processamento que ainda não começou não tem
 * porcentagem — "0%" numa aba lê como travado, que é a mesma razão pela qual
 * a barra desta tela fica indeterminada até haver o que medir.
 */
function tabState(
  jobId: string | null,
  frame: { status: string; percent: number } | null,
): string {
  if (jobId === null) return "Processamento";
  if (frame === null) return "Conectando";
  if (frame.status === "completed") return "Concluído";
  if (frame.status === "failed") return "Falhou";
  if (frame.status === "cancelled") return "Cancelado";
  if (frame.status === "pending" || frame.status === "queued") {
    return describeState(frame.status);
  }
  return `${Math.round(frame.percent)}% · Processando`;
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
