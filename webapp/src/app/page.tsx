"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { useModuleNames } from "@/hooks/useModuleNames";
import { api, type JobCounts, type JobSummary } from "@/lib/api";
import { statusLabel, statusTagClass, timeAgo } from "@/lib/format";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";

/**
 * What this account has run.
 *
 * This screen used to be a module picker. Choosing a module is now step 02 of
 * the flow, fed by `/api/config-schema`, so the hardcoded module table that
 * lived here — a duplicate of the server's own list, and one that drifted from
 * it — is gone.
 *
 * An expired job keeps its row. The media is deleted after 24 h but the
 * configuration is not, and "run that again" is the most useful thing a person
 * can do with a job whose output they no longer have.
 */
export default function HomePage() {
  const router = useRouter();
  const { user } = useSession();
  const moduleNames = useModuleNames();

  useDocumentTitle("Seus processamentos");

  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [counts, setCounts] = useState<JobCounts | null>(null);
  const [failed, setFailed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    // undefined means the first /me is still in flight; only a definite null
    // is a reason to send someone to the login screen.
    if (user === null) router.replace("/login/");
  }, [user, router]);

  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    api
      .listJobs({}, controller.signal)
      .then((list) => {
        setJobs(list.jobs);
        setCounts(list.counts);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [user]);

  const openJob = useCallback(
    (jobId: string) => router.push(`/job/?id=${encodeURIComponent(jobId)}`),
    [router],
  );

  const reprocess = useCallback(
    (jobId: string) => router.push(`/process/?from=${encodeURIComponent(jobId)}`),
    [router],
  );

  /*
   * The next page, appended.
   *
   * The API pages and caps at 100; without this the screen asked for the first
   * 25 and showed them, so an account with more than that silently had no way
   * to reach the rest. Offset rather than a cursor because the ordering has a
   * tiebreak on the id — see jobs.List — so a page cannot repeat or drop a row
   * between calls.
   *
   * A failure here does not clear what is already on screen: the rows that
   * loaded are still true, and replacing them with an error would throw away
   * the part that worked.
   */
  const loadMore = useCallback(async () => {
    if (jobs === null) return;
    setLoadingMore(true);
    try {
      const next = await api.listJobs({ offset: jobs.length });
      setJobs((current) => [...(current ?? []), ...next.jobs]);
      setCounts(next.counts);
    } catch {
      setFailed(true);
    } finally {
      setLoadingMore(false);
    }
  }, [jobs]);

  if (user === undefined) {
    return (
      <div className="centered">
        <p className="notice">Carregando…</p>
      </div>
    );
  }
  if (user === null) return null;

  const moduleCount = user.allowed_modules.length;

  return (
    <AppShell>
      <header className="page-header page-header-split">
        <div>
          <p className="eyebrow">Início</p>
          <h1 className="page-title">Olá, {user.username}.</h1>
          <p className="page-lead">
            Envie uma mídia, escolha como protegê-la e acompanhe o processamento até o download.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={() => router.push("/upload/")}>
          Novo processamento
        </button>
      </header>

      <div className="stat-grid">
        <div className="card elev-sm">
          <div className="card-kicker">Este mês</div>
          <div className="stat-value">{counts?.this_month ?? "—"}</div>
          <div className="stat-sub">arquivos processados</div>
        </div>
        <div className="card elev-sm">
          <div className="card-kicker">Em andamento</div>
          <div className="stat-value">{counts?.active ?? "—"}</div>
          <div className="stat-sub">na fila ou processando</div>
        </div>
        <div className="card elev-sm">
          <div className="card-kicker">Módulos</div>
          <div className="stat-value">{moduleCount}</div>
          <div className="stat-sub">
            {user.role === "admin" ? "todos liberados" : "liberados pelo admin"}
          </div>
        </div>
      </div>

      <section className="card elev-sm">
        <div className="section-head">
          <div>
            <div className="card-kicker">Recentes</div>
            <h2 className="section-title">Seus processamentos</h2>
          </div>
          <span className="section-note">Arquivos na nuvem expiram em 24 h</span>
        </div>

        <RecentJobs
          jobs={jobs}
          failed={failed}
          moduleNames={moduleNames}
          onOpen={openJob}
          onReprocess={reprocess}
          onStart={() => router.push("/upload/")}
        />

        {jobs !== null && counts !== null && jobs.length < counts.total ? (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={loadingMore}
            onClick={() => void loadMore()}
          >
            {loadingMore
              ? "Carregando…"
              : `Carregar mais (${counts.total - jobs.length} restantes)`}
          </button>
        ) : null}
      </section>

      {user.role === "admin" ? (
        <div className="admin-grid">
          <section className="card elev-sm">
            <div className="card-kicker">Admin</div>
            <h3 className="section-title">Usuários e workers</h3>
            <p className="stat-sub">Contas, módulos liberados por perfil e saúde da fila.</p>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => router.push("/admin/")}
            >
              Abrir painel
            </button>
          </section>
        </div>
      ) : null}
    </AppShell>
  );
}

/**
 * The list itself, split out so the four states it can be in — loading,
 * failed, empty, populated — read as four cases rather than one nested
 * expression.
 */
function RecentJobs({
  jobs,
  failed,
  moduleNames,
  onOpen,
  onReprocess,
  onStart,
}: {
  jobs: JobSummary[] | null;
  failed: boolean;
  moduleNames: ReturnType<typeof useModuleNames>;
  onOpen: (jobId: string) => void;
  onReprocess: (jobId: string) => void;
  onStart: () => void;
}) {
  if (failed) {
    return (
      <p className="error" role="alert">
        Não foi possível carregar seus processamentos. Recarregue a página para
        tentar de novo.
      </p>
    );
  }
  if (jobs === null) return <p className="notice">Carregando…</p>;

  if (jobs.length === 0) {
    return (
      <div className="stack">
        <p className="notice">Você ainda não processou nenhum arquivo.</p>
        <button type="button" className="btn btn-primary" onClick={onStart}>
          Enviar o primeiro arquivo
        </button>
      </div>
    );
  }

  return (
    <ul className="rows">
      {jobs.map((job) => (
        <li key={job.job_id} className="hv-row" data-expired={job.expired}>
          <button
            type="button"
            className="hv-row-button row-rule"
            onClick={() => onOpen(job.job_id)}
          >
            {/* Cortado com reticências, então o nome inteiro fica no title. */}
            <span className="truncate" title={job.filename || undefined}>
              {job.filename || "arquivo removido"}
            </span>
            {/*
              No tag rather than the raw id. A module the schema did not name
              is one this account can no longer configure; "hide_video_2" is
              not a name, and the row still says what the file was and how it
              ended, which is what the row is for.
            */}
            {moduleNames[job.module_id] === undefined ? (
              <span />
            ) : (
              <span className="tag tag-neutral">{moduleNames[job.module_id]}</span>
            )}
            <span className="num when">{timeAgo(job.queued_at)}</span>
            <span className={`tag ${statusTagClass(job.status)}`}>{statusLabel(job.status)}</span>
            <span className="chev" aria-hidden="true">
              →
            </span>
          </button>

          {/*
            The media is gone, the configuration is not — so the row keeps the
            one action that still works, which is to run it again with the same
            answers. The config travels by job id rather than in the URL: the
            process screen reads it from /api/jobs/{id}.
          */}
          {job.expired ? (
            <div className="hv-row-expired">
              <span>Arquivos removidos após 24 h. Os parâmetros ficam salvos.</span>
              <button type="button" className="btn btn-ghost" onClick={() => onReprocess(job.job_id)}>
                Reprocessar com o mesmo preset
              </button>
            </div>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
