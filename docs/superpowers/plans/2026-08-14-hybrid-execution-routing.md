# Hybrid Execution Routing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every HideVideo job an explainable Automatic, This Computer, or Cloud route while keeping unsupported work away from weak local machines.

**Architecture:** A privacy-preserving capability reporter measures only coarse CPU, memory, disk, accelerator, FFmpeg and model availability. A versioned policy recommends local or cloud per module and media facts. FastAPI enforces the selected route; the desktop executes local routes through its bounded single-worker pipeline, while the web uses the durable PostgreSQL/GPU worker route.

**Tech Stack:** Python standard library, FastAPI/Pydantic, existing pipeline/job repository, browser JavaScript, unittest/node:test.

**Spec:** `docs/superpowers/specs/2026-08-14-hidevideo-hybrid-local-cloud-design.md`

## Global Constraints

- Reports contain no serial number, hostname, MAC address or stable hardware fingerprint.
- Unknown or insufficient hardware never receives a heavy local route.
- Metadata, image transforms and bounded FFmpeg operations are preferred locally on Desktop.
- HV1/HV3/HV4 local execution requires explicit accelerator/model/memory policy support.
- Web clients cannot claim native local execution.
- Existing cloud and legacy upload behavior remains feature-flagged and rollback-safe.

---

### Task 1: Capability report and versioned policy

**Files:** Create `backend/core/capabilities.py`, `backend/core/execution_policy.py`; Test `tests/test_execution_policy.py`.

- [ ] Write failing tests for privacy fields, weak/strong machines, all six modules and explicit overrides.
- [ ] Run RED: `../../venv/bin/python -m unittest tests.test_execution_policy -v`.
- [ ] Implement coarse capability collection, module profiles and explainable `recommend_route`.
- [ ] Run GREEN and commit `feat: add hybrid execution policy`.

### Task 2: Enforce execution routes in the API and queue

**Files:** Create `backend/api/routes_runtime.py`; Modify `backend/api/routes_process.py`, `backend/main.py`; Test `tests/test_execution_routing_api.py`.

- [ ] Write failing tests for runtime report, web/local rejection, automatic resolution, authorization and persisted route/reasons.
- [ ] Run RED.
- [ ] Add authenticated `/api/runtime/capabilities` and `/api/runtime/recommend`; add `execution_route` to `ProcessRequest`; resolve and persist route before queueing.
- [ ] Run GREEN and commit `feat: enforce hybrid execution routes`.

### Task 3: Show route controls before upload completes

**Files:** Modify `frontend/index.html`, `frontend/js/app.js`, `frontend/css/styles.css`; Create `frontend/js/execution-routing.js`; Test `tests/test_execution_routing_frontend.js`.

- [ ] Write failing node tests for three routes, explanation text, desktop/web constraints and configuration visibility during upload.
- [ ] Run RED: `node --test tests/test_execution_routing_frontend.js`.
- [ ] Implement accessible route cards and recommendation rendering; serialize `execution_route`; do not hide module controls while multipart upload runs.
- [ ] Run GREEN and commit `feat: add hybrid route controls`.

### Task 4: Verify the hybrid slice

**Files:** Modify this plan.

- [ ] Run focused policy/API/frontend tests.
- [ ] Run all Python and JavaScript suites, compilation and `git diff --check`.
- [ ] Verify weak-machine fallbacks, bounded single-worker local execution and no fingerprint fields.
- [ ] Keep cloud/local rollout flags conservative until production migration and desktop packaging smoke pass.
- [ ] Commit `docs: verify hybrid execution routing`.
