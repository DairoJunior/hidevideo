"use client";

/**
 * Choose the face an impersonation run should aim at.
 *
 * Two steps that have to look like one. The photo goes through the ordinary
 * upload path — it is an upload like any other, and the same validation
 * applies — and then a worker turns it into the embedding the attack compares
 * against. Neither can happen inside the request that starts it, so this waits
 * for both and reports which one it is on.
 *
 * The id it produces is what the form sends. Until this existed the field was
 * a text box for an id an admin had to obtain some other way.
 */

import { useEffect, useRef, useState } from "react";
import { api, MediaTaskFailed, waitForMediaTask } from "@/lib/api";
import { useUpload } from "@/hooks/useUpload";

type Phase = "idle" | "uploading" | "embedding" | "ready" | "error";

export function ReferenceFacePicker({
  id,
  value,
  disabled,
  describedBy,
  onChange,
}: {
  id: string;
  value: string | null;
  disabled: boolean;
  describedBy?: string;
  onChange: (uploadId: string | null) => void;
}) {
  const upload = useUpload();
  const [phase, setPhase] = useState<Phase>(value ? "ready" : "idle");
  const [error, setError] = useState<string | null>(null);
  const [faces, setFaces] = useState<number | null>(null);
  const input = useRef<HTMLInputElement | null>(null);

  // Cancels the wait when the form goes away. The task keeps running — it is
  // deduplicated, so coming back finds it rather than starting another.
  const waiting = useRef<AbortController | null>(null);
  useEffect(() => () => waiting.current?.abort(), []);

  useEffect(() => {
    if (upload.status === "error") {
      setPhase("error");
      setError(upload.error);
      return;
    }
    if (upload.status !== "done" || upload.result === null) return;

    const uploadId = upload.result.uploadId;
    const attempt = new AbortController();
    waiting.current?.abort();
    waiting.current = attempt;

    setPhase("embedding");
    setError(null);

    void api
      .referenceFace(uploadId)
      .then((task) => waitForMediaTask(task, { signal: attempt.signal }))
      .then(
        (finished) => {
          if (attempt.signal.aborted) return;
          const detected = finished.result?.["faces_detected"];
          setFaces(typeof detected === "number" ? detected : null);
          setPhase("ready");
          onChange(uploadId);
        },
        (cause: unknown) => {
          if (attempt.signal.aborted) return;
          setPhase("error");
          setError(describe(cause));
          // The upload exists but is unusable as a reference, so the form must
          // not carry its id: a job would then be refused for a reason the
          // person cannot see from here.
          onChange(null);
        },
      );
    // onChange is stable in practice but not declared so; the upload result is
    // what this effect is about.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [upload.status, upload.result]);

  function choose(file: File | undefined) {
    if (file === undefined) return;
    waiting.current?.abort();
    setPhase("uploading");
    setError(null);
    setFaces(null);
    onChange(null);
    upload.start(file);
  }

  function clear() {
    waiting.current?.abort();
    upload.reset();
    setPhase("idle");
    setError(null);
    setFaces(null);
    onChange(null);
    if (input.current !== null) input.current.value = "";
  }

  const busy = phase === "uploading" || phase === "embedding";

  return (
    <>
      <input
        id={id}
        ref={input}
        type="file"
        accept="image/jpeg,image/png"
        disabled={disabled || busy}
        {...(describedBy === undefined ? {} : { "aria-describedby": describedBy })}
        onChange={(event) => choose(event.target.files?.[0])}
      />

      {phase === "uploading" && (
        <p className="notice" role="status">
          Enviando a imagem
          {upload.progress === null ? "…" : ` — ${Math.round(upload.progress.percent)}%`}
        </p>
      )}
      {phase === "embedding" && (
        <p className="notice" role="status">
          Analisando o rosto…
        </p>
      )}
      {phase === "ready" && value !== null && (
        <p className="notice" role="status">
          Rosto de referência pronto
          {faces === null ? "" : ` — ${faces} ${faces === 1 ? "rosto" : "rostos"} na imagem`}.{" "}
          <button className="btn btn-ghost" type="button" onClick={clear} disabled={disabled}>
            Trocar
          </button>
        </p>
      )}
      {phase === "error" && error !== null && (
        <p className="error" role="alert">
          {error}{" "}
          <button className="btn btn-ghost" type="button" onClick={clear} disabled={disabled}>
            Tentar outra
          </button>
        </p>
      )}
    </>
  );
}

/**
 * The worker's reasons are codes, not sentences — the control plane hands a
 * task's error straight to whoever asked, so it cannot be prose about the
 * file. The one a person can act on is worth translating; the rest are shown
 * as they are rather than replaced with something invented.
 */
function describe(cause: unknown): string {
  if (cause instanceof MediaTaskFailed) {
    if (cause.message.includes("reference_no_face_detected")) {
      return "Nenhum rosto foi detectado na imagem. Envie uma foto frontal, com o rosto visível.";
    }
    if (cause.message.includes("reference_unreadable")) {
      return "Não foi possível ler essa imagem. Tente outro arquivo.";
    }
    return cause.message;
  }
  if (cause instanceof Error && cause.message !== "") return cause.message;
  return "Não foi possível preparar o rosto de referência.";
}
