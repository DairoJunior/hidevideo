# Contabo + RunPod Deployment Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Move the HideVideo control plane to the Contabo VDS and connect GPU work to a controlled RunPod Serverless worker.

**Architecture:** Contabo runs the Docker Compose web/database stack and the public Cloudflare Tunnel. RunPod runs a separate GPU worker only for explicitly routed GPU jobs. Persistent application data remains on Contabo volumes; model/cache data is stored on the worker volume or image according to the worker contract.

**Tech Stack:** Ubuntu 24.04, Docker Compose, PostgreSQL 16, FastAPI/Uvicorn, Cloudflare Tunnel, RunPod Serverless, SSH keys.

**Spec:** Existing deployment assets in `docker-compose.yml`, `Dockerfile`, and `deploy/`.

## Global Constraints

- Never place passwords, private keys, RunPod API keys, or Cloudflare tokens in Git or chat.
- Keep PostgreSQL private to the Docker network.
- Expose the web service publicly only through Cloudflare Tunnel.
- Start RunPod with one worker and scale only after timing and cost measurements.
- Do not deploy a random Hub template as the production worker.

## Review Focus

- VPS access fails: verify SSH key and firewall before changing application files.
- Compose startup fails: validate secrets and database health before retrying.
- Public URL fails: verify the tunnel points to `http://127.0.0.1:8000`.
- RunPod worker is unavailable: preserve the CPU/local path and report the queue state.
- A job is duplicated or lost: verify PostgreSQL persistence and restart recovery.

### Task 1: VPS access and hardening

**Files:** No repository changes. Use the Contabo control panel and SSH.

- Confirm Ubuntu 24.04, public IP, and VDS status.
- Install an SSH public key; do not use password automation.
- Update packages, configure a restrictive firewall, and disable public PostgreSQL.
- Verify SSH access from a second session before tightening settings.

### Task 2: Application deployment

**Files:** `docker-compose.yml`, `Dockerfile`, `.env.production` on the server only.

- Copy the repository to a private server checkout.
- Create production secrets outside Git.
- Run `docker compose config` and confirm no database port is published.
- Build and start `db` and `web`; wait for the PostgreSQL health check.
- Run migrations and a health smoke test.

### Task 3: Public access

**Files:** server-only Cloudflare Tunnel configuration.

- Point the tunnel to the local web service.
- Verify HTTPS, login, API health, upload limits, and restart persistence.
- Keep the origin port bound to loopback/internal Docker networking.

### Task 4: RunPod worker readiness

**Files:** existing `deploy/` worker assets; no secret values committed.

- Build and publish a versioned worker image.
- Create a RunPod endpoint from the custom Docker image, not Hub.
- Use the same region for the endpoint and persistent volume.
- Start with one worker and an explicit spend limit.
- Run one representative media job and record startup, processing, transfer, and total time.

### Task 5: Acceptance and rollback

- Run application health, login, upload, one CPU job, and one GPU-routed job.
- Confirm logs do not contain secrets and the database survives restart.
- Keep the old deployment untouched until the new path passes acceptance.
- Document rollback as stopping the new stack and restoring the previous public route.
