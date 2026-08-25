"use client";
import { useEffect, useMemo, useReducer, useState } from "react";
import { ProtectionRail, type StageKey, type StageState } from "@/components/ui/ProtectionRail";
import { apiRequest } from "@/lib/api/client";
import type { UserRole } from "@/lib/api/contracts";
import { submitJob } from "@/features/jobs/jobClient";
import { ResultsList } from "@/features/jobs/ResultsList";
import { useJobTracker, type TrackedJob } from "@/features/jobs/useJobTracker";
import { loadJobDrafts, replaceJobDrafts, saveJobDraft } from "@/lib/storage/jobDrafts";
import { StatusMessage } from "@/components/ui/StatusMessage";
import { buildProcessRequest, resolvePreset } from "./presets";
import { initialState, workflowReducer } from "./workflowReducer";
import { MediaStep } from "./MediaStep";
import { StrengthStep } from "./StrengthStep";
import { SettingsStep } from "./SettingsStep";
import { ExecutionStep, type RuntimeDecision } from "./ExecutionStep";
import { WorkflowSummary } from "./WorkflowSummary";
import styles from "./workspace.module.css";

export function MediaWorkflow({ role = "user" }: { role?: UserRole }) {
  const restoredJobs = useMemo<TrackedJob[]>(() => loadJobDrafts().map((job) => ({ jobId: job.jobId, name: job.name, status: job.status, progress: job.status === "completed" ? 100 : 0, stage: job.status === "completed" ? "Pronto" : "Preparando" })), []);
  const [state, dispatch] = useReducer(workflowReducer, initialState); const [decision, setDecision] = useState<RuntimeDecision | null>(null); const [submitting, setSubmitting] = useState(false); const [submitError, setSubmitError] = useState(""); const { jobs, setJobs } = useJobTracker(restoredJobs, role);
  const current: StageKey = jobs.length ? "processing" : state.strength ? "settings" : state.uploads.length ? "strength" : "media";
  const states = useMemo(() => { const order: StageKey[] = ["media", "strength", "settings", "destination", "processing"]; const currentIndex = order.indexOf(current); return Object.fromEntries(order.map((key, index) => [key, index < currentIndex ? "complete" : index === currentIndex ? "active" : "upcoming"])) as Record<StageKey, StageState>; }, [current]);
  const moduleId = state.mediaKind && state.strength ? resolvePreset(state.mediaKind, state.strength).hide_mode : null;
  useEffect(() => { if (!moduleId) return; const controller = new AbortController(); apiRequest<RuntimeDecision>("/api/runtime/recommend", { method: "POST", signal: controller.signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ module_id: moduleId, requested_route: state.executionRoute }) }).then(setDecision).catch(() => setDecision(null)); return () => controller.abort(); }, [moduleId, state.executionRoute]);
  useEffect(() => { replaceJobDrafts(jobs.map((job) => ({ jobId: job.jobId, name: job.name, status: job.status === "completed" ? "completed" : job.status === "failed" || job.status === "blocked" || job.status === "interrupted" ? "failed" : "processing" }))); }, [jobs]);
  async function process() { setSubmitting(true); setSubmitError(""); try { for (const upload of state.uploads) { const response = await submitJob(buildProcessRequest(state, upload.uploadId)); const tracked = { jobId: response.job_id, name: upload.name, status: "queued", progress: 0, stage: "Preparando" }; saveJobDraft({ jobId: tracked.jobId, name: tracked.name, status: "processing" }); setJobs((previous) => [...previous, tracked]); } } catch (error) { setSubmitError(error instanceof Error ? error.message : "Não foi possível iniciar o processamento."); } finally { setSubmitting(false); } }
  const allCompleted = jobs.length > 0 && jobs.every((job) => job.status === "completed");
  return <main aria-label="Configurar proteção" className={styles.shell}><header className={styles.topbar}><div className={styles.brand}>HIDE<span>VIDEO</span></div><span className={styles.badge}>{role === "admin" ? "VISÃO ADMINISTRATIVA" : "STUDIO DE PROTEÇÃO"}</span></header><section className={styles.hero}><p className="eyebrow">FLUXO INTELIGENTE DE MÍDIA</p><h1>Proteção que acompanha seu ritmo.</h1><p>Escolha a mídia, defina a força e acompanhe cada arquivo até o download. Nada fica preso à sessão do navegador.</p></section><ProtectionRail current={current} states={states} /><div className={styles.layout}><div className={styles.flow}><div className={styles.panel}><MediaStep state={state} dispatch={dispatch} /></div>{state.uploads.length ? <div className={styles.panel}><StrengthStep state={state} dispatch={dispatch} /></div> : null}{state.strength ? <><div className={styles.panel}><SettingsStep role={role} state={state} dispatch={dispatch} /></div><div className={styles.panel}><ExecutionStep route={state.executionRoute} decision={decision} onChange={(route) => dispatch({ type: "setExecutionRoute", route })} /></div></> : null}{submitError ? <StatusMessage>{submitError}</StatusMessage> : null}{jobs.length ? <section id="resultados" className={`${styles.panel} ${styles.processing}`}><h2>Processamento</h2><p>Você pode fechar ou recarregar esta página. Os trabalhos reaparecem automaticamente.</p><ResultsList jobs={jobs} /></section> : null}</div><WorkflowSummary state={state} processing={submitting} allCompleted={allCompleted} onProcess={() => void process()} /></div></main>;
}
