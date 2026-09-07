"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { RequireAdmin } from "@/components/RequireAdmin";
import {
  ApiError,
  RELEASE_CONFIRMATION,
  api,
  type ModelRelease,
  type ModelStatus,
  type ModuleId,
  type QueueStatus,
  type User,
} from "@/lib/api";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useSession } from "@/lib/session";
import { AppShell } from "@/components/AppShell";

/**
 * The operator panel: the queue, the model releases, and the accounts.
 *
 * Restricted to administrators, and restricted by the API rather than by this
 * file — every route here answers 403 to a regular user whatever the client
 * renders. `RequireAdmin` keeps the screen from being shown to someone whose
 * every request would fail, which is a different job.
 *
 * The three sections are separate on purpose: reading the queue is routine,
 * and changing which release the workers run is not.
 */
export default function AdminPage() {
  // Fora do RequireAdmin: a aba nomeia a rota mesmo quando ela recusa a
  // pessoa, porque a recusa também é uma tela que fica aberta.
  useDocumentTitle("Painel Admin");

  return (
    <RequireAdmin>
      <AdminPanel />
    </RequireAdmin>
  );
}

const MODULES: ModuleId[] = [
  "hide_video_1",
  "hide_video_2",
  "hide_video_3",
  "hide_video_4",
  "hide_video_5",
  "hide_image_1",
  "hide_image_2",
];

function AdminPanel() {
  const router = useRouter();
  const { user } = useSession();

  const [queue, setQueue] = useState<QueueStatus | null>(null);
  const [models, setModels] = useState<ModelStatus | null>(null);
  const [accounts, setAccounts] = useState<User[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      // In parallel: three independent reads, and waiting for them in sequence
      // would make the panel feel broken on a slow link.
      const [nextQueue, nextModels, nextAccounts] = await Promise.all([
        api.adminQueue(signal),
        api.adminModels(signal),
        api.listUsers(signal),
      ]);
      setQueue(nextQueue);
      setModels(nextModels);
      setAccounts(nextAccounts.users);
      setError(null);
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return;
      setError(cause instanceof ApiError ? cause.message : "Não foi possível carregar o painel. Recarregue a página para tentar de novo.");
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function changeRelease(action: "promote" | "rollback", release: ModelRelease) {
    // The API requires the word to be typed; asking for it here rather than
    // sending it silently is the whole point of the guard. A confirm dialog
    // that the client answers for the user would defeat it.
    const typed = window.prompt(
      `Digite ${RELEASE_CONFIRMATION[action]} para ${
        action === "promote" ? "promover" : "reverter para"
      } a release ${release.release}.`,
    );
    if (typed !== RELEASE_CONFIRMATION[action]) return;

    setBusy(true);
    setError(null);
    try {
      await api.changeRelease(action, release.id);
      await load();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "Não foi possível alterar a release.");
    } finally {
      setBusy(false);
    }
  }

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await work();
      await load();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "A operação falhou.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell>
      <header className="page-header">
        <p className="eyebrow">Administração</p>
        <h1 className="page-title">Painel Admin</h1>
        <p className="page-lead">
          Contas, módulos liberados por perfil e saúde dos workers. Só administradores
          veem esta página.
        </p>
      </header>

        {error !== null && (
          <p className="error" role="alert">
            {error}
          </p>
        )}

        <QueueSection queue={queue} />
        <ReleaseSection
          models={models}
          busy={busy}
          twoFactorEnabled={user?.totp_enabled === true}
          onChange={changeRelease}
        />
        <AccountsSection
          accounts={accounts}
          currentUserId={user?.id ?? ""}
          busy={busy}
          onSetModules={(id, modules) => act(() => api.setUserModules(id, modules))}
          onDelete={(id) => act(() => api.deleteUser(id))}
          onCreate={(input) => act(() => api.createUser(input))}
        />
        <LegacySection />
    </AppShell>
  );
}

function QueueSection({ queue }: { queue: QueueStatus | null }) {
  if (queue === null) return <p className="notice">Carregando a fila…</p>;

  return (
    <section className="card elev-sm">
      <h2>Fila</h2>
      <dl className="facts">
        <dt>Aguardando distribuição</dt>
        <dd>{queue.pending_jobs}</dd>
        <dt>Na fila do worker</dt>
        <dd>{queue.queued_jobs}</dd>
        <dt>Em processamento</dt>
        <dd>{queue.processing_jobs}</dd>
        <dt>Sem despacho</dt>
        {/*
          Admitted but never handed to a platform. The reconciler sweeps these,
          so a number that stays above zero means it is behind — or not running.
        */}
        <dd>{queue.undispatched_jobs}</dd>
      </dl>

      {queue.pools.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Pool</th>
              <th>Aguardando</th>
              <th>Na fila</th>
              <th>Processando</th>
            </tr>
          </thead>
          <tbody>
            {queue.pools.map((pool) => (
              <tr key={pool.pool}>
                <td data-label="Pool">{pool.pool}</td>
                <td data-label="Aguardando">{pool.pending}</td>
                <td data-label="Na fila">{pool.queued}</td>
                <td data-label="Processando">{pool.processing}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {queue.active.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Trabalho</th>
              <th>Módulo</th>
              <th>Pool</th>
              <th>Worker</th>
              <th>%</th>
              <th>Tentativa</th>
            </tr>
          </thead>
          <tbody>
            {queue.active.map((job) => (
              <tr key={job.job_id}>
                <td data-label="Trabalho">
                  <code>{job.job_id.slice(0, 8)}</code>
                </td>
                <td data-label="Módulo">{job.module_id}</td>
                <td data-label="Pool">{job.pool}</td>
                <td data-label="Worker">{job.worker_id}</td>
                <td data-label="%">{job.percent}</td>
                <td data-label="Tentativa">{job.attempt}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function ReleaseSection({
  models,
  busy,
  twoFactorEnabled,
  onChange,
}: {
  models: ModelStatus | null;
  busy: boolean;
  twoFactorEnabled: boolean;
  onChange: (action: "promote" | "rollback", release: ModelRelease) => void;
}) {
  if (models === null) return <p className="notice">Carregando as releases…</p>;

  return (
    <section className="card elev-sm">
      <h2>Releases de modelo</h2>

      {!twoFactorEnabled && (
        // Said before the buttons are used rather than after the API refuses:
        // the requirement is real either way, and discovering it from a 403 is
        // a worse way to learn it.
        <p className="notice" role="status">
          Ative o segundo fator na sua conta para poder promover ou reverter uma release.
        </p>
      )}

      {models.releases.length === 0 ? (
        <p className="notice">Nenhuma release registrada.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Release</th>
              <th>Estado</th>
              <th>Artefatos</th>
              <th>Promovida em</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {models.releases.map((release) => (
              <tr key={release.id}>
                {/*
                  Nome e marca num invólucro só: empilhada, a célula é uma
                  grade de duas colunas, e dois filhos soltos viram duas
                  linhas — a marca caía sozinha embaixo, esticada de ponta a
                  ponta. `tag` sem variante também não pintava nada: a classe
                  carrega forma e tipo, a cor vem da variante.
                */}
                <td data-label="Release">
                  <span className="tag-row">
                    {release.release}
                    {release.active && <span className="tag tag-outline">ativa</span>}
                  </span>
                </td>
                <td data-label="Estado">{release.status}</td>
                <td data-label="Artefatos">{release.artifact_count}</td>
                <td data-label="Promovida em">{formatWhen(release.promoted_at)}</td>
                {/* Sem rótulo: o cabeçalho desta coluna também é vazio. */}
                <td data-label="">
                  {!release.active && (
                    <div className="row-actions">
                      <button
                        className="btn btn-ghost"
                        type="button"
                        disabled={busy || !twoFactorEnabled}
                        onClick={() => onChange("promote", release)}
                      >
                        Promover
                      </button>
                      <button
                        className="btn btn-ghost"
                        type="button"
                        disabled={busy || !twoFactorEnabled}
                        onClick={() => onChange("rollback", release)}
                      >
                        Reverter
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {models.workers.length > 0 && (
        <>
          <h3>Modelos por worker</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Worker</th>
                <th>Modelo</th>
                <th>Versão</th>
                <th>Estado</th>
                <th>Último sinal</th>
              </tr>
            </thead>
            <tbody>
              {models.workers.map((worker) => (
                <tr key={`${worker.worker_id}/${worker.model_key}`}>
                  <td data-label="Worker">{worker.worker_id}</td>
                  <td data-label="Modelo">{worker.model_key}</td>
                  <td data-label="Versão">{worker.version}</td>
                  <td data-label="Estado">{worker.state}</td>
                  <td data-label="Último sinal">{formatWhen(worker.last_heartbeat)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {models.events.length > 0 && (
        <>
          <h3>Histórico</h3>
          <ul className="reasons">
            {models.events.slice(0, 10).map((event) => (
              <li key={event.id}>
                {formatWhen(event.created_at)} · {event.event_type}
                {event.worker_id !== null && ` · ${event.worker_id}`}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function AccountsSection({
  accounts,
  currentUserId,
  busy,
  onSetModules,
  onDelete,
  onCreate,
}: {
  accounts: User[] | null;
  currentUserId: string;
  busy: boolean;
  onSetModules: (id: string, modules: ModuleId[]) => void;
  onDelete: (id: string) => void;
  onCreate: (input: {
    username: string;
    password: string;
    role: "admin" | "user";
    allowed_modules: ModuleId[];
  }) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "user">("user");

  if (accounts === null) return <p className="notice">Carregando as contas…</p>;

  return (
    <section className="card elev-sm">
      <h2>Contas</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Usuário</th>
            <th>Papel</th>
            <th>2FA</th>
            <th>Módulos</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {accounts.map((account) => (
            <tr key={account.id}>
              <td data-label="Usuário">{account.username}</td>
              <td data-label="Papel">{account.role}</td>
              <td data-label="2FA">{account.totp_enabled ? "sim" : "não"}</td>
              <td data-label="Módulos">
                {account.role === "admin" ? (
                  // An admin's grants are always complete whatever is stored,
                  // so offering checkboxes here would be offering a control
                  // that does nothing.
                  <span className="field-hint">todos</span>
                ) : (
                  <div className="tag-row">
                    {MODULES.map((module) => (
                      <label className="check" key={module}>
                        <input
                          type="checkbox"
                          checked={account.allowed_modules.includes(module)}
                          disabled={busy}
                          onChange={(event) => {
                            const next = event.target.checked
                              ? [...account.allowed_modules, module]
                              : account.allowed_modules.filter((item) => item !== module);
                            onSetModules(account.id, next);
                          }}
                        />
                        <span>{module.replace("hide_", "").replace("_", " ")}</span>
                      </label>
                    ))}
                  </div>
                )}
              </td>
              <td data-label="">
                {/*
                  The API refuses this too — an admin deleting their own account
                  would lock the operator surface behind an account that no
                  longer exists — but there is no reason to offer the button.
                */}
                {account.id !== currentUserId && (
                  <button
                    className="btn btn-ghost"
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      if (window.confirm(`Remover ${account.username}?`)) onDelete(account.id);
                    }}
                  >
                    Remover
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Nova conta</h3>
      <div className="adv-grid">
        <div className="field">
          <label htmlFor="new-username">Usuário</label>
          <input
            id="new-username"
            value={username}
            autoComplete="off"
            disabled={busy}
            onChange={(event) => setUsername(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="new-password">Senha</label>
          <input
            id="new-password"
            type="password"
            value={password}
            autoComplete="new-password"
            disabled={busy}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        <fieldset className="field">
          <legend>Papel</legend>
          <div className="tag-row">
            {(["user", "admin"] as const).map((option) => (
              <label className="check" key={option}>
                <input
                  type="radio"
                  name="new-role"
                  checked={role === option}
                  disabled={busy}
                  onChange={() => setRole(option)}
                />
                <span>{option}</span>
              </label>
            ))}
          </div>
        </fieldset>
      </div>
      <div className="row-actions">
        <button
          className="btn btn-primary"
          type="button"
          disabled={busy || username === "" || password === ""}
          onClick={() => {
            // A new regular account starts with nothing granted; the row above
            // is where modules are handed out, deliberately as a second step.
            onCreate({ username, password, role, allowed_modules: [] });
            setUsername("");
            setPassword("");
          }}
        >
          Criar
        </button>
      </div>
    </section>
  );
}

/**
 * The door to the old UI, which is kept at `/legacy/` for comparison.
 *
 * The flag that decides whether that address answers is not, and cannot be,
 * in this app. The legacy pages are HTML that FastAPI serves; the check has to
 * happen where they are served, or the pages are readable by anyone who types
 * the path whatever this bundle renders. There is also nothing to read it
 * from: the API has no endpoint that reports feature flags, and adding one so
 * the client could hide a link would be publishing the flag to everybody in
 * order to keep it quiet.
 *
 * So this offers the door only to an admin — the one signal the session
 * carries — and says plainly that it may not open. An admin who sees a 404
 * has learned the true thing: the flag is off in this environment.
 */
function LegacySection() {
  return (
    <section className="card elev-sm">
      <h2>Interface antiga</h2>
      <p className="notice">
        A interface anterior continua publicada em <code>/legacy/</code> para comparação e como
        alternativa enquanto a migração termina. Quem serve aquelas páginas é quem decide se elas
        existem: com a flag desligada neste ambiente, o endereço responde 404 — inclusive para um
        administrador.
      </p>
      <div className="row-actions">
        {/*
          An anchor, not `router.push`: /legacy/ is another application and is
          not part of this export, so the client router would resolve it inside
          the bundle and land on the 404 page instead of leaving.

          A new tab because the point of keeping it is comparing the two, and a
          comparison you cannot put side by side is not one. `rel="noopener"`
          because the old app shares this origin, which is precisely what would
          let it reach back through `window.opener` and drive this window.
        */}
        <a
          className="btn btn-secondary"
          href="/legacy/"
          target="_blank"
          rel="noopener"
        >
          Abrir a interface antiga
        </a>
      </div>
    </section>
  );
}

function formatWhen(value: string | null): string {
  if (value === null) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString("pt-BR");
}
