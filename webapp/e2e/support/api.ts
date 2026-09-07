/**
 * The control plane, faked in the browser.
 *
 * Every screen in this app gets all of its data from the API at runtime, so a
 * browser test either needs a control plane, a database, a bucket and a worker
 * platform — or it needs none of them and answers the requests itself. This is
 * the second choice: the static export is served from `out/` and every request
 * to `/api`, `/health` and the bucket is answered from the table below. That is
 * what lets the suite run in CI today, where nothing is deployed, and it is
 * what makes it fast enough to run on every push.
 *
 * **What this therefore cannot catch: a real API contract change.** The bodies
 * below are the *client's belief* about the contract, not the contract. If a Go
 * handler renames a field, adds a required one, or changes a status code, these
 * fixtures keep answering the old shape and every test here stays green while
 * the deployed app breaks. Nothing in a hermetic suite can see that; it is the
 * price of not needing a database. So they have to be regenerated from the Go
 * handlers whenever those move, and the two cheap ways to make that a gate
 * rather than a habit are both worth doing:
 *
 * 1. Golden files. `go/internal/configschema` already builds the whole form in
 *    process, so a Go test can marshal `Build` for each role into
 *    `webapp/e2e/support/config-schema.{admin,user}.json` behind a `-update`
 *    flag and compare against the checked-in copy otherwise. This module then
 *    imports the JSON instead of authoring a schema, and a field renamed in Go
 *    fails `go test` in the same commit. The same trick covers `/health/ready`,
 *    `/api/runtime/recommend` and `/api/status`, all of which are pure structs.
 * 2. The version handshake. `configschema.Version` and
 *    `SUPPORTED_SCHEMA_VERSION` are the same string in two languages, and a Go
 *    test that reads the constant out of `src/lib/schema.ts` and compares them
 *    is four lines. That one is already load-bearing: the client refuses to
 *    render a document whose version it does not know, so a bump nobody
 *    mirrored is a blank form for everybody.
 *
 * Typing the fixtures with the app's own exported interfaces is the cheap half
 * of the same idea, and it is done throughout below: a field the client stops
 * declaring, or declares differently, fails `npm run typecheck`.
 */

import type { Page, Route } from "@playwright/test";
import { BUCKET_PREFIX, isControlPlane, isFaked } from "./routes";
import { test as strict, expect } from "./strict";
import type {
  CapabilityReport,
  DesktopAuthorization,
  JobDetail,
  JobList,
  MediaTask,
  ModelStatus,
  ModuleId,
  MultipartCompletion,
  MultipartView,
  ProcessResult,
  QueueStatus,
  Readiness,
  ResumableStart,
  ResumableStatus,
  RouteDecision,
  SignedPart,
  User,
} from "../../src/lib/api";
import type { JobResults, JobState } from "../../src/lib/progress";
import type { ConfigSchema } from "../../src/lib/schema";
import { SUPPORTED_SCHEMA_VERSION } from "../../src/lib/schema";

// --- the accounts ---------------------------------------------------------

/** Every module the product offers, which is what an admin always effectively has. */
const EVERY_MODULE: ModuleId[] = [
  "hide_video_1",
  "hide_video_2",
  "hide_video_3",
  "hide_video_4",
  "hide_video_5",
  "hide_image_1",
  "hide_image_2",
];

/**
 * An administrator. `allowed_modules` is complete because the API reports the
 * *effective* set for an admin whatever is stored on the row, and a fixture
 * that reported a subset would be testing a state the server cannot produce.
 */
export const OPERATOR: User = {
  id: "acct-operator",
  username: "operadora",
  role: "admin",
  created_at: "2026-01-04T09:12:00Z",
  active: true,
  totp_enabled: true,
  allowed_modules: EVERY_MODULE,
};

/** A regular account with two grants, so a filtered list has something to hide. */
export const ANALYST: User = {
  id: "acct-analyst",
  username: "ana",
  role: "user",
  created_at: "2026-02-18T14:30:00Z",
  active: true,
  totp_enabled: false,
  allowed_modules: ["hide_video_1", "hide_image_1"],
};

// --- the form -------------------------------------------------------------

/**
 * A processing form, invented rather than copied.
 *
 * Deliberately none of the real field names, labels or choice values: those are
 * the strings `scripts/check-bundle.mjs` refuses to let into a bundle, and
 * writing them into the repo's test data to prove the client can render them
 * would defeat the point twice over — once by storing them, and once by making
 * the test assert on wording that only ever reaches an admin. The client is
 * told what to render and renders what it is handed, so a synthetic document
 * exercises exactly the same code paths.
 *
 * What it does have to contain is one of everything structural: a plain group
 * and an advanced one, a slider whose step is 1/255 so the "4/255" formatting
 * is covered, a toggle, and a field conditional on that toggle.
 *
 * The two modules are the two `ANALYST` was granted, so the same document
 * serves the filtered account and the complete one.
 */
export const FORM: ConfigSchema = {
  // Read from the client's own constant rather than typed as "1". The screen
  // refuses a document whose version it does not recognise, so a literal here
  // would keep every test passing through a bump that blanks the real form —
  // and the Go constant it mirrors is the other half worth pinning (see above).
  version: SUPPORTED_SCHEMA_VERSION,
  modules: [
    {
      id: "hide_video_1",
      name: "Proteção de vídeo",
      summary: "Aplica a proteção quadro a quadro.",
      groups: [
        {
          id: "essencial",
          title: "Essencial",
          fields: [
            {
              name: "intensidade",
              control: "slider",
              label: "Intensidade",
              hint: "Mais intensidade protege mais e pode ficar visível.",
              default: 4 / 255,
              min: 1 / 255,
              max: 16 / 255,
              step: 1 / 255,
            },
            {
              name: "reforcar",
              control: "toggle",
              label: "Reforçar o resultado",
              default: false,
            },
            {
              // The pattern the real form uses throughout: switching something
              // on is what makes its weight worth showing.
              name: "reforco_peso",
              control: "number",
              label: "Peso do reforço",
              default: 0.5,
              min: 0,
              max: 1,
              step: 0.05,
              show_when: { field: "reforcar", equals: true },
            },
          ],
        },
        {
          id: "avancado",
          title: "Avançado",
          advanced: true,
          fields: [
            {
              name: "observacao",
              control: "text",
              label: "Observação",
              default: "",
              placeholder: "opcional",
            },
          ],
        },
      ],
    },
    {
      id: "hide_image_1",
      name: "Proteção de imagem",
      summary: "Aplica a proteção a uma imagem.",
      groups: [
        {
          id: "essencial",
          title: "Essencial",
          fields: [
            {
              name: "perfil",
              control: "choice",
              label: "Perfil",
              default: "equilibrado",
              choices: [
                { value: "leve", label: "Leve" },
                { value: "equilibrado", label: "Equilibrado" },
                { value: "forte", label: "Forte" },
              ],
            },
          ],
        },
      ],
    },
  ],
};

// --- everything else the screens ask for ----------------------------------

/**
 * Production's shape: the direct upload is on. The chunked path is the local
 * one and has its own coverage in `upload.spec.ts`, which turns this flag off.
 */
export const READY: Readiness = {
  ready: true,
  reason: "ok",
  revision: "0011",
  direct_r2_upload: true,
  desktop_pairing: true,
};

/**
 * What a browser declares about itself: nothing. Every number is zero and every
 * list empty, which is the honest report rather than a gap in the fixture — a
 * page cannot measure the machine it runs on.
 */
export const WEB_CAPABILITIES: CapabilityReport = {
  schema_version: 1,
  client_type: "web",
  cpu_class: 0,
  memory_class_gib: 0,
  disk_class_gib: 0,
  accelerator: "unknown",
  vram_class_gib: 0,
  ffmpeg: false,
  encoders: [],
  models: [],
};

/** The policy's ordinary answer to a browser: the cloud, and why. */
export const CLOUD_DECISION: RouteDecision = {
  policy_version: 4,
  requested_route: "auto",
  selected_route: "cloud",
  local_supported: false,
  reasons: ["Nenhum acelerador compatível foi declarado por este cliente."],
};

export const QUEUED: ProcessResult = {
  job_id: "job-4c81f0",
  status: "queued",
  message: "Trabalho admitido.",
  execution_route: "cloud",
  execution_reasons: ["Nenhum acelerador compatível foi declarado por este cliente."],
};

/**
 * A person's own processing history.
 *
 * Three rows, because the three shapes the list has to draw are a finished job
 * with its media still there, one still running, and one whose media has aged
 * out — the last of which is the only row that grows a second line and an
 * action of its own.
 */
export const JOB_HISTORY: JobList = {
  jobs: [
    {
      job_id: "job-4c81f0",
      module_id: "hide_video_1",
      status: "completed",
      percent: 100,
      filename: "campanha-verao-v3.mp4",
      kind: "video",
      queued_at: "2026-09-05T14:02:00Z",
      started_at: "2026-09-05T14:02:11Z",
      completed_at: "2026-09-05T14:09:23Z",
      artifact_state: "available",
      expires_at: "2026-09-06T14:09:23Z",
      expired: false,
      error: null,
    },
    {
      job_id: "job-91ea08",
      module_id: "hide_video_2",
      status: "processing",
      percent: 42,
      filename: "reels-lancamento.mp4",
      kind: "video",
      queued_at: "2026-09-05T15:41:00Z",
      started_at: "2026-09-05T15:41:20Z",
      completed_at: null,
      artifact_state: "",
      expires_at: null,
      expired: false,
      error: null,
    },
    {
      job_id: "job-2b8d44",
      module_id: "hide_image_1",
      status: "completed",
      percent: 100,
      filename: "banner-produto.jpg",
      kind: "image",
      queued_at: "2026-09-03T09:15:00Z",
      started_at: "2026-09-03T09:15:04Z",
      completed_at: "2026-09-03T09:15:52Z",
      artifact_state: "expired",
      expires_at: "2026-09-04T09:15:52Z",
      expired: true,
      error: null,
    },
  ],
  counts: { total: 3, active: 1, this_month: 2 },
};

/** One job, with the answers it ran with, for the reprocess path. */
export const JOB_DETAIL: JobDetail = {
  ...JOB_HISTORY.jobs[0]!,
  config: { eps: 4 / 255, method: "pgd", compression_robust: true },
};

/**
 * Big enough that the tiny files these tests upload are a single part, so the
 * spec is about the phases the screen shows and not about a part scheduler that
 * `src/lib/upload.ts` owns.
 */
const PART_SIZE = 16 * 1024 * 1024;

export const MULTIPART_STARTED: MultipartView = {
  upload_id: "up-9f21",
  part_size: PART_SIZE,
  expected_parts: 1,
  completed_parts: [],
  state: "multipart_uploading",
};

export const MULTIPART_SIGNED: { parts: SignedPart[] } = {
  parts: [{ part_number: 1, url: `${BUCKET_PREFIX}/${MULTIPART_STARTED.upload_id}/1`, expires_in: 900 }],
};

/**
 * Completion assembles the object and nothing more — `media_info` is empty and
 * the state is `uploaded_unverified` — which is what sends the client into the
 * validation wait the upload screen exists to explain.
 */
export const MULTIPART_COMPLETED: MultipartCompletion = {
  upload_id: MULTIPART_STARTED.upload_id,
  state: "uploaded_unverified",
  size: 1024,
  media_info: {},
};

/** What a worker reports after opening the file. */
export const MULTIPART_AVAILABLE: MultipartView = {
  ...MULTIPART_STARTED,
  state: "available",
  media_info: { width: 1920, height: 1080, duration_sec: 12.5, fps: 30 },
};

export const RESUMABLE_STARTED: ResumableStart = {
  upload_id: "up-legacy-3",
  chunk_size: PART_SIZE,
  committed_offset: 0,
};

export const RESUMABLE_DONE: ResumableStatus = {
  upload_id: RESUMABLE_STARTED.upload_id,
  filename: "amostra.mp4",
  kind: "video",
  size: 1024,
  committed_offset: 1024,
  expected_size: 1024,
  state: "available",
  media_info: { width: 1280, height: 720, duration_sec: 8 },
};

/** A media task that is already over, so nothing has to poll for it. */
export const FINISHED_TASK: MediaTask = {
  task_id: "task-51",
  kind: "compress",
  state: "completed",
  result: { message: "Não havia ganho; o original foi mantido." },
};

/**
 * The poll's payload.
 *
 * Declared here rather than imported because `src/lib/progress.ts` writes the
 * shape inline at the call site, which is the right place for it and leaves
 * nothing to import.
 */
export interface StatusPayload {
  job_id: string;
  status: JobState;
  progress: {
    percent: number;
    stage: string;
    frame_current: number;
    frame_total: number;
    message: string;
  };
  error: string | null;
}

export function processing(jobId: string, percent: number, frame: number): StatusPayload {
  return {
    job_id: jobId,
    status: "processing",
    progress: {
      percent,
      stage: "Aplicando a proteção",
      frame_current: frame,
      frame_total: 300,
      message: "",
    },
    error: null,
  };
}

export function finished(jobId: string): StatusPayload {
  return {
    job_id: jobId,
    status: "completed",
    progress: { percent: 100, stage: "Concluído", frame_current: 300, frame_total: 300, message: "" },
    error: null,
  };
}

/**
 * A job that stopped badly.
 *
 * The reason rides on the status frame rather than only on the results, because
 * that is the one the job screen prefers — a failure has to be readable from
 * the last frame alone, since a failed job's `/api/results` is exactly the
 * request that may also be the thing that went wrong.
 */
export function failed(jobId: string, reason: string): StatusPayload {
  return {
    job_id: jobId,
    status: "failed",
    progress: { percent: 40, stage: "", frame_current: 120, frame_total: 300, message: "" },
    error: reason,
  };
}

export function jobResults(jobId: string, isImage: boolean): JobResults {
  return {
    job_id: jobId,
    status: "completed",
    results: { is_image: isImage },
    error: null,
  };
}

export const QUEUE: QueueStatus = {
  pending_jobs: 1,
  queued_jobs: 2,
  processing_jobs: 1,
  undispatched_jobs: 0,
  pools: [{ pool: "gpu", pending: 1, queued: 2, processing: 1 }],
  active: [
    {
      job_id: "job-4c81f0aa",
      module_id: "hide_video_1",
      pool: "gpu",
      worker_id: "worker-2",
      percent: 41,
      attempt: 1,
      started_at: "2026-08-25T11:02:00Z",
    },
  ],
  oldest_pending_at: "2026-08-25T11:00:00Z",
  workers: [{ worker_id: "worker-2", active_jobs: 1, lease_expires_at: "2026-08-25T11:10:00Z" }],
};

export const MODELS: ModelStatus = {
  releases: [
    {
      id: "rel-2026-08-01",
      release: "2026.08.01",
      status: "promoted",
      active: true,
      artifact_count: 6,
      total_size_bytes: 1_200_000_000,
      created_at: "2026-08-01T08:00:00Z",
      promoted_at: "2026-08-02T08:00:00Z",
    },
    {
      id: "rel-2026-07-04",
      release: "2026.07.04",
      status: "verified",
      active: false,
      artifact_count: 6,
      total_size_bytes: 1_180_000_000,
      created_at: "2026-07-04T08:00:00Z",
      promoted_at: null,
    },
  ],
  workers: [],
  events: [],
};

export const DESKTOP_GRANT: DesktopAuthorization = {
  code: "grant-7d0e2b",
  state: "state-echoed-back",
  callback_uri: "http://127.0.0.1:53127/callback",
  expires_in: 60,
};

/**
 * Media, for the two previews and nothing else.
 *
 * An SVG rather than a video: the comparison starts as a `<video>` and falls
 * back to an `<img>` when the source will not play, which is behaviour worth
 * covering, and a real MP4 in the repository would be a binary fixture nobody
 * can read a diff of.
 */
const PREVIEW_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="9" viewBox="0 0 16 9">' +
  '<rect width="16" height="9" fill="#1c212d"/></svg>';

// --- the harness ----------------------------------------------------------

/** One request the page made. */
export interface Call {
  method: string;
  /** Path and query, so a test can assert what travelled in the URL. */
  path: string;
  /** The decoded JSON body, or null for a request that carried none. */
  body: unknown;
}

export interface FakeApi {
  /** Answer a URL pattern with JSON. Declared later wins, so this overrides. */
  json(pattern: string, body: unknown, status?: number): Promise<void>;
  /** Answer with the API's error envelope: FastAPI's shape, which Go reproduces. */
  refuse(pattern: string, status: number, detail: unknown): Promise<void>;
  /** Answer successive calls from a list; the last entry repeats for ever. */
  sequence(pattern: string, bodies: unknown[]): Promise<void>;
  /** Every request the page made to the control plane or the bucket. */
  readonly calls: Call[];
  /** Those of them whose path contains `fragment`. */
  callsTo(fragment: string): Call[];
}

/**
 * The fixture. It installs the whole table above for every test whether or not
 * the test names it, and at teardown fails for any request nothing declared an
 * answer for.
 *
 * Automatic rather than opt-in because a screen that quietly renders half of
 * itself is the failure mode this suite exists to prevent, and a test that
 * forgot to ask for the fixtures would be exactly that. The second half keeps
 * them honest as the screens grow: a new endpoint arrives as a named failure
 * rather than as a missing panel nobody asserted on.
 */
export const test = strict.extend<{ api: FakeApi }>({
  api: [
    async ({ page }, use) => {
      const undeclared: string[] = [];
      const fake = await install(page, undeclared);
      await use(fake);
      expect(undeclared, "the page called endpoints this fixture does not describe").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };

async function install(page: Page, undeclared: string[]): Promise<FakeApi> {
  const calls: Call[] = [];

  page.on("request", (request) => {
    const { pathname, search } = new URL(request.url());
    if (!isFaked(pathname)) return;
    calls.push({ method: request.method(), path: pathname + search, body: decode(request.postData()) });
  });

  /**
   * The two stream transports are removed before any page script runs.
   *
   * `src/lib/progress.ts` tries server-sent events, then a WebSocket, then
   * polling. Route interception can answer a request but cannot hold a response
   * open, so an intercepted event stream would arrive complete and closed — and
   * a WebSocket has no server here at all. Both would fail *loudly*, in the
   * console, which this suite treats as a failure. Taking them away instead
   * makes the page take its own last rung, which is the one a test can drive
   * frame by frame, and exercises the demotion path on the way down.
   *
   * The cost is stated plainly: neither stream transport is covered here. They
   * need a server that can hold a connection open, which is an integration test
   * against a real control plane rather than anything this suite can be.
   */
  await page.addInitScript(() => {
    Object.defineProperty(window, "EventSource", { value: undefined, configurable: true });
    Object.defineProperty(window, "WebSocket", { value: undefined, configurable: true });
  });

  // Registered first so that everything below outranks it: Playwright tries the
  // most recently registered route first. A predicate rather than a glob,
  // because this one has to be exhaustive and a glob that quietly matches less
  // than intended would turn the guard off instead of failing.
  await page.route((url) => isControlPlane(url.pathname), (route) => {
    const { pathname } = new URL(route.request().url());
    undeclared.push(`${route.request().method()} ${pathname}`);
    return route.fulfill({
      status: 599,
      contentType: "application/json",
      body: JSON.stringify({ detail: `Nenhuma fixture descreve ${pathname}.` }),
    });
  });

  const reply = async (pattern: string, body: unknown, status = 200): Promise<void> => {
    await page.route(pattern, (route) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(body),
      }),
    );
  };

  await reply("**/health/live", { status: "ok" });
  await reply("**/health/ready", READY);

  await reply("**/api/auth/me", { user: OPERATOR });
  await reply("**/api/auth/login", { user: OPERATOR });
  await reply("**/api/auth/logout", { ok: true });

  await reply("**/api/config-schema", FORM);
  await reply("**/api/runtime/capabilities", WEB_CAPABILITIES);
  await reply("**/api/runtime/recommend", CLOUD_DECISION);
  await reply("**/api/process", QUEUED);

  // The trailing `*` is load-bearing: a glob is matched against the whole URL,
  // query string included, so `**/api/jobs` alone answers the first page and
  // lets `/api/jobs?offset=25` fall through to the catch-all. `*` does not
  // cross a slash, so this still does not swallow `/api/jobs/<id>`.
  await reply("**/api/jobs*", JOB_HISTORY);
  await reply("**/api/jobs/*", JOB_DETAIL);

  await reply("**/api/status/*", finished(QUEUED.job_id));
  await reply("**/api/results/*", jobResults(QUEUED.job_id, false));
  // Registered even though the init script above takes EventSource away, so a
  // change of heart about the transport does not silently become a 599.
  await reply("**/api/progress/*/events", {});

  await reply("**/api/compress/*", FINISHED_TASK);
  await reply("**/api/reference-face", { ...FINISHED_TASK, kind: "reference_face", result: { faces_detected: 1 } });
  await reply("**/api/media-tasks/*", FINISHED_TASK);
  await reply("**/api/export/*/rescale", { ...FINISHED_TASK, kind: "rescale", result: {} });

  // The status view first and `start` second, because `**/api/multipart/*`
  // matches `/api/multipart/start` too and the later declaration is the one
  // that answers.
  await reply("**/api/multipart/*", MULTIPART_AVAILABLE);
  await reply("**/api/multipart/start", MULTIPART_STARTED);
  await reply("**/api/multipart/*/parts/sign", MULTIPART_SIGNED);
  await reply("**/api/multipart/*/complete", MULTIPART_COMPLETED);

  await reply("**/api/uploads/*", RESUMABLE_DONE);
  await reply("**/api/uploads/start", RESUMABLE_STARTED);
  await reply("**/api/uploads/*/chunk*", { upload_id: RESUMABLE_STARTED.upload_id, committed_offset: 1024 });
  await reply("**/api/uploads/*/complete", RESUMABLE_DONE);

  /**
   * The accounts are state, not a constant.
   *
   * Every other fixture here can be a fixed body because the screen that reads
   * it never writes it. The operator panel does both: `act()` awaits the write
   * and then re-reads `/api/auth/users`, and every control in the table is
   * rendered from that answer. A grant handed out against a constant list is
   * therefore un-handed the moment the reload lands — the checkbox flips back,
   * and a test that clicks one is asserting on a state the panel is about to
   * throw away. That is not the fixture being lax; it is the fixture
   * contradicting the client, which is worse than answering nothing.
   *
   * So these four routes share a list and mutate it. What they reproduce of the
   * Go handlers is what the screen can observe: the effective grant an admin
   * always reports whatever is stored, the username order `List` returns rows
   * in, the 201 a create answers with, and a delete that removes the row rather
   * than returning it inactive. What they deliberately do not reproduce is
   * every refusal — a taken username, an unknown module id, an admin deleting
   * themselves — because those are the API's to enforce and Go tests them; a
   * test that wants one asks for it with `api.refuse`.
   */
  const accounts: User[] = [{ ...OPERATOR }, { ...ANALYST }];

  /**
   * What the API reports for one account, which is not always what is stored:
   * an admin's grants are complete however the row reads, so a panel that
   * showed the stored subset would be showing a state the server cannot.
   */
  const asPublic = (account: User): User => ({
    ...account,
    allowed_modules: account.role === "admin" ? [...EVERY_MODULE] : [...account.allowed_modules],
  });

  // `List` orders by normalised username, so a created account arrives in the
  // middle of the table rather than at the end of it — worth reproducing,
  // because a test asserting on row order would otherwise be told a lie.
  const listed = (): User[] =>
    [...accounts]
      .sort((a, b) => a.username.toLowerCase().localeCompare(b.username.toLowerCase()))
      .map(asPublic);

  const account = (path: string): User | undefined => {
    const id = decodeURIComponent(path.split("/")[4] ?? "");
    return accounts.find((candidate) => candidate.id === id);
  };

  const send = (route: Route, status: number, body: unknown): Promise<void> =>
    route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

  await page.route("**/api/auth/users", (route) => {
    if (route.request().method() !== "POST") return send(route, 200, { users: listed() });

    const input = decode(route.request().postData()) as {
      username: string;
      role: "admin" | "user";
      allowed_modules: ModuleId[];
    };
    const created: User = {
      // Not a UUID, because nothing else in this file is one either: the two
      // seeded ids are readable strings, and a realistic id here would only
      // suggest a fidelity the rest of the fixture does not have.
      id: `acct-${input.username}`,
      username: input.username,
      role: input.role,
      created_at: "2026-03-02T11:00:00Z",
      active: true,
      // A new account has no second factor: enrolling one is something only the
      // account itself can do.
      totp_enabled: false,
      allowed_modules: [...input.allowed_modules],
    };
    accounts.push(created);
    return send(route, 201, { user: asPublic(created) });
  });

  await page.route("**/api/auth/users/*", (route) => {
    const { pathname } = new URL(route.request().url());
    const target = account(pathname);
    if (target === undefined) return send(route, 404, { detail: "User not found" });
    // A soft delete on the server, which `List` then filters out — so from this
    // screen it is indistinguishable from the row being gone.
    accounts.splice(accounts.indexOf(target), 1);
    return send(route, 200, { ok: true });
  });

  await page.route("**/api/auth/users/*/modules", (route) => {
    const { pathname } = new URL(route.request().url());
    const target = account(pathname);
    if (target === undefined) return send(route, 404, { detail: "User not found" });

    const { allowed_modules: modules } = decode(route.request().postData()) as {
      allowed_modules: ModuleId[];
    };
    // Stored for an admin too, exactly as the handler does, even though the
    // answer reports the complete set regardless.
    target.allowed_modules = [...modules];
    return send(route, 200, { user: asPublic(target) });
  });
  await reply("**/api/admin/workers", QUEUE);
  await reply("**/api/admin/models", MODELS);
  await reply("**/api/admin/models/promote", { ok: true });
  await reply("**/api/admin/models/rollback", { ok: true });

  await reply("**/api/desktop/authorize", DESKTOP_GRANT);
  await reply("**/api/desktop/sessions", { sessions: [] });
  await reply("**/api/desktop/sessions/*", { ok: true });

  // Bytes rather than JSON: these three are `src` and `href` values, and a
  // browser that follows one wants media back.
  for (const pattern of ["**/api/stream/*", "**/api/video/original/*", "**/api/export/*"]) {
    await page.route(pattern, (route) =>
      route.fulfill({ status: 200, contentType: "image/svg+xml", body: PREVIEW_SVG }),
    );
  }

  /**
   * The bucket. The ETag is the interesting header: `src/lib/upload.ts` treats
   * its absence as a CORS misconfiguration and refuses the part, so a fixture
   * without one would fail the upload for a reason that has nothing to do with
   * the screen under test.
   */
  await page.route(`**${BUCKET_PREFIX}/**`, (route: Route) =>
    route.fulfill({ status: 200, headers: { ETag: '"part-one-etag"' }, body: "" }),
  );

  return {
    json: reply,
    async refuse(pattern, status, detail) {
      await reply(pattern, { detail }, status);
    },
    async sequence(pattern, bodies) {
      let index = 0;
      await page.route(pattern, (route) => {
        // The last entry repeats rather than running out: a poll asks for as
        // long as the screen is open, and a test should not have to guess how
        // many times that is.
        const body = bodies[Math.min(index, bodies.length - 1)];
        index += 1;
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(body),
        });
      });
    },
    calls,
    callsTo(fragment) {
      return calls.filter((call) => call.path.includes(fragment));
    },
  };
}

function decode(raw: string | null): unknown {
  if (raw === null || raw === "") return null;
  try {
    return JSON.parse(raw);
  } catch {
    // The one endpoint that takes bytes rather than JSON is the legacy chunk
    // append, and what matters about it is that it happened.
    return raw;
  }
}
