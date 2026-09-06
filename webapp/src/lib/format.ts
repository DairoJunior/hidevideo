/**
 * How job state and timestamps are worded, in one place.
 *
 * Here rather than in each screen because the same job appears in three of
 * them — the history list, the detail page and the flow's own step 04 — and a
 * job that reads "Processando" in one and "Em andamento" in another looks like
 * two different jobs.
 */

/** The states a job row can be in, as the API reports them. */
const STATUS_LABELS: Record<string, string> = {
  pending: "Na fila",
  // Handed to the worker platform but not started: still waiting, from the
  // point of view of someone watching.
  queued: "Na fila",
  processing: "Processando",
  completed: "Concluído",
  failed: "Falhou",
  // Refused rather than broken — a different answer, and it needs different
  // wording: one says try again, the other says this file will not be run.
  blocked: "Bloqueado",
  interrupted: "Interrompido",
  expired: "Expirado",
  cancelled: "Cancelado",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

/**
 * Which tag a status is drawn as.
 *
 * Accent for the one good outcome, outline for the ones that need attention,
 * neutral for everything still in motion — so a list of twenty rows reads at a
 * glance without colour being the only signal, since the word is right there.
 */
export function statusTagClass(status: string): string {
  if (status === "completed") return "tag-accent";
  if (status === "failed" || status === "blocked" || status === "expired") return "tag-outline";
  return "tag-neutral";
}

const relative = new Intl.RelativeTimeFormat("pt-BR", { numeric: "auto" });

const DIVISIONS: { limit: number; unit: Intl.RelativeTimeFormatUnit; per: number }[] = [
  { limit: 60, unit: "second", per: 1 },
  { limit: 3600, unit: "minute", per: 60 },
  { limit: 86_400, unit: "hour", per: 3600 },
  { limit: 604_800, unit: "day", per: 86_400 },
  { limit: 2_629_800, unit: "week", per: 604_800 },
  { limit: 31_557_600, unit: "month", per: 2_629_800 },
];

/**
 * "há 2 horas", "ontem".
 *
 * Computed against the current clock at render, which is safe here because
 * every screen that shows one has fetched its data in the browser — there is
 * no server render to disagree with.
 */
export function timeAgo(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "";

  const seconds = (then.getTime() - now.getTime()) / 1000;
  const magnitude = Math.abs(seconds);

  for (const division of DIVISIONS) {
    if (magnitude < division.limit) {
      return relative.format(Math.round(seconds / division.per), division.unit);
    }
  }
  return relative.format(Math.round(seconds / 31_557_600), "year");
}

/** An absolute timestamp, for the places where "há 2 horas" is not enough. */
export function absoluteTime(iso: string): string {
  const value = new Date(iso);
  if (Number.isNaN(value.getTime())) return "";
  return value.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

/** How long a job took, from its own two timestamps. */
export function duration(startIso: string | null, endIso: string | null): string {
  if (startIso === null || endIso === null) return "—";
  const start = new Date(startIso).getTime();
  const end = new Date(endIso).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return "—";

  const total = Math.round((end - start) / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return minutes === 0 ? `${seconds} s` : `${minutes} min ${String(seconds).padStart(2, "0")} s`;
}
