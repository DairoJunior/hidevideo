import styles from "./ui.module.css";

export type StageKey = "media" | "strength" | "settings" | "destination" | "processing";
export type StageState = "upcoming" | "active" | "complete";
const stages: { key: StageKey; label: string }[] = [{ key: "media", label: "Mídia" }, { key: "strength", label: "Força" }, { key: "settings", label: "Ajustes" }, { key: "destination", label: "Destino" }, { key: "processing", label: "Processamento" }];

export function ProtectionRail({ current, states = {} }: { current: StageKey; states?: Partial<Record<StageKey, StageState>> }) {
  return <nav aria-label="Etapas da proteção"><ol className={styles.rail}>{stages.map((stage, index) => { const state = states[stage.key] ?? (stage.key === current ? "active" : "upcoming"); const accessible = state === "complete" ? `${stage.label}, etapa concluída` : `${stage.label}, etapa ${state === "active" ? "atual" : "futura"}`; return <li key={stage.key} className={styles.railItem} data-state={state}><span className={styles.railIndex}>{String(index + 1).padStart(2, "0")}</span><span className={styles.railLabel} aria-label={accessible} aria-current={stage.key === current ? "step" : undefined}>{stage.label}</span></li>; })}</ol></nav>;
}
