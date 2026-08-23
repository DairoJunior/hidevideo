# Next.js Workflow Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reversible Next.js frontend that completes the HideVideo media workflow through upload, protection strength, custom settings, execution route, processing recovery, and authorized downloads without changing model behavior.

**Architecture:** A new `frontend-next/` App Router application runs beside the unchanged `frontend/` legacy UI and consumes the existing FastAPI contracts. Pure workflow state, preset resolution, and role-aware copy are isolated from React; client components compose them into a dynamic five-stage workspace. Phase 1 is exercised locally on port 3000 against FastAPI on port 8000, while public activation remains behind an explicit security and health gate.

**Tech Stack:** Next.js 16.2.11 Active LTS, React 19.2.7, TypeScript 5.9.2, Vitest 3.2.4, Testing Library React 16.3.0, CSS Modules/global design tokens, existing FastAPI APIs and WebSocket progress.

**Spec:** `docs/superpowers/specs/2026-08-23-nextjs-frontend-migration-design.md`

## Global Constraints

- Do not modify model algorithms, weights, attack combinations, job persistence semantics, or server authorization.
- Keep `frontend/` operational and restorable throughout Phase 1.
- Create the verified external backup before scaffolding `frontend-next/`; never copy `.env`, credentials, media, databases, caches, dependencies, or model artifacts.
- Administrators may see technical names; common users must never receive model filenames, local paths, internal weights, library errors, or business-decision rules.
- FastAPI remains authoritative for authentication, roles, quotas, module access, execution policy, processing, results, and downloads.
- Every preset must resolve to an explicit versioned request configuration and pass backend validation.
- All interactive choices use semantic controls, visible focus, keyboard operation, WCAG AA contrast, 44 px targets, and reduced-motion support.
- Public production activation is forbidden on Next.js 16.2.11 because Next.js announced a critical security release for 2026-08-26. Activation requires the released patched version, a fresh dependency audit, and all Phase 1 gates passing again.
- Commit `frontend-next/package-lock.json`; all direct dependencies use exact versions.
- Existing unrelated working-tree changes must not be included in Phase 1 commits.

---

## File Map

### New application

- `frontend-next/package.json`: exact dependencies and scripts.
- `frontend-next/next.config.ts`: local API proxy and production-safe defaults.
- `frontend-next/tsconfig.json`, `frontend-next/vitest.config.ts`, `frontend-next/vitest.setup.ts`: compiler and tests.
- `frontend-next/app/layout.tsx`, `frontend-next/app/page.tsx`, `frontend-next/app/globals.css`: shell and design system entry.
- `frontend-next/components/ui/`: Button, Card, SegmentedChoice, ProgressRail, Disclosure, StatusMessage.
- `frontend-next/features/session/`: authenticated user bootstrap and role.
- `frontend-next/features/media-workflow/`: state machine, presets, vocabulary, stage components, sticky summary.
- `frontend-next/features/jobs/`: job submission, WebSocket/polling recovery, results, downloads.
- `frontend-next/lib/api/`: typed fetch client and response/error contracts.
- `frontend-next/lib/storage/`: non-secret draft persistence.

### Existing integration

- `scripts/backup_legacy_frontend.py`: deterministic backup and manifest generator.
- `tests/test_legacy_frontend_backup.py`: backup exclusions and integrity.
- `compose.next-local.yml`: optional local Next.js service layered on `compose.local.yml`.
- `.env.example`: documented non-secret frontend URLs only.
- `docs/frontend-next-runbook.md`: run, verify, restore, and activation gates.

---

### Task 1: Verified legacy frontend backup

**Files:**
- Create: `scripts/backup_legacy_frontend.py`
- Create: `tests/test_legacy_frontend_backup.py`
- Create outside repository during execution: `/Users/dairojunior/Projetos Dev Dairo/adversarial-video-tool-front-legacy-2026-08-23/`

**Interfaces:**
- Consumes: repository `frontend/` and `git rev-parse HEAD`.
- Produces: `create_backup(source: Path, destination: Path, commit: str) -> Path`, returning the manifest path.

- [ ] **Step 1: Write the failing integrity test**

```python
import hashlib
import tempfile
import unittest
from pathlib import Path

from scripts.backup_legacy_frontend import create_backup


class LegacyFrontendBackupTests(unittest.TestCase):
    def test_backup_contains_only_frontend_and_verifiable_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "frontend"
            source.mkdir()
            (source / "index.html").write_text("hidevideo", encoding="utf-8")
            (source / ".env").write_text("SECRET=value", encoding="utf-8")
            manifest = create_backup(source, root / "backup", "abc123")
            copied = root / "backup" / "frontend" / "index.html"
            self.assertEqual(copied.read_text(encoding="utf-8"), "hidevideo")
            self.assertFalse((root / "backup" / "frontend" / ".env").exists())
            digest = hashlib.sha256(b"hidevideo").hexdigest()
            text = manifest.read_text(encoding="utf-8")
            self.assertIn("commit=abc123", text)
            self.assertIn(f"{digest}  frontend/index.html", text)
```

- [ ] **Step 2: Run the test to verify RED**

Run: `python -m unittest tests.test_legacy_frontend_backup -v`  
Expected: import failure because `scripts.backup_legacy_frontend` does not exist.

- [ ] **Step 3: Implement deterministic backup creation**

```python
EXCLUDED_NAMES = {".env", "node_modules", ".next", "__pycache__"}

def create_backup(source: Path, destination: Path, commit: str) -> Path:
    target = destination / "frontend"
    if destination.exists():
        raise FileExistsError(f"backup_destination_exists:{destination}")
    for item in sorted(source.rglob("*")):
        relative = item.relative_to(source)
        if any(part in EXCLUDED_NAMES or part.startswith(".env") for part in relative.parts):
            continue
        if item.is_file():
            output = target / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, output)
    lines = ["HideVideo legacy frontend backup", f"commit={commit}"]
    for item in sorted(target.rglob("*")):
        if item.is_file():
            digest = hashlib.sha256(item.read_bytes()).hexdigest()
            lines.append(f"{digest}  frontend/{item.relative_to(target)}")
    manifest = destination / "BACKUP-MANIFEST.txt"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest
```

Add an argparse `main()` accepting `--source`, `--destination`, and `--commit`; do not overwrite an existing destination.

- [ ] **Step 4: Run test and create the real backup**

Run: `python -m unittest tests.test_legacy_frontend_backup -v`  
Expected: PASS.

Run:

```bash
python scripts/backup_legacy_frontend.py \
  --source frontend \
  --destination "/Users/dairojunior/Projetos Dev Dairo/adversarial-video-tool-front-legacy-2026-08-23" \
  --commit "$(git rev-parse HEAD)"
```

Expected: manifest and copied `frontend/`; no `.env`, media, database, cache, dependency, or model file.

- [ ] **Step 5: Verify the external backup independently**

Run a read-only verifier that recalculates every SHA-256 entry and compares the file count with the manifest. Expected: every entry matches and the current `frontend/` remains unchanged.

- [ ] **Step 6: Commit only the backup utility and test**

```bash
git add scripts/backup_legacy_frontend.py tests/test_legacy_frontend_backup.py
git commit -m "chore: add verified legacy frontend backup"
```

---

### Task 2: Next.js foundation and security baseline

**Files:**
- Create: `frontend-next/package.json`
- Create: `frontend-next/package-lock.json`
- Create: `frontend-next/next.config.ts`
- Create: `frontend-next/app/fonts.ts`
- Create: `frontend-next/tsconfig.json`
- Create: `frontend-next/vitest.config.ts`
- Create: `frontend-next/vitest.setup.ts`
- Create: `frontend-next/app/layout.tsx`
- Create: `frontend-next/app/page.tsx`
- Create: `frontend-next/app/globals.css`
- Create: `frontend-next/app/page.test.tsx`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: FastAPI at `HIDEVIDEO_API_ORIGIN`, default `http://127.0.0.1:8000` server-side and `/api` browser-side.
- Produces: `npm run dev`, `npm run build`, `npm test`, and a rendered authenticated-workspace placeholder.

- [ ] **Step 1: Create exact dependency manifest and install lock**

Use these exact runtime dependencies:

```json
{
  "next": "16.2.11",
  "react": "19.2.7",
  "react-dom": "19.2.7"
}
```

Use these exact development dependencies:

```json
{
  "@testing-library/jest-dom": "6.6.4",
  "@testing-library/react": "16.3.0",
  "@types/node": "24.3.0",
  "@types/react": "19.1.10",
  "@types/react-dom": "19.1.7",
  "jsdom": "26.1.0",
  "typescript": "5.9.2",
  "vitest": "3.2.4"
}
```

Scripts: `dev`, `build`, `start`, `typecheck`, and `test`. Install with `npm install --ignore-scripts`, inspect the lock for unexpected install hooks, then run `npm audit --omit=dev`. Do not expose this version publicly.

- [ ] **Step 2: Write the failing shell test**

```tsx
import { render, screen } from "@testing-library/react";
import Page from "./page";

it("renders the five-stage HideVideo workspace", () => {
  render(<Page />);
  expect(screen.getByRole("main", { name: "Configurar proteção" })).toBeInTheDocument();
  expect(screen.getByText("Mídia")).toBeInTheDocument();
  expect(screen.getByText("Força")).toBeInTheDocument();
  expect(screen.getByText("Ajustes")).toBeInTheDocument();
});
```

- [ ] **Step 3: Run RED**

Run: `cd frontend-next && npm test -- app/page.test.tsx`  
Expected: FAIL until layout and page exist.

- [ ] **Step 4: Implement the minimal App Router shell**

`layout.tsx` sets Portuguese metadata and imports `globals.css`. `page.tsx` renders a semantic `main` with the five-stage rail and an explicit development-only legacy link. `next.config.ts` sets `poweredByHeader: false`, strict React mode, and a rewrite from `/api/:path*` to `${HIDEVIDEO_API_ORIGIN}/api/:path*`.

- [ ] **Step 5: Add safe global defaults**

Define the approved design tokens, `color-scheme: dark`, focus ring, reduced-motion override, and responsive container. Package Manrope, Inter and IBM Plex Mono through `next/font/google` in `app/fonts.ts` (`display: "swap"`, Latin subset), so the generated application serves them locally and never contacts a font CDN at runtime.

- [ ] **Step 6: Verify foundation**

Run:

```bash
cd frontend-next
npm test -- app/page.test.tsx
npm run typecheck
npm run build
```

Expected: all PASS. Confirm build output contains no secret or server filesystem path.

- [ ] **Step 7: Commit foundation**

```bash
git add frontend-next .gitignore
git commit -m "feat(frontend): scaffold secure Next.js workspace"
```

---

### Task 3: Design primitives and animated protection rail

**Files:**
- Create: `frontend-next/components/ui/Button.tsx`
- Create: `frontend-next/components/ui/Card.tsx`
- Create: `frontend-next/components/ui/SegmentedChoice.tsx`
- Create: `frontend-next/components/ui/Disclosure.tsx`
- Create: `frontend-next/components/ui/StatusMessage.tsx`
- Create: `frontend-next/components/ui/ProtectionRail.tsx`
- Create: `frontend-next/components/ui/ui.module.css`
- Create: `frontend-next/components/ui/ProtectionRail.test.tsx`

**Interfaces:**
- Consumes: design tokens in `app/globals.css`.
- Produces: accessible primitives and `ProtectionRail({ current, states })` for five workflow stages.

- [ ] **Step 1: Write keyboard and reduced-motion tests**

```tsx
it("marks the current stage and keeps every stage named", () => {
  render(<ProtectionRail current="strength" states={{ media: "complete", strength: "active" }} />);
  expect(screen.getByText("Força")).toHaveAttribute("aria-current", "step");
  expect(screen.getByText("Mídia")).toHaveAccessibleName(/concluída/i);
});
```

Add a SegmentedChoice test that tabs to each real button and changes `aria-pressed` on Enter.

- [ ] **Step 2: Run RED**

Run: `cd frontend-next && npm test -- components/ui`  
Expected: FAIL because primitives do not exist.

- [ ] **Step 3: Implement semantic primitives**

Use `<button>`, `<fieldset>`, `<legend>`, `<details>`, `<ol>`, and `aria-current`; never use clickable `div`s. `ProtectionRail` animates only transforms and opacity and becomes static under `prefers-reduced-motion`.

- [ ] **Step 4: Apply the visual system**

Use Void, Graphite, Slate, Signal Aqua, Shield Violet, Amber, and Coral tokens. Keep the rail as the one signature element; other components use restrained motion and moderate radii.

- [ ] **Step 5: Verify and commit**

Run: `cd frontend-next && npm test -- components/ui && npm run typecheck`  
Expected: PASS.

```bash
git add frontend-next/components frontend-next/app/globals.css
git commit -m "feat(frontend): add accessible HideVideo design primitives"
```

---

### Task 4: Typed API client, session, and role-safe errors

**Files:**
- Create: `frontend-next/lib/api/contracts.ts`
- Create: `frontend-next/lib/api/client.ts`
- Create: `frontend-next/lib/api/client.test.ts`
- Create: `frontend-next/features/session/SessionProvider.tsx`
- Create: `frontend-next/features/session/useSession.ts`
- Create: `frontend-next/features/session/SessionProvider.test.tsx`

**Interfaces:**
- Produces: `apiRequest<T>(path, init)`, `ApiError { code, message, action?, field? }`, `SessionUser { id, email, role, allowedModules }`, and `useSession()`.
- Consumes: existing `/api/auth/me` response and same-origin cookies.

- [ ] **Step 1: Write failing error-normalization tests**

```ts
it("normalizes structured and string FastAPI errors", async () => {
  mockFetch(422, { detail: { code: "invalid_media", message: "Arquivo inválido.", action: "Escolha outro arquivo." } });
  await expect(apiRequest("/api/process", { method: "POST" })).rejects.toMatchObject({
    code: "invalid_media",
    message: "Arquivo inválido.",
    action: "Escolha outro arquivo."
  });
});

it("never renders object Object for an unknown error", async () => {
  mockFetch(500, { detail: { unexpected: true } });
  await expect(apiRequest("/api/process")).rejects.toMatchObject({ message: "Não foi possível concluir a solicitação." });
});
```

- [ ] **Step 2: Run RED**

Run: `cd frontend-next && npm test -- lib/api features/session`.

- [ ] **Step 3: Implement client and session provider**

`apiRequest` always sends `credentials: "include"`, parses JSON only when content type is JSON, accepts `AbortSignal`, and converts non-2xx responses into `ApiError`. `SessionProvider` calls `/api/auth/me`, exposes `loading/authenticated/anonymous`, and never invents admin status client-side.

- [ ] **Step 4: Verify role behavior**

Test that an admin response exposes `role: "admin"`; a common user cannot change the role through local draft state; 401 switches to anonymous without deleting persisted job IDs.

- [ ] **Step 5: Commit**

```bash
git add frontend-next/lib/api frontend-next/features/session
git commit -m "feat(frontend): add typed FastAPI session client"
```

---

### Task 5: Workflow reducer, versioned strengths, and role-aware vocabulary

**Files:**
- Create: `frontend-next/features/media-workflow/types.ts`
- Create: `frontend-next/features/media-workflow/workflowReducer.ts`
- Create: `frontend-next/features/media-workflow/presets.ts`
- Create: `frontend-next/features/media-workflow/vocabulary.ts`
- Create: `frontend-next/features/media-workflow/workflowReducer.test.ts`
- Create: `frontend-next/features/media-workflow/presets.test.ts`
- Create: `tests/test_next_preset_contract.py`

**Interfaces:**
- Produces: `WorkflowState`, `workflowReducer`, `resolvePreset(mediaKind, strength)`, `labelFor(key, role)`, and `buildProcessRequest(state, uploadId)`.
- Consumes: backend `ProcessRequest` allowed fields and runtime recommendation module IDs.

- [ ] **Step 1: Write reducer transition tests**

```ts
it("moves from media to strength without losing uploaded files", () => {
  const selected = workflowReducer(initialState, { type: "selectMedia", media: "video" });
  const uploaded = workflowReducer(selected, { type: "uploadCompleted", upload: fakeUpload });
  const strengthened = workflowReducer(uploaded, { type: "selectStrength", strength: "reinforced" });
  expect(strengthened.uploads).toEqual([fakeUpload]);
  expect(strengthened.stage).toBe("settings");
});

it("marks a preset customized and can restore the exact version", () => {
  const customized = workflowReducer(reinforcedState, { type: "setField", key: "metadata_clean", value: false });
  expect(customized.customized).toBe(true);
  expect(workflowReducer(customized, { type: "restorePreset" }).customized).toBe(false);
});
```

- [ ] **Step 2: Write role vocabulary tests**

```ts
expect(labelFor("lsb_mode", "user")).toBe("Proteção estatística");
expect(labelFor("lsb_mode", "admin")).toBe("LSB cloak/embed");
expect(JSON.stringify(userVisibleCatalog)).not.toMatch(/YOLO|CLIP|EOT|JPEG diferenciável|embedding/i);
```

- [ ] **Step 3: Write backend contract test**

The Python test loads a committed JSON fixture generated by `resolvePreset`, instantiates `ProcessRequest`, asserts acceptance, and asserts no arbitrary model path/name field exists. Cover Essential, Reinforced, Advanced, and Maximum for video and image.

- [ ] **Step 4: Run RED**

Run:

```bash
cd frontend-next && npm test -- features/media-workflow
cd .. && python -m unittest tests.test_next_preset_contract -v
```

- [ ] **Step 5: Implement explicit preset version 1**

Define `PRESET_VERSION = 1`. Each strength maps to a concrete existing module and allowed request fields. The common UI never accepts arbitrary model names. `buildProcessRequest` serializes only the allowlisted fields for the resolved module.

- [ ] **Step 6: Verify and commit**

```bash
git add frontend-next/features/media-workflow tests/test_next_preset_contract.py
git commit -m "feat(frontend): add versioned protection strengths"
```

---

### Task 6: Media-first upload workspace

**Files:**
- Create: `frontend-next/features/media-workflow/MediaStep.tsx`
- Create: `frontend-next/features/media-workflow/UploadQueue.tsx`
- Create: `frontend-next/features/media-workflow/MediaStep.module.css`
- Create: `frontend-next/features/media-workflow/MediaStep.test.tsx`
- Create: `frontend-next/features/media-workflow/uploadAdapter.ts`
- Create: `frontend-next/features/media-workflow/uploadAdapter.test.ts`

**Interfaces:**
- Consumes: existing upload, multipart upload, validation, and delete endpoints through `apiRequest`.
- Produces: catalogued `UploadItem { uploadId, name, mediaKind, size, status, error? }` events to the reducer.

- [ ] **Step 1: Write media-choice and queue tests**

```tsx
it("asks for media type before revealing the matching file input", async () => {
  render(<MediaStep state={initialState} dispatch={dispatch} />);
  expect(screen.queryByLabelText(/selecionar arquivos/i)).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Vídeo" }));
  expect(screen.getByLabelText(/selecionar vídeos/i)).toHaveAttribute("accept", expect.stringContaining("video/"));
});

it("keeps valid files when one file fails validation", async () => {
  renderQueueWith([validUpload, failedUpload]);
  expect(screen.getByText(validUpload.name)).toBeVisible();
  expect(screen.getByRole("button", { name: `Corrigir ${failedUpload.name}` })).toBeVisible();
});
```

- [ ] **Step 2: Run RED**

Run: `cd frontend-next && npm test -- MediaStep uploadAdapter`.

- [ ] **Step 3: Implement streamed/multipart adapter**

Port behavior, not source text, from `frontend/js/upload.js` and `frontend/js/multipart-upload.js`. Keep files in browser `File` objects and upload streams/chunks; never convert complete media to base64 or keep server media bytes in application state.

- [ ] **Step 4: Implement responsive MediaStep**

Video and Image are semantic buttons. The drop area changes copy and MIME acceptance after selection. The compact queue supports remove/retry per file and announces validation failures.

- [ ] **Step 5: Verify and commit**

Run: `cd frontend-next && npm test -- MediaStep uploadAdapter && npm run typecheck`.

```bash
git add frontend-next/features/media-workflow
git commit -m "feat(frontend): add media-first upload workspace"
```

---

### Task 7: Strength, progressive settings, and custom configuration

**Files:**
- Create: `frontend-next/features/media-workflow/StrengthStep.tsx`
- Create: `frontend-next/features/media-workflow/SettingsStep.tsx`
- Create: `frontend-next/features/media-workflow/settingsCatalog.tsx`
- Create: `frontend-next/features/media-workflow/StrengthStep.test.tsx`
- Create: `frontend-next/features/media-workflow/SettingsStep.test.tsx`
- Create: `frontend-next/features/media-workflow/steps.module.css`

**Interfaces:**
- Consumes: `resolvePreset`, `labelFor`, `WorkflowState`, and authorized session role.
- Produces: strength selection, customized allowlisted fields, restored preset, and user/admin presentations.

- [ ] **Step 1: Write progressive disclosure tests**

```tsx
it("selects Reforçada and keeps advanced settings collapsed", async () => {
  render(<StrengthStep state={videoState} dispatch={dispatch} />);
  await user.click(screen.getByRole("button", { name: /Reforçada/i }));
  expect(dispatch).toHaveBeenCalledWith({ type: "selectStrength", strength: "reinforced" });
});

it("reveals functional labels to users and technical labels to admins", () => {
  const { rerender } = render(<SettingsStep role="user" state={state} dispatch={dispatch} />);
  expect(screen.getByText("Resistência à compactação")).toBeVisible();
  expect(screen.queryByText(/EOT/i)).not.toBeInTheDocument();
  rerender(<SettingsStep role="admin" state={state} dispatch={dispatch} />);
  expect(screen.getByText(/EOT\/JPEG diferenciável/i)).toBeVisible();
});
```

- [ ] **Step 2: Run RED**

Run: `cd frontend-next && npm test -- StrengthStep SettingsStep`.

- [ ] **Step 3: Implement strength cards**

Cards show name, outcome, relative time, compatible media, and recommended state. The selection transitions the rail and recalculates the preset summary; it does not submit a job.

- [ ] **Step 4: Implement functional settings groups**

Use Disclosure groups for image/signature, recompression, text/visual elements, audio, privacy/metadata, and performance. Render only fields in `settingsCatalog` for the resolved module. Common-user copy contains outcomes only; admin copy may include technical details.

- [ ] **Step 5: Verify and commit**

```bash
cd frontend-next
npm test -- StrengthStep SettingsStep
npm run typecheck
```

```bash
git add frontend-next/features/media-workflow
git commit -m "feat(frontend): add strength and custom protection settings"
```

---

### Task 8: Execution destination and persistent summary

**Files:**
- Create: `frontend-next/features/media-workflow/ExecutionStep.tsx`
- Create: `frontend-next/features/media-workflow/WorkflowSummary.tsx`
- Create: `frontend-next/features/media-workflow/estimate.ts`
- Create: `frontend-next/features/media-workflow/ExecutionStep.test.tsx`
- Create: `frontend-next/features/media-workflow/WorkflowSummary.test.tsx`
- Create: `frontend-next/features/media-workflow/summary.module.css`

**Interfaces:**
- Consumes: `/api/runtime/recommend`, workflow state, upload metadata, preset, and quota summary if supplied by backend.
- Produces: `executionRoute`, `EstimateRange { minSeconds, maxSeconds, confidence }`, and the state-dependent primary action.

- [ ] **Step 1: Write route and summary tests**

```tsx
it("explains why local is disabled and leaves cloud selectable", () => {
  render(<ExecutionStep decision={{ local_supported: false, reasons: ["Acelerador compatível não detectado."] }} />);
  expect(screen.getByRole("button", { name: /Este computador/i })).toBeDisabled();
  expect(screen.getByText("Acelerador compatível não detectado.")).toBeVisible();
  expect(screen.getByRole("button", { name: /Nuvem/i })).toBeEnabled();
});

it("changes its action from Processar to Baixar resultados", () => {
  const { rerender } = render(<WorkflowSummary state={readyState} />);
  expect(screen.getByRole("button", { name: "Processar" })).toBeEnabled();
  rerender(<WorkflowSummary state={completedState} />);
  expect(screen.getByRole("button", { name: "Baixar resultados" })).toBeEnabled();
});
```

- [ ] **Step 2: Run RED**

Run: `cd frontend-next && npm test -- ExecutionStep WorkflowSummary`.

- [ ] **Step 3: Implement runtime recommendation**

Port the contract from `frontend/js/execution-routing.js` into typed code. Refresh after module, strength, or requested route changes. Preserve server reasons verbatim only when already role-safe.

- [ ] **Step 4: Implement estimate and persistent summary**

Estimate returns a range, never a false exact time. Desktop summary is sticky right rail; below 900 px it becomes a bottom sheet with an always-visible action and no content overlap.

- [ ] **Step 5: Verify and commit**

```bash
git add frontend-next/features/media-workflow
git commit -m "feat(frontend): add execution choice and sticky summary"
```

---

### Task 9: Job submission, recovery, progress, and downloads

**Files:**
- Create: `frontend-next/features/jobs/jobClient.ts`
- Create: `frontend-next/features/jobs/jobTracker.ts`
- Create: `frontend-next/features/jobs/useJobTracker.ts`
- Create: `frontend-next/features/jobs/ProcessingWorkspace.tsx`
- Create: `frontend-next/features/jobs/ResultsList.tsx`
- Create: `frontend-next/features/jobs/jobTracker.test.ts`
- Create: `frontend-next/features/jobs/ProcessingWorkspace.test.tsx`
- Create: `frontend-next/lib/storage/jobDrafts.ts`
- Create: `frontend-next/lib/storage/jobDrafts.test.ts`

**Interfaces:**
- Consumes: `/api/process`, progress WebSocket, `/api/results/{jobId}`, `/api/export/{jobId}`, and authenticated session.
- Produces: normalized `TrackedJob` states and authorized download links; persists only job IDs and non-secret display metadata.

- [ ] **Step 1: Write WebSocket fallback and restore tests**

```ts
it("falls back to bounded polling when the progress socket closes", async () => {
  const tracker = createJobTracker({ socket: closingSocket, fetchResult, timers: fakeTimers });
  tracker.start("job-1");
  closingSocket.close();
  await fakeTimers.advanceByAsync(2000);
  expect(fetchResult).toHaveBeenCalledWith("job-1");
});

it("restores job IDs after reload without storing tokens", () => {
  saveJobDraft({ jobId: "job-1", name: "ad.mp4", status: "processing" });
  expect(JSON.stringify(storage)).not.toMatch(/token|cookie|authorization/i);
  expect(loadJobDrafts()).toEqual([{ jobId: "job-1", name: "ad.mp4", status: "processing" }]);
});
```

- [ ] **Step 2: Write progress vocabulary tests**

Verify user stages are `Preparando`, `Aplicando proteção`, `Finalizando`, and `Pronto`; admin diagnostics may display the technical stage separately. Verify percentages never decrease and indeterminate stages do not fabricate a number.

- [ ] **Step 3: Run RED**

Run: `cd frontend-next && npm test -- features/jobs lib/storage`.

- [ ] **Step 4: Implement job client and tracker**

Submit one explicit request per upload. Track WebSocket first, then polling with 2s, 3s, 5s, 8s, and 13s bounded intervals. Stop on completed, failed, blocked, interrupted, 401, or component disposal.

- [ ] **Step 5: Implement processing workspace and downloads**

Render one row per file. A completed file immediately receives a real anchor to `/api/export/{jobId}`; failed rows show normalized action. Batch download appears only when every expected result is valid and the backend exposes an authorized batch endpoint; Phase 1 otherwise keeps individual downloads.

- [ ] **Step 6: Verify and commit**

```bash
cd frontend-next
npm test -- features/jobs lib/storage
npm run typecheck
```

```bash
git add frontend-next/features/jobs frontend-next/lib/storage
git commit -m "feat(frontend): recover jobs and authorized downloads"
```

---

### Task 10: Compose the complete dynamic workspace

**Files:**
- Create: `frontend-next/features/media-workflow/MediaWorkflow.tsx`
- Create: `frontend-next/features/media-workflow/MediaWorkflow.test.tsx`
- Create: `frontend-next/features/media-workflow/workspace.module.css`
- Modify: `frontend-next/app/page.tsx`
- Modify: `frontend-next/app/page.test.tsx`

**Interfaces:**
- Consumes: SessionProvider, workflow reducer, all stage components, WorkflowSummary, and ProcessingWorkspace.
- Produces: complete Phase 1 page from media selection through result download.

- [ ] **Step 1: Write the end-to-end component test**

Mock FastAPI boundaries and exercise:

```tsx
await user.click(screen.getByRole("button", { name: "Vídeo" }));
await uploadVideo("sample.mp4");
await user.click(screen.getByRole("button", { name: /Reforçada/i }));
await user.click(screen.getByRole("button", { name: "Processar" }));
emitProgress({ status: "completed", progress: 100, job_id: "job-1" });
expect(await screen.findByRole("link", { name: /Baixar sample.mp4/i })).toHaveAttribute("href", "/api/export/job-1");
```

Repeat with an image and verify technical names remain absent for a common user.

- [ ] **Step 2: Run RED**

Run: `cd frontend-next && npm test -- MediaWorkflow app/page.test.tsx`.

- [ ] **Step 3: Compose reducer-driven workspace**

Only the current and completed stages are expanded. Previous stages remain editable. Changing a dependency marks downstream decisions stale and asks for confirmation only when jobs have already been submitted.

- [ ] **Step 4: Add responsive layout and state transitions**

Use two columns above 1100 px, one column with bottom summary below 900 px, and compact rail below 640 px. All transitions respect reduced motion.

- [ ] **Step 5: Verify and commit**

```bash
cd frontend-next
npm test
npm run typecheck
npm run build
```

```bash
git add frontend-next/app frontend-next/features/media-workflow
git commit -m "feat(frontend): complete dynamic protection workflow"
```

---

### Task 11: Local integration and reversible fallback

**Files:**
- Create: `compose.next-local.yml`
- Create: `frontend-next/Dockerfile`
- Create: `tests/test_next_local_compose.py`
- Modify: `frontend-next/next.config.ts`
- Modify: `.env.example`
- Create: `docs/frontend-next-runbook.md`

**Interfaces:**
- Consumes: local FastAPI at `local-web:8000`, browser port `127.0.0.1:3000`, existing local database/object/model volumes.
- Produces: optional Next service with healthcheck; legacy port 8000 remains usable.

- [ ] **Step 1: Write failing compose contract test**

```python
def test_next_overlay_keeps_legacy_and_adds_healthchecked_frontend(self):
    config = json.loads(Path("compose.next-local.yml").read_text())
    frontend = config["services"]["next-frontend"]
    self.assertEqual(frontend["ports"], ["127.0.0.1:3000:3000"])
    self.assertIn("healthcheck", frontend)
    self.assertEqual(frontend["environment"]["HIDEVIDEO_API_ORIGIN"], "http://local-web:8000")
    self.assertNotIn("local-web", config.get("services", {}))
```

- [ ] **Step 2: Run RED**

Run: `python -m unittest tests.test_next_local_compose -v`.

- [ ] **Step 3: Implement multi-stage frontend image and overlay**

Use `node:22-alpine` for dependency/build stages, Next standalone output for runtime, non-root runtime user, read-only root filesystem compatibility, and a `/` healthcheck. Write `compose.next-local.yml` in JSON-compatible Compose syntax, matching the repository's current `compose.local.yml`, so the contract test needs no additional YAML dependency. The overlay only adds `next-frontend`; it does not redefine or mutate backend volumes.

- [ ] **Step 4: Document run and restore commands**

Run new frontend:

```bash
docker compose -f compose.local.yml -f compose.next-local.yml up -d --build
```

Restore legacy only:

```bash
docker compose -f compose.local.yml -f compose.next-local.yml stop next-frontend
open http://127.0.0.1:8000
```

Document backup verification, health endpoints, log commands without secrets, and why port 8000 remains the fallback.

- [ ] **Step 5: Verify local integration**

Run:

```bash
python -m unittest tests.test_next_local_compose -v
docker compose -f compose.local.yml -f compose.next-local.yml config -q
curl -fsS http://127.0.0.1:3000/
curl -fsS http://127.0.0.1:8000/api/health
```

Expected: both frontends respond; backend jobs remain independent of either browser tab.

- [ ] **Step 6: Commit**

```bash
git add compose.next-local.yml frontend-next/Dockerfile frontend-next/next.config.ts tests/test_next_local_compose.py .env.example docs/frontend-next-runbook.md
git commit -m "feat(frontend): add reversible local Next.js runtime"
```

---

### Task 12: Phase 1 acceptance and security gate

**Files:**
- Create: `tests/test_next_frontend_security.py`
- Create: `docs/reports/2026-08-23-nextjs-phase-1-acceptance.md`
- Modify only if a verified defect is found: Phase 1 files above.

**Interfaces:**
- Consumes: built Next app, running local FastAPI, common-user and admin sessions, one small video, one image.
- Produces: acceptance evidence and an explicit `local_ready` or `blocked` result; never claims public readiness on unpatched Next 16.2.11.

- [ ] **Step 1: Add static security assertions**

```python
def test_common_copy_does_not_expose_internal_names(self):
    user_catalog = Path("frontend-next/features/media-workflow/vocabulary.ts").read_text()
    user_section = user_catalog.split("admin:", 1)[0]
    for forbidden in ("yolov8", "ViT-B/32", "model_weights", "lambda_yolo"):
        self.assertNotIn(forbidden, user_section)

def test_browser_bundle_has_no_secret_environment_names(self):
    for path in Path("frontend-next/.next/static").rglob("*.js"):
        text = path.read_text(errors="ignore")
        self.assertNotIn("AUTH_SECRET_KEY", text)
        self.assertNotIn("R2_SECRET_ACCESS_KEY", text)
```

- [ ] **Step 2: Run all automated gates**

```bash
python -m unittest tests.test_legacy_frontend_backup tests.test_next_preset_contract tests.test_next_local_compose tests.test_next_frontend_security -v
cd frontend-next
npm test
npm run typecheck
npm run build
npm audit --omit=dev
cd ..
python -m unittest discover -s tests -p 'test_*.py'
git diff --check
```

Record environment-only failures separately; do not waive a regression caused by Phase 1.

- [ ] **Step 3: Perform browser acceptance**

For common user and admin, capture desktop and mobile screenshots of Media, Strength, Settings, Execution, Processing, and Results. Verify keyboard-only use, visible focus, reduced motion, normalized errors, role vocabulary, reload recovery, and download after session renewal.

- [ ] **Step 4: Process real small media locally**

Use one test video and one test image outside Git. Confirm upload, a Reinforced preset, processing, server-side completion, decodable result, preserved audio when input has audio, authorized download, and recovery after page reload.

- [ ] **Step 5: Write the acceptance report**

The report lists exact versions, commit, test counts, screenshots, media validation, known limitations, fallback verification, and status. On Next 16.2.11 the status must be `local_ready_public_activation_blocked_pending_2026_08_26_security_patch`.

- [ ] **Step 6: Upgrade before public activation**

After the official 2026-08-26 security release, replace Next 16.2.11 with the patched Active LTS version published by Next.js, regenerate `package-lock.json`, rerun every Task 12 gate, and require `npm audit --omit=dev` to report no known runtime vulnerability. Only then may the web route move from legacy to Next.js.

- [ ] **Step 7: Commit acceptance evidence**

```bash
git add tests/test_next_frontend_security.py docs/reports/2026-08-23-nextjs-phase-1-acceptance.md frontend-next/package.json frontend-next/package-lock.json
git commit -m "test(frontend): verify Next.js phase one acceptance"
```

---

## Phase 1 Definition of Done

- External legacy backup exists and every manifest hash verifies.
- Legacy UI remains operational at port 8000.
- Next.js workspace operates locally at port 3000 against the same FastAPI backend.
- Video/Image, four strengths, progressive custom settings, execution destination, sticky summary, progress recovery, and individual downloads function end to end.
- Common users see no internal model or rule names; administrators retain technical presentation.
- Reload and session renewal do not lose active/completed job recovery.
- All Phase 1 tests, type checks, builds, security assertions, and real-media checks pass.
- Public activation remains blocked until the announced Next.js critical security patch is installed and all gates are rerun.
