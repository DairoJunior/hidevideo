"use client";
import { useState, type Dispatch } from "react";
import { Button } from "@/components/ui/Button";
import { StatusMessage } from "@/components/ui/StatusMessage";
import { uploadFile } from "./uploadAdapter";
import type { WorkflowAction, WorkflowState } from "./types";
import styles from "./steps.module.css";

export function MediaStep({ state, dispatch }: { state: WorkflowState; dispatch: Dispatch<WorkflowAction> }) {
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function choose(files: FileList | null) { if (!files || !state.mediaKind) return; setBusy(true); setError(""); for (const file of Array.from(files)) { try { dispatch({ type: "uploadCompleted", upload: await uploadFile(file, state.mediaKind) }); } catch (reason) { setError(reason instanceof Error ? reason.message : "Não foi possível enviar o arquivo."); } } setBusy(false); }
  return <section className={styles.section}><h2 className={styles.heading}>Qual mídia você quer proteger?</h2><p className={styles.subheading}>Escolha o formato primeiro. As opções seguintes se adaptam ao arquivo.</p><div className={styles.grid}><Button type="button" className={`${styles.choice} ${state.mediaKind === "video" ? styles.choiceSelected : ""}`} aria-pressed={state.mediaKind === "video"} onClick={() => dispatch({ type: "selectMedia", media: "video" })}><strong>Vídeo</strong><span>Anúncios, criativos e conteúdo audiovisual.</span></Button><Button type="button" className={`${styles.choice} ${state.mediaKind === "image" ? styles.choiceSelected : ""}`} aria-pressed={state.mediaKind === "image"} onClick={() => dispatch({ type: "selectMedia", media: "image" })}><strong>Imagem</strong><span>Feed, stories, banners e peças estáticas.</span></Button></div>{state.mediaKind ? <label className={styles.drop}><span>{busy ? "Enviando com segurança…" : `Selecionar ${state.mediaKind === "video" ? "vídeos" : "imagens"}`}</span><input disabled={busy} aria-label={`Selecionar ${state.mediaKind === "video" ? "vídeos" : "imagens"}`} type="file" multiple accept={state.mediaKind === "video" ? "video/mp4,video/quicktime,video/x-matroska,video/x-msvideo" : "image/jpeg,image/png,image/webp"} onChange={(event) => void choose(event.target.files)} /></label> : null}{error ? <StatusMessage>{error}</StatusMessage> : null}{state.uploads.length ? <ul className={styles.queue}>{state.uploads.map((upload) => <li key={upload.uploadId}><span>{upload.name}</span><strong>Enviado</strong></li>)}</ul> : null}</section>;
}
