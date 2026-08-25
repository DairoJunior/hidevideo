"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { useUpload } from "@/hooks/useUpload";
import { useSession } from "@/lib/session";
import { describeFile, formatBytes, UnsupportedFile } from "@/lib/upload";

/**
 * Send a file.
 *
 * The screen has one job and one piece of state, because the interesting part
 * is not the form — it is that the last stretch of the wait has nothing to do
 * with the network. Once the bytes are sent a worker still has to open the
 * file, and a bar sitting at 100% with no explanation is how someone decides
 * the app is broken and reloads.
 */
export default function UploadPage() {
  const router = useRouter();
  const { user } = useSession();
  const upload = useUpload();

  const [file, setFile] = useState<File | null>(null);
  const [pickError, setPickError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (user === null) router.replace("/login/");
  }, [user, router]);

  const choose = useCallback((chosen: File | null) => {
    setPickError(null);
    if (chosen === null) {
      setFile(null);
      return;
    }
    try {
      // Refuse a file the pipeline cannot read before uploading it, rather
      // than after. The server checks the same extension and has the last word.
      describeFile(chosen);
      setFile(chosen);
    } catch (error) {
      setFile(null);
      setPickError(
        error instanceof UnsupportedFile ? error.message : "Arquivo inválido.",
      );
    }
  }, []);

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    choose(event.dataTransfer.files.item(0));
  }

  if (user === undefined) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  const { status, progress, result, error } = upload;
  const busy = status === "working";

  return (
    <>
      <header className="appbar">
        <strong>HideVideo</strong>
        <span className="who">{user.username}</span>
        <button className="link" type="button" onClick={() => router.push("/")}>
          Módulos
        </button>
      </header>

      <main className="page">
        <h2>Enviar arquivo</h2>
        <p className="notice">
          Vídeos em {".mp4, .avi, .mov, .mkv"} ou imagens em {".jpg, .png"}.
        </p>

        {status === "done" && result !== null ? (
          <section className="panel" aria-live="polite">
            <h3>Arquivo pronto</h3>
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
              {readNumber(result.mediaInfo, "duration") !== null && (
                <>
                  <dt>Duração</dt>
                  <dd>{formatSeconds(readNumber(result.mediaInfo, "duration"))}</dd>
                </>
              )}
            </dl>
            <div className="actions">
              {/*
                The upload id travels in the URL so the next screen can be
                reloaded, shared or bookmarked without this one having stashed
                anything for it.
              */}
              <button
                className="primary"
                type="button"
                onClick={() =>
                  router.push(`/process/?upload=${encodeURIComponent(result.uploadId)}`)
                }
              >
                Processar
              </button>
              <button
                className="link"
                type="button"
                onClick={() => {
                  choose(null);
                  upload.reset();
                  if (input.current !== null) input.current.value = "";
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
            */}
            <div
              className={dragging ? "dropzone dragging" : "dropzone"}
              onDragOver={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <label className="dropzone-label" htmlFor="file">
                {file === null
                  ? "Escolha um arquivo ou arraste-o para cá"
                  : `${file.name} · ${formatBytes(file.size)}`}
              </label>
              <input
                id="file"
                ref={input}
                className="file-input"
                type="file"
                accept=".mp4,.avi,.mov,.mkv,.jpg,.jpeg,.png"
                disabled={busy}
                onChange={(event) => choose(event.target.files?.item(0) ?? null)}
              />
            </div>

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

            {progress !== null && (
              <section className="panel" aria-live="polite">
                <p className="notice">{describePhase(progress.phase)}</p>
                {/*
                  A native <progress> rather than a styled div: its width would
                  have to be an inline style attribute, which the CSP forbids —
                  and this announces itself to a screen reader for free.

                  Indeterminate while validating, because the wait has no
                  measurable length; a bar that sits at 100% reads as stuck.
                */}
                {progress.phase === "validating" ? (
                  <progress className="bar" />
                ) : (
                  <progress
                    className="bar"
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

            <div className="actions">
              <button
                className="primary"
                type="button"
                disabled={file === null || busy}
                onClick={() => {
                  if (file !== null) upload.start(file);
                }}
              >
                {busy ? "Enviando…" : "Enviar"}
              </button>
              {busy && (
                <button className="link" type="button" onClick={upload.cancel}>
                  Cancelar
                </button>
              )}
            </div>
          </>
        )}
      </main>
    </>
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
