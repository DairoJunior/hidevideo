"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import {
  limitSelection,
  MAX_BATCH_SIZE,
  useBatchUpload,
  type BatchController,
  type BatchItem,
} from "@/hooks/useBatchUpload";
import { useUpload } from "@/hooks/useUpload";
import { AppShell } from "@/components/AppShell";
import { StepRail } from "@/components/StepRail";
import { api, waitForMediaTask } from "@/lib/api";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";
import { describeFile, formatBytes, UnsupportedFile } from "@/lib/upload";

/**
 * Send a file, or up to twenty of them.
 *
 * The interesting part is not the form — it is that the last stretch of the
 * wait has nothing to do with the network. Once the bytes are sent a worker
 * still has to open the file, and a bar sitting at 100% with no explanation is
 * how someone decides the app is broken and reloads.
 *
 * One file and many are the same drop zone, and nobody picks a mode first: the
 * count of what was chosen decides which of the two shapes below is shown. A
 * single file keeps the panel it always had, facts and compression and a
 * button into the configure screen, because that panel is about *this* file
 * and none of it survives being multiplied by twenty.
 */
export default function UploadPage() {
  const router = useRouter();
  const { user } = useSession();
  const upload = useUpload();
  const batch = useBatchUpload();

  useDocumentTitle("Enviar mídia");

  const [files, setFiles] = useState<File[]>([]);
  const [pickError, setPickError] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (user === null) router.replace("/login/");
  }, [user, router]);

  const choose = useCallback((chosen: File[]) => {
    setPickError(null);
    setRefusal(null);

    const only = chosen.length === 1 ? chosen[0] : undefined;
    if (only !== undefined) {
      try {
        // Refuse a file the pipeline cannot read before uploading it, rather
        // than after. The server checks the same extension and has the last word.
        describeFile(only);
        setFiles([only]);
      } catch (error) {
        setFiles([]);
        setPickError(
          error instanceof UnsupportedFile
            ? error.message
            : "Arquivo não suportado. Envie MP4, AVI, MOV, MKV, JPG ou PNG.",
        );
      }
      return;
    }

    // A selection of many is not validated here on purpose. One bad extension
    // must not empty the picker, and the file it belongs to has a card of its
    // own to be refused on — see runOne in useBatchUpload.
    const limited = limitSelection(chosen);
    setRefusal(limited.refusal);
    setFiles(limited.files);
  }, []);

  const clear = useCallback(() => {
    choose([]);
    if (input.current !== null) input.current.value = "";
  }, [choose]);

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    choose([...event.dataTransfer.files]);
  }

  if (user === undefined) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  const { status, progress, result, error, validation, validationError } = upload;
  const busy = status === "working";

  return (
    <AppShell>
      {/*
        O título nomeia esta etapa. Ele e o da tela seguinte eram a mesma
        frase — a promessa do produto, dita duas vezes, em dois passos
        diferentes — e a segunda metade dela vinha repetida no lead logo
        abaixo. Aqui ainda não há proteção nenhuma aplicada; a promessa é da
        tela onde ela é escolhida.
      */}
      <header className="page-header">
        <p className="eyebrow">Processamento</p>
        <h1 className="page-title">Envie a mídia</h1>
        <p className="page-lead">
          Vídeo ou imagem. No passo seguinte você escolhe a proteção e onde vai
          publicar.
        </p>
      </header>

      <StepRail current={1} />

      <section className="card elev-sm">
        <div>
          <div className="card-kicker">01 · Mídia</div>
          <h2 className="section-title">Arquivos</h2>
        </div>

        {/*
          Outside the branch below, because the batch panel replaces the picker
          and this sentence has to outlive it: the five files that were dropped
          on the floor are still missing from the list the user is now reading.
        */}
        {refusal !== null && (
          <p className="error" role="alert">
            {refusal}
          </p>
        )}

        {batch.status !== "idle" ? (
          <BatchPanel batch={batch} onFinish={clear} />
        ) : status === "done" && result !== null ? (
          <section className="card elev-sm" aria-live="polite">
            <h3>Arquivo pronto</h3>
            {/*
              O arquivo está no bucket a partir daqui. A verificação — um
              worker abrindo o arquivo para medir o que ele é — segue em
              segundo plano e preenche as linhas abaixo quando chega. Esperar
              por ela era o que fazia o envio depender da fila de workers: sem
              nenhum publicado, todo upload falhava cinco minutos depois de
              ter dado certo.
            */}
            {validation === "pending" && (
              <p className="notice small" role="status">
                Enviado. A verificação do arquivo continua em segundo plano — você já
                pode seguir para o processamento.
              </p>
            )}
            {validation === "rejected" && (
              <p className="error" role="alert">
                {validationError ?? "O arquivo foi recusado na verificação."}
              </p>
            )}
            <dl className="facts">
              <dt>Identificador</dt>
              <dd>
                <code>{result.uploadId}</code>
              </dd>
              <dt>Tipo</dt>
              <dd>{result.kind === "video" ? "Vídeo" : "Imagem"}</dd>
              <dt>Tamanho</dt>
              <dd>{formatBytes(result.size)}</dd>
              {readNumber(result.mediaInfo, "width") !== null && (
                <>
                  <dt>Dimensões</dt>
                  <dd>
                    {readNumber(result.mediaInfo, "width")} ×{" "}
                    {readNumber(result.mediaInfo, "height")}
                  </dd>
                </>
              )}
              {/*
                `duration_sec`, not `duration`. The probe's fact names come
                from `get_video_info` in engine/core/video_io.py and travel
                unchanged through both transports; this row read a key that has
                never existed, so the duration simply never appeared — which
                looks like a design choice rather than a bug.
                tests/test_media_fact_keys.py holds the two together.
              */}
              {readNumber(result.mediaInfo, "duration_sec") !== null && (
                <>
                  <dt>Duração</dt>
                  <dd>{formatSeconds(readNumber(result.mediaInfo, "duration_sec"))}</dd>
                </>
              )}
            </dl>
            {/*
              A compressão precisa do veredito, e não só por gosto: ela grava
              de volta por `ReplaceObject`, que exige `multipart_state`
              `available`. Oferecê-la antes disso gastaria um container para
              produzir um resultado que o control plane recusaria adotar.
            */}
            {result.kind === "video" && validation === "passed" && (
              <CompressPanel uploadId={result.uploadId} />
            )}
            <div className="row-actions">
              {/*
                The upload id travels in the URL so the next screen can be
                reloaded, shared or bookmarked without this one having stashed
                anything for it.
              */}
              <button
                className="btn btn-primary"
                type="button"
                disabled={validation === "rejected"}
                onClick={() =>
                  router.push(`/process/?upload=${encodeURIComponent(result.uploadId)}`)
                }
              >
                Processar
              </button>
              <button
                className="btn btn-secondary"
                type="button"
                onClick={() => {
                  clear();
                  upload.reset();
                }}
              >
                Enviar outro
              </button>
            </div>
          </section>
        ) : (
          <>
            {/*
              A label wrapping a hidden input, so the drop zone is reachable by
              keyboard and announced as a file field — a bare div with an
              onClick is neither.

              The label is the whole zone, not the sentence inside it. It used
              to be a div holding a label, which left 36px of padding wearing
              `cursor: pointer` and doing nothing: everything but that one line
              of text was a click that went nowhere.
            */}
            <label
              htmlFor="file"
              className={dragging ? "drop dragging" : "drop"}
              onDragOver={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <svg
                className="icon"
                width="24"
                height="24"
                viewBox="0 0 256 256"
                fill="currentColor"
                aria-hidden="true"
              >
                <path d="M74.34,77.66a8,8,0,0,1,0-11.32l48-48a8,8,0,0,1,11.32,0l48,48a8,8,0,0,1-11.32,11.32L136,43.31V128a8,8,0,0,1-16,0V43.31L85.66,77.66A8,8,0,0,1,74.34,77.66ZM240,136v64a16,16,0,0,1-16,16H32a16,16,0,0,1-16-16V136a16,16,0,0,1,16-16H80a8,8,0,0,1,0,16H32v64H224V136H176a8,8,0,0,1,0-16h48A16,16,0,0,1,240,136Zm-40,32a12,12,0,1,0-12,12A12,12,0,0,0,200,168Z" />
              </svg>
              <span className="lead">{describeSelection(files)}</span>
              <span className="limits">
                Até {MAX_BATCH_SIZE} arquivos · MP4, AVI, MOV, MKV, JPG, PNG
              </span>
              {/*
                `multiple` on the same input as before, rather than a second
                one behind a toggle: the browser's picker already lets someone
                choose one file out of a multiple field, so a mode switch would
                only be a control that has to be got right before the real one
                works.
              */}
              <input
                id="file"
                ref={input}
                className="file-input"
                type="file"
                multiple
                accept=".mp4,.avi,.mov,.mkv,.jpg,.jpeg,.png"
                disabled={busy}
                onChange={(event) => choose([...(event.target.files ?? [])])}
              />
            </label>

            {pickError !== null && (
              <p className="error" role="alert">
                {pickError}
              </p>
            )}
            {error !== null && (
              <p className="error" role="alert">
                {error}
              </p>
            )}

            {/*
              The live region is the phase line, not the card. The card holds
              the byte count and the percentage, which change continuously
              while a large file uploads — a screen reader was reading the
              whole block out again on every tick of the transfer.
            */}
            {progress !== null && (
              <section className="card elev-sm">
                <p className="notice" aria-live="polite">
                  {describePhase(progress.phase)}
                </p>
                {/*
                  A native <progress> rather than a styled div: its width would
                  have to be an inline style attribute, which the CSP forbids —
                  and this announces itself to a screen reader for free.

                  Indeterminate while validating, because the wait has no
                  measurable length; a bar that sits at 100% reads as stuck.
                */}
                {progress.phase === "validating" ? (
                  <progress className="bar" aria-label="Progresso do envio" />
                ) : (
                  <progress
                    className="bar"
                    aria-label="Progresso do envio"
                    value={progress.uploadedBytes}
                    max={progress.totalBytes}
                  />
                )}
                <p className="notice small">
                  {progress.phase === "validating"
                    ? "Um worker está abrindo o arquivo."
                    : `${formatBytes(progress.uploadedBytes)} de ${formatBytes(
                        progress.totalBytes,
                      )} · ${Math.round(progress.percent)}%`}
                  {progress.transport === "chunked" && " · envio pelo servidor"}
                </p>
              </section>
            )}

            <div className="row-actions">
              <button
                className="btn btn-primary"
                type="button"
                disabled={files.length === 0 || busy}
                onClick={() => {
                  const only = files.length === 1 ? files[0] : undefined;
                  if (only !== undefined) upload.start(only);
                  else if (files.length > 1) batch.start(files);
                }}
              >
                {busy ? "Enviando…" : "Enviar"}
              </button>
              {busy && (
                <button className="btn btn-secondary" type="button" onClick={upload.cancel}>
                  Cancelar
                </button>
              )}
            </div>
          </>
        )}
      </section>
    </AppShell>
  );
}

/**
 * A batch, one card per file.
 *
 * Two things this panel deliberately does not have, both decided by the API
 * rather than by taste.
 *
 * There is no batch-wide **Processar**. `POST /api/process` takes `video_id` —
 * one upload, one module, one set of parameters — so a batch button could only
 * fan out into twenty separate requests. The version that did that was thrown
 * away: it queued twenty billable jobs from a click on a screen that had never
 * shown the config form, and when the eleventh was refused the first ten were
 * already running with no way to say so. Each finished file carries its own
 * link into the configure screen instead — the same shape as the legacy batch,
 * which put its action on each finished card rather than on the batch. A
 * batch-wide run belongs behind an endpoint that can accept a batch.
 *
 * And there is no per-file **Compactar**. Compression is one more worker task
 * per upload, and its value is the sentence it comes back with: "there was
 * nothing to save" is an answer somebody reads, file by file. Twenty of them
 * would queue twenty ffmpeg tasks into the same cpu pool the exports and the
 * reference faces share, and would double the number of states a card can be
 * in at exactly the moment this screen's only job is to say plainly which
 * files landed. A file worth shrinking is worth sending on its own, where the
 * single-file flow still offers it.
 */
function BatchPanel({
  batch,
  onFinish,
}: {
  batch: BatchController;
  onFinish: () => void;
}) {
  const router = useRouter();

  const done = batch.items.filter((item) => item.status === "done").length;
  const failed = batch.items.filter(
    (item) => item.status === "error" || item.status === "cancelled",
  ).length;
  const working = batch.status === "working";

  return (
    <section className="card elev-sm">
      <h3>{batch.items.length} arquivos</h3>
      {/*
        One live region for the whole batch, and the per-file reasons below are
        plain text. Twenty simultaneous role="alert" announcements are not
        information — this sentence is the one a screen reader needs, and it
        carries the count that says whether anything went wrong.
      */}
      <p className="notice small" role="status">
        {done} de {batch.items.length} enviados
        {failed > 0 && ` · ${failed} não ${failed === 1 ? "enviado" : "enviados"}`}
        {working && " · enviando…"}
      </p>

      <ul className="batch">
        {batch.items.map((item) => (
          <BatchCard
            key={item.id}
            item={item}
            onProcess={(uploadId) =>
              router.push(`/process/?upload=${encodeURIComponent(uploadId)}`)
            }
          />
        ))}
      </ul>

      <div className="row-actions">
        {working ? (
          <button className="btn btn-secondary" type="button" onClick={batch.cancel}>
            Cancelar
          </button>
        ) : (
          <>
            {failed > 0 && (
              <button className="btn btn-secondary" type="button" onClick={batch.retryFailed}>
                Tentar de novo ({failed})
              </button>
            )}
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => {
                batch.reset();
                onFinish();
              }}
            >
              Enviar outros
            </button>
          </>
        )}
      </div>
    </section>
  );
}

/**
 * One file's card.
 *
 * The id is shown for a finished file for the same reason the single-file
 * panel shows it: it is the only handle on that upload, and a batch is exactly
 * the situation where someone needs to paste one into the configure screen by
 * hand.
 */
function BatchCard({
  item,
  onProcess,
}: {
  item: BatchItem;
  onProcess: (uploadId: string) => void;
}) {
  // Read out to a local, because a narrowing on `item.result` would not hold
  // inside the click handler — TypeScript has to assume the property changed
  // between the render and the click.
  const uploadId = item.result?.uploadId ?? null;

  return (
    <li className="batch-item">
      <p className="batch-name">
        <span>{item.file.name}</span>
        <span className="notice small">{formatBytes(item.file.size)}</span>
      </p>

      {item.status === "working" && item.progress !== null && (
        <>
          {item.progress.phase === "validating" ? (
            <progress className="bar" aria-label={`Progresso de ${item.file.name}`} />
          ) : (
            <progress
              className="bar"
              aria-label={`Progresso de ${item.file.name}`}
              value={item.progress.uploadedBytes}
              max={item.progress.totalBytes}
            />
          )}
          <p className="notice small">
            {describePhase(item.progress.phase)}
            {item.progress.phase !== "validating" &&
              ` ${Math.round(item.progress.percent)}%`}
          </p>
        </>
      )}

      {item.status === "queued" && <p className="notice small">Na fila…</p>}
      {item.status === "working" && item.progress === null && (
        <p className="notice small">{describePhase("preparing")}</p>
      )}
      {item.status === "cancelled" && <p className="notice small">Cancelado.</p>}

      {item.status === "error" && item.error !== null && (
        <p className="error">{item.error}</p>
      )}

      {item.status === "done" && uploadId !== null && (
        <>
          <p className="notice small">
            Enviado · <code>{uploadId}</code>
            {item.validation === "pending" && " · verificando em segundo plano"}
          </p>
          <div className="row-actions">
            <button className="btn btn-secondary" type="button" onClick={() => onProcess(uploadId)}>
              Processar
            </button>
          </div>
        </>
      )}
    </li>
  );
}

/** What the drop zone's label says about what is currently chosen. */
function describeSelection(files: File[]): string {
  const only = files.length === 1 ? files[0] : undefined;
  if (only !== undefined) return `${only.name} · ${formatBytes(only.size)}`;
  if (files.length === 0) return "Escolha um arquivo ou arraste-o para cá";
  const total = files.reduce((sum, file) => sum + file.size, 0);
  return `${files.length} arquivos · ${formatBytes(total)}`;
}

/**
 * Offer to shrink the file before it is processed.
 *
 * Worth doing here and not later: everything downstream reads this upload, so
 * a re-encode that lands before the job starts is one every stage benefits
 * from — and one that lands after would be describing a file the job did not
 * use.
 *
 * The old route did the ffmpeg run inside the request and answered with the
 * sizes. Now the sizes come back with the task's verdict, and the interesting
 * case is the one where there was nothing to save: that is not a failure, and
 * it says so.
 */
function CompressPanel({ uploadId }: { uploadId: string }) {
  const [state, setState] = useState<"idle" | "working" | "done" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);

  const waiting = useRef<AbortController | null>(null);
  useEffect(() => () => waiting.current?.abort(), []);

  function compress() {
    const attempt = new AbortController();
    waiting.current?.abort();
    waiting.current = attempt;

    setState("working");
    setMessage(null);

    void api
      .compress(uploadId)
      .then((task) => waitForMediaTask(task, { signal: attempt.signal }))
      .then(
        (finished) => {
          if (attempt.signal.aborted) return;
          const said = finished.result?.["message"];
          setMessage(
            typeof said === "string" && said !== ""
              ? said
              : "Compactação concluída.",
          );
          setState("done");
        },
        (cause: unknown) => {
          if (attempt.signal.aborted) return;
          setState("error");
          setMessage(
            cause instanceof Error && cause.message !== ""
              ? cause.message
              : "Não foi possível compactar o vídeo. O arquivo original continua disponível.",
          );
        },
      );
  }

  return (
    <section className="card elev-sm">
      <h3>Compactar</h3>
      <p className="notice small">
        Reduz o tamanho do arquivo sem perda visível. Se não houver ganho, o
        original é mantido.
      </p>
      {state === "done" || state === "error" ? (
        <p className={state === "error" ? "error" : "notice"} role="status">
          {message}
        </p>
      ) : (
        <div className="row-actions">
          <button
            className="btn btn-secondary"
            type="button"
            disabled={state === "working"}
            onClick={compress}
          >
            {state === "working" ? "Compactando…" : "Compactar"}
          </button>
          {state === "working" && (
            <span className="notice small">
              A recodificação roda em um worker e leva alguns instantes.
            </span>
          )}
        </div>
      )}
    </section>
  );
}

/** Say what is happening, including the part that is not the network. */
function describePhase(phase: string): string {
  switch (phase) {
    case "preparing":
      return "Preparando o envio…";
    case "uploading":
      return "Enviando…";
    case "finalizing":
      return "Finalizando o envio…";
    case "validating":
      return "Verificando o arquivo…";
    default:
      return "Processando…";
  }
}

/**
 * The probe owns the shape of what it reports, so every field is read
 * defensively: a missing one means the screen shows less, not that it breaks.
 */
function readNumber(info: Record<string, unknown> | null, field: string): number | null {
  const value = info?.[field];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function formatSeconds(seconds: number | null): string {
  if (seconds === null) return "—";
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  return `${minutes}:${String(whole % 60).padStart(2, "0")}`;
}
