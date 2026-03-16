# Krum GitHub Integration — Architecture & Testing Guide

**Version:** 5.0  
**Status:** Production (Live) + Phase 5 Complete  
**Last Updated:** March 16, 2026  
**Audience:** Engineering Team & Code Reviewers  
**Classification:** Internal

---

## Quick Links

- **Backend Repo:** [krum-backend](https://github.com/OrydleAI/krum-backend)
- **Frontend Repo:** [krum-ui](https://github.com/OrydleAI/krum-ui)
- **LangGraph Server:** [krum-langgraph](https://github.com/OrydleAI/krum-langgraph)

---

## Table of Contents

1. [Overview](#1-overview)
2. [System Goals](#2-system-goals)
3. [Real Stack](#3-real-stack)
4. [High-Level Architecture](#4-high-level-architecture)
5. [FastAPI Backend — Clean Architecture](#5-fastapi-backend--clean-architecture)
6. [Core Components](#6-core-components)
7. [Phase 5: Webhook & Completion (NEW)](#7-phase-5-webhook--completion-new)
8. [GitHub Integration Design](#8-github-integration-design)
9. [Sandbox Execution Flow](#9-sandbox-execution-flow)
10. [LangGraph Agent — Role & Boundaries](#10-langgraph-agent--role--boundaries)
11. [Git Operations Workflow](#11-git-operations-workflow)
12. [Security Model](#12-security-model)
13. [Failure Handling](#13-failure-handling)
14. [Manual Testing Guide](#14-manual-testing-guide)
15. [Deployment Checklist](#15-deployment-checklist)
16. [Next Changes To Make](#16-next-changes-to-make)

---

## 1. Overview

Krum is an AI coding agent platform where autonomous agents execute code changes inside isolated Daytona sandboxes against real GitHub repositories. Agents clone repositories, apply changes, commit, push branches, and open pull requests — all without requiring users to provide long-lived credentials.

**The FastAPI backend is the single source of truth.** It owns all credential management, sandbox lifecycle, token issuance, git coordination, and PR creation. The LangGraph server runs two completely separate workflows:

1. **Planning workflow** — Multi-agent pipeline (analyst → PM → UX → architect → planner → scrum master → PO) with HITL approval checkpoints. This has nothing to do with GitHub or sandboxes.
2. **Execution workflow** — The programmer agent runs inside a Daytona sandbox and executes git commands only. FastAPI prepares everything before the agent touches anything.

These two workflows are independent. HITL belongs to the planning workflow only.

---

## 2. System Goals

| Goal | Description | Why designed this way |
|---|---|---|
| **Backend is the brain** | FastAPI owns all token issuance, sandbox creation, git coordination, PR creation | Keeps the agent dumb and safe — if the agent is compromised it can't do anything outside git commands |
| **Agent is a git executor only** | LangGraph programmer agent reads injected env vars and runs git commands — nothing more | Separation of concerns — agent doesn't need to know about credentials or infrastructure |
| **Zero long-lived credential exposure** | Only short-lived 1hr GitHub App tokens used, injected by backend, never stored in DB | Industry standard — same pattern used by Vercel, Linear, GitHub Copilot |
| **HITL is planning-only** | Human approval interrupts only happen during the planning agent workflow | Git execution is deterministic — it doesn't need human approval mid-run |
| **Clean architecture in backend** | Routes → Services → Repositories → Infrastructure layers | Each layer has one job — makes testing, debugging, and scaling much easier |
| **Async background jobs** | Long tasks (sandbox delete, heavy ops) run as background workers | API stays fast — user gets response immediately, cleanup happens in background |

---

## 3. Real Stack

Actual technology in production. Nothing aspirational listed here.

| Layer | Technology | Role |
|---|---|---|
| **Frontend** | Next.js 15 + React 19 + TypeScript | UI, BFF layer, NextAuth identity, LangGraph SDK direct streaming |
| **Backend** | FastAPI (Python) — Clean Architecture | All business logic: projects, threads, sandboxes, GitHub tokens, git coordination |
| **Agent Server** | LangGraph Server (krum-langgraph) | Two workflows: planning (10 agents + HITL) and execution (programmer agent in sandbox) |
| **Sandbox** | Daytona (Python SDK via `DaytonaClient`) | Isolated execution environments per task |
| **Database** | PostgreSQL (Neon) + SQLAlchemy 2.0 async | Persistent state, managed by dbmate migrations |
| **Cache** | Redis | Session caching, rate limiting |
| **Auth** | NextAuth (frontend) + FastAPI session validation | GitHub OAuth identity |
| **GitHub** | GitHub App (Orydle org) | Repo access, installation tokens, PR creation |
| **Background Jobs** | FastAPI `workers/` (async tasks) | Sandbox deletion, async cleanup |

---

## 4. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         NEXT.JS FRONTEND (BFF)                          │
│                                                                         │
│  React UI: chat, file explorer, scrum board, arch canvas, preview tab  │
│  NextAuth: GitHub OAuth login, session cookies                          │
│  BFF: proxies all business requests to FastAPI                          │
│  LangGraph SDK: streams DIRECTLY to LangGraph server (not via FastAPI) │
│                                                                         │
│  NEXT_PUBLIC_ENABLE_AGENT_RUNTIME=false → disables LangGraph + sandbox │
└──────────┬──────────────────────────────┬──────────────────────────────┘
           │ HTTPS (all business logic)    │ LangGraph SDK (direct stream)
           │                               │
┌──────────▼─────────────────────┐  ┌──────▼─────────────────────────────┐
│       FASTAPI BACKEND          │  │   LANGGRAPH SERVER (krum-langgraph) │
│   (Clean Architecture)         │  │                                    │
│                                │  │  ── PLANNING WORKFLOW ──           │
│  api/v1/ routes                │  │  Supervisor → Analyst → PM         │
│  └→ services/                  │  │  → UX Expert → Architect           │
│     └→ repositories/           │  │  → Planner → Scrum Master          │
│        └→ infrastructure/      │  │  → PO                              │
│                                │  │  HITL interrupts at each stage     │
│  GitHub App token issuance     │  │                                    │
│  Installation management       │  │  ── EXECUTION WORKFLOW ──          │
│  Sandbox lifecycle (Daytona)   │  │  Programmer agent                  │
│  Token injection into sandbox  │  │  (runs inside Daytona sandbox)     │
│  PR creation via GitHub API    │  │  git clone → commit → push         │
│  Webhook handling              │  │  signals completion to FastAPI     │
│  Project + sandbox CRUD        │  │                                    │
│  workers/ (async background)   │  │  QA agent                         │
│  Redis (cache + rate limit)    │  │  (reviews output)                  │
└──────────┬─────────────────────┘  └────────────────────────────────────┘
           │ Daytona Python SDK (DaytonaClient)
┌──────────▼─────────────────────────────────────────────────────────────┐
│                      DAYTONA SANDBOX (per sandbox)                     │
│                                                                        │
│  Env vars injected by FastAPI only:                                    │
│    GITHUB_TOKEN=<installation_token>  (1hr, repo-scoped)               │
│    REPO_URL, REPO_OWNER, REPO_NAME, BASE_BRANCH                        │
│    AGENT_BRANCH=krum/agent/<sandbox_id>                                │
│                                                                        │
│  Programmer agent runs git commands here only                          │
│  On completion → FastAPI creates PR → FastAPI destroys sandbox         │
└──────────┬─────────────────────────────────────────────────────────────┘
           │ git push
┌──────────▼─────────────────────────────────────────────────────────────┐
│                        GITHUB REPOSITORY                               │
│  Branch: krum/agent/<sandbox_id>                                       │
│  PR:     Created by FastAPI (not the agent)                            │
│  Commit: Krum Agent <agent@krum.ai> + Co-authored-by user              │
└────────────────────────────────────────────────────────────────────────┘
```

**Why this diagram is designed this way:**
- Frontend has two separate arrows because the LangGraph stream is direct (low latency, no FastAPI bottleneck) while business mutations always go through FastAPI (single source of truth)
- HITL is shown only inside the planning workflow box — it has zero connection to the sandbox or git execution box
- DaytonaClient is the only path into sandboxes — no other service touches Daytona directly

---

## 5. FastAPI Backend — Clean Architecture

**Why clean architecture?** Each layer has exactly one job. You can test any layer in isolation, swap out infrastructure (e.g. change from Daytona to another sandbox provider) without touching business logic, and debug failures by knowing exactly which layer they came from.

```
Request from Frontend
        ↓
app/api/v1/          ← HTTP only. Validates request shape. Delegates immediately.
        ↓
app/services/        ← Business logic. Orchestrates what needs to happen.
        ↓
app/repositories/    ← Database only. No business logic here.
app/infrastructure/  ← External APIs only (Daytona, GitHub). No business logic here.
        ↓
PostgreSQL / Daytona SDK / GitHub API
```

### Layer Responsibilities

**`app/api/v1/` — Routes layer**
- Receives HTTP requests, validates shape via Pydantic schemas
- Delegates immediately to services — zero business logic here
- Returns HTTP responses

**`app/services/` — Orchestration layer**
- `ProjectService` — project CRUD, triggers background sandbox delete
- `SandboxService` — calls `DaytonaClient`, stores sandbox reference in DB, injects tokens
- `ThreadService` — thread CRUD, links to LangGraph thread IDs
- `AuthService` — validates NextAuth JWT sessions, checks user owns the resource

**`app/repositories/` — Data access layer**
- `ProjectRepository`, `SandboxRepository`, `ThreadRepository`, `UserRepository`
- SQLAlchemy async ORM — all DB queries live here
- No business logic — only `create()`, `get()`, `list()`, `update()`, `delete()`

**`app/infrastructure/` — External integrations**
- `DaytonaClient` — Python SDK wrapper. Only place in the system that calls Daytona API
- `Database Adapter` — SQLAlchemy async engine, connection pooling
- `Cache` — Redis for session caching and rate limiting

**`app/workers/` — Background jobs**
- `ProjectDeletionWorker` — triggered by `DELETE /api/v1/projects/{id}`, cleans up sandbox async
- API returns `200` immediately; sandbox deletion happens in background
- Handles retry logic for failed cleanup

**`app/schemas/` — Pydantic models**
- Request/response validation shapes
- `ProjectCreateRequest`, `SandboxResponse`, `AuthLoginResponse`, etc.

**`app/core/` — Config and infra**
- `config.py` — all env vars via Pydantic Settings (`DATABASE_URL`, `DAYTONA_API_KEY`, `SECRET_KEY`, etc.)
- `logging.py` — structured logging with `X-Request-ID` on every request
- `lifespan.py` — startup (DB init, Redis connect) and shutdown (graceful cleanup) handlers

---

## 6. Core Components

### 6.1 Next.js Frontend (BFF)

**Why BFF pattern?** Frontend should never hold business logic or call external APIs directly. NextAuth handles identity, and all business requests proxy to FastAPI. This keeps the backend as the single source of truth and makes it easy to add mobile or other clients later.

**Identity & BFF:**
- NextAuth manages GitHub OAuth login and session cookies
- All business requests proxied to FastAPI — frontend never calls GitHub API directly
- FastAPI validates NextAuth session on every request

**LangGraph direct streaming:**
- `@langchain/langgraph-sdk` streams agent output directly from LangGraph server
- This path does NOT go through FastAPI — direct for low latency streaming
- Handles HITL interrupts (approve / reject), thread state, resume, stop policy

**Dev mode flag:**
```bash
NEXT_PUBLIC_ENABLE_AGENT_RUNTIME=false
```

| Value | Behaviour |
|---|---|
| `true` (default) | Full runtime — LangGraph + sandbox + chat all enabled |
| `false` | LangGraph, sandbox creation, chat send all disabled with in-app notices |

> Never set `false` in production.

### 6.2 FastAPI Backend

Single source of truth. Every state mutation goes through here.

**Key endpoints:**
```
POST   /api/v1/auth/register
POST   /api/v1/auth/login
GET    /api/v1/auth/me

GET    /api/v1/projects
POST   /api/v1/projects
DELETE /api/v1/projects/{id}           → triggers async sandbox cleanup

GET    /api/v1/projects/{id}/threads
POST   /api/v1/projects/{id}/threads
PUT    /api/v1/projects/{id}/latest-thread
GET    /api/v1/projects/{id}/arch
PUT    /api/v1/projects/{id}/arch

POST   /api/v1/sandboxes/{project_id}              → create + inject token
GET    /api/v1/sandboxes/{project_id}              → status
POST   /api/v1/sandboxes/{project_id}/start
POST   /api/v1/sandboxes/{project_id}/stop
DELETE /api/v1/sandboxes/{project_id}
GET    /api/v1/sandboxes/{project_id}/files
POST   /api/v1/sandboxes/{project_id}/files/write
POST   /api/v1/sandboxes/{project_id}/execute
POST   /api/v1/sandboxes/{project_id}/run-code
GET    /api/v1/sandboxes/{project_id}/preview/{port}

POST   /github/webhook                             → GitHub App events
```

### 6.3 LangGraph Server (krum-langgraph)

Runs two completely independent workflows. **Do not mix them.**

**Workflow 1 — Planning (HITL)**

This is the multi-agent planning pipeline. It has no sandbox, no GitHub token, no git commands.

| Agent | Job |
|---|---|
| `manager` | Coordinates, routes between agents |
| `analyst` | Requirements analysis, project brief |
| `pm` | PRD, user stories |
| `ux_expert` | UX flows, interface specs |
| `architect` | System architecture, tech stack |
| `planner` | Implementation strategy |
| `scrum_master` | Sprint planning, story breakdown |
| `po` | Product Owner validation |

HITL interrupts happen here — agent pauses, user approves/rejects, workflow continues.

**Workflow 2 — Execution (no HITL)**

This runs after planning is approved. FastAPI prepares the sandbox first.

| Agent | Job |
|---|---|
| `programmer` | Runs git commands inside Daytona sandbox |
| `qa` | Reviews output |

No HITL here. The programmer agent only runs git commands using `GITHUB_TOKEN` already injected by FastAPI.

### 6.4 DaytonaClient (infrastructure layer)

The only component in the system that calls the Daytona API. Lives in `app/infrastructure/`.

```python
class DaytonaClient:
    def create_sandbox(spec) → sandbox_id
    def start(sandbox_id)
    def stop(sandbox_id)
    def delete(sandbox_id)
    def execute(sandbox_id, command) → output
    def run_code(sandbox_id, code) → output
    def read_file(sandbox_id, path) → content
    def write_file(sandbox_id, path, content)
    def get_preview_url(sandbox_id, port) → url
```

**Why isolated?** If Daytona changes their SDK, only this file changes. The rest of the backend is untouched.

### 6.5 Redis Cache

Used by FastAPI for:
- Session caching (reduces DB hits on every auth check)
- Rate limiting per user
- Potentially: task status pub/sub for real-time updates (future)

---

## 7. GitHub Integration Design

### 7.1 GitHub App Configuration

**Organization:** Orydle | **Status:** Live in production

| Permission | Level |
|---|---|
| Contents | Read & Write |
| Metadata | Read |
| Pull Requests | Read & Write |
| Commit Statuses | Write |
| Workflows | Read |
| Issues | Read & Write |

**Webhook endpoint:** `https://api.krum.ai/github/webhook`  
**Webhook events:** `push`, `pull_request`, `installation`, `installation_repositories`

### 7.2 Installation Flow

```
1. User clicks "Install Krum GitHub App"
2. → https://github.com/apps/krum/installations/new
3. User selects specific repos
4. GitHub redirects → callback with installation_id
5. FastAPI stores installation_id + user_id in DB
6. FastAPI fetches and caches repo list
```

**Why GitHub App over PAT?** PATs are user-owned, long-lived, and org-wide. GitHub App tokens are short-lived (1hr), repo-scoped, and revocable without affecting the user's account. Industry standard used by Vercel, Linear, Copilot.

### 7.3 Token Issuance Flow — FastAPI Owned Entirely

```
Task triggered
      ↓
FastAPI: generate GitHub App JWT (signed with App private key, 10min)
      ↓
FastAPI: POST /app/installations/{installation_id}/access_tokens
      ↓
Receive installation_token (1hr) + expires_at
      ↓
FastAPI: create Daytona sandbox via DaytonaClient
      ↓
FastAPI: inject GITHUB_TOKEN into sandbox env (never written to DB)
      ↓
FastAPI: POST to LangGraph server → programmer agent wakes up
      ↓
Agent reads GITHUB_TOKEN from env → runs git commands
      ↓
Agent signals completion → FastAPI creates PR → FastAPI destroys sandbox
      ↓
Token naturally expires (1hr)
```

### 7.4 Token Refresh Strategy

**Owner: FastAPI `SandboxService` — agent is never involved.**

GitHub installation tokens expire after 1 hour. For any execution that approaches this limit, FastAPI proactively refreshes the token before it expires.

```
SandboxService monitors sandbox created_at + token expires_at
        ↓
At T-10 minutes before expiry:
        ↓
FastAPI: generate new GitHub App JWT
        ↓
FastAPI: POST /app/installations/{installation_id}/access_tokens
        ↓
Receive new installation_token + new expires_at
        ↓
FastAPI: DaytonaClient.update_env(sandbox_id, { GITHUB_TOKEN: new_token })
        ↓
Agent continues using new token from env — no interruption
```

**Why T-10 minutes?** Gives enough buffer for the API call to GitHub and the env update to propagate before the old token becomes invalid.

**Current status:** Not yet implemented. Token lifetime (1hr) covers all normal executions. This becomes critical when long-running agent tasks (large repos, complex changes) are introduced.

### 7.5 FastAPI → LangGraph Handoff

After sandbox is ready and token is injected, FastAPI makes one HTTP call to the LangGraph server:

```
POST https://<langgraph-server>/threads/{thread_id}/runs
{
  "assistant_id": "programmer",
  "input": {
    "sandbox_id":   "<daytona_sandbox_id>",
    "instruction":  "<what the user asked for>",
    "agent_branch": "krum/agent/<sandbox_id>"
  }
}
```

After this call FastAPI steps back. It does not stream or monitor the agent. The frontend handles all streaming. FastAPI only waits for the agent's completion signal to create the PR and destroy the sandbox.

### 7.5 Webhook Handler

FastAPI handles all GitHub webhook events:
- Validates `HMAC-SHA256` signature on every event
- `installation` → updates DB installation state
- `pull_request` merged → marks task complete in DB
- `push` → updates branch state in DB
- `installation_repositories` → refreshes repo access list

---

## 8. Sandbox Execution Flow

**Why is FastAPI doing all this instead of the agent?** Security and reliability. The agent is inside a sandbox with limited trust. FastAPI is the trusted layer. Keeping all infrastructure control in FastAPI means if an agent misbehaves, it has no power over credentials or sandbox state.

### 8.1 Full Lifecycle

```
1.  User submits request (repo + branch + instruction)
2.  FastAPI validates session + repo access (AuthService)
3.  FastAPI requests installation token (SandboxService → GitHub App)
4.  FastAPI creates sandbox (SandboxService → DaytonaClient)
5.  FastAPI injects env vars into sandbox
6.  FastAPI stores sandbox record in sandboxes table (status: RUNNING)
7.  FastAPI POSTs to LangGraph server → programmer agent wakes up
8.  Agent: git clone → checkout branch → apply changes → commit → push
9.  Agent signals completion to FastAPI
10. FastAPI: POST /repos/{owner}/{repo}/pulls (PR creation)
11. FastAPI: DaytonaClient.delete(daytona_id) → destroys sandbox
12. FastAPI: updates sandboxes.status → STOPPED, stores pr_url
13. Frontend notified via LangGraph stream state
```

### 8.2 Environment Variables (injected by FastAPI only)

```json
{
  "GITHUB_TOKEN":   "<installation_token>",
  "REPO_URL":       "github.com/org/repo",
  "REPO_OWNER":     "org",
  "REPO_NAME":      "repo",
  "BASE_BRANCH":    "main",
  "AGENT_BRANCH":   "krum/agent/<sandbox_id>"
}
```

### 8.3 Sandbox Deletion on Project Delete

**Why async?** Daytona sandbox deletion can take seconds. Making the user wait for this before their DELETE returns is bad UX. The API responds immediately and cleanup happens in the background.

```
DELETE /api/v1/projects/{project_id}
  → ProjectService triggers ProjectDeletionWorker (background task)
  → API returns 200 immediately
  → Worker: DaytonaClient.delete(sandbox_id) (async, with retry)
  → Worker: DB project record deleted after sandbox confirmed gone
```

> Sandbox may still be alive for a short window after `DELETE` returns. Do not assume it is gone immediately.

### 8.4 Sandbox Resource Limits

| Resource | Limit |
|---|---|
| CPU | 2 vCPU |
| Memory | 4 GB |
| Disk | 10 GB ephemeral |
| Max execution time | 30 minutes |
| Network egress | GitHub API + repo only |

---

## 9. LangGraph Agent — Role & Boundaries

**Why is the agent's scope so narrow?** The programmer agent runs inside an untrusted environment (the sandbox). Giving it any control over credentials or infrastructure would be a security risk. The agent is powerful for what it does — writing and running code — but it should not need to know how the infrastructure around it works.

### What the agent IS responsible for

- Reading task spec from the input FastAPI passed
- Running git commands inside the sandbox using `GITHUB_TOKEN` from env
- Applying code changes to files
- Signalling task completion or failure

### What the agent is NOT responsible for

| Responsibility | Owner |
|---|---|
| Requesting GitHub tokens | FastAPI — `SandboxService` |
| Refreshing tokens | FastAPI — future |
| Creating Daytona sandbox | FastAPI — `DaytonaClient` |
| Destroying Daytona sandbox | FastAPI — `DaytonaClient` |
| Creating Pull Requests | FastAPI — GitHub API call |
| Storing credentials | Nobody — tokens are ephemeral env vars |
| Webhook handling | FastAPI — webhook route |
| Sandbox status in DB | FastAPI — `SandboxRepository` |

### HITL — Planning workflow only

HITL (Human in the Loop) is LangGraph's `interrupt()` function that pauses the agent workflow for user approval. This only happens during the **planning workflow** (analyst → PM → architect etc.).

It has **zero connection** to the git execution workflow. The programmer agent does not pause for user approval. It runs, pushes, signals done.

```typescript
// Planning workflow — HITL approval
await stream.submit(null, { command: { resume: true } });            // approve
await stream.submit(null, { command: { resume: { approved: false, feedback: "..." } } }); // reject
```

---

## 10. Git Operations Workflow

### 10.1 Branch Naming

```
krum/agent/<sandbox_id>
```

**Why this format?** The `krum/agent/` prefix makes it easy to write branch protection rules, filter in GitHub UI, and query logs. The sandbox ID makes every branch unique and directly traceable back to which Daytona sandbox ran it.

### 10.2 Agent Git Startup Script

```bash
#!/bin/bash
set -euo pipefail

git config --global user.name "Krum Agent"
git config --global user.email "agent@krum.ai"
git config --global credential.helper ""   # no caching

# Shallow clone — agent does not need full history
git clone --depth=1 --branch "${BASE_BRANCH}" \
  "https://x-access-token:${GITHUB_TOKEN}@github.com/${REPO_OWNER}/${REPO_NAME}.git" \
  /workspace/repo

cd /workspace/repo
git checkout -b "${AGENT_BRANCH}"
```

**Why shallow clone?** `--depth=1` fetches only the latest commit. For large repos this can be the difference between 3 seconds and 3 minutes of startup time.

### 10.3 Commit & Push

```bash
git add -A

git commit -m "feat(krum-agent): ${TASK_SUMMARY}

Sandbox ID: ${SANDBOX_ID}
Generated by: Krum AI Agent
Requested by: ${USER_LOGIN}

Co-authored-by: ${USER_NAME} <${USER_EMAIL}>"

git push origin "${AGENT_BRANCH}"
```

**Why `Co-authored-by`?** GitHub recognises this trailer and attributes the commit to both the agent and the user in the contributor graph. It also makes it clear to reviewers who requested the change.

### 10.4 PR Creation (FastAPI, after agent signals success)

```
POST /repos/{owner}/{repo}/pulls
{
  "title": "feat: <task_summary> [krum-agent]",
  "body":  "## Krum Agent Task\n\nSandbox ID: <sandbox_id>\nRequested by: @<user>\n\n<task_description>",
  "head":  "krum/agent/<sandbox_id>",
  "base":  "main",
  "draft": true
}
```

**Why draft PR?** Avoids triggering CI on potentially incomplete work. User reviews and promotes to ready when satisfied.

### 10.5 Rollback Strategy

| Scenario | Action |
|---|---|
| PR not merged | Branch exists but never merged — zero impact on main |
| PR merged, needs revert | FastAPI creates revert PR via GitHub API |
| Task failed mid-commit | Branch marked failed in DB; sandbox destroyed; user notified |
| Push rejected (permissions) | FastAPI logs, marks failed, notifies user with specific reason |

---

## 11. Frontend Experience

### 11.1 GitHub Connection Flow

```
Step 1 — Connect GitHub (OAuth via NextAuth)
  "Connect GitHub" → OAuth flow → session stored

Step 2 — Install GitHub App
  If no installation: banner shown
  → https://github.com/apps/krum/installations/new
  → User picks repos → FastAPI stores installation_id

Step 3 — Repo Selection
  GET /api/v1/github/repos → user picks repo + base branch

Step 4 — Task Submission
  User enters prompt → FastAPI creates task → sandbox created

Step 5 — Live Status
  queued → sandbox_starting → cloning → executing → pushing → pr_created → complete

Step 6 — PR Review
  "Review PR" → GitHub draft PR opens
```

### 11.2 Task Status States

| State | Label shown to user |
|---|---|
| `queued` | Waiting to start |
| `sandbox_starting` | Starting environment |
| `cloning` | Preparing repository |
| `executing` | Agent working |
| `pushing` | Saving changes |
| `pr_created` | Pull request ready |
| `complete` | Done |
| `failed` | Failed — see details |

### 11.3 HITL Approval UI (planning workflow only)

When LangGraph pauses for approval during planning:
- Frontend detects interrupt from stream state
- Shows approval modal with agent output
- Approve or reject with feedback
- Workflow resumes or agent revises

---

## 12. Security Model

### 12.1 Trust Boundaries

```
┌─────────────────────────────────────────────────────┐
│  TRUSTED: FastAPI Backend                           │
│  - Holds GitHub App private key (env / secret mgr) │
│  - Issues all installation tokens                   │
│  - Creates and destroys sandboxes                   │
│  - Injects credentials one-way into sandboxes       │
│  - Creates PRs                                      │
│  - Validates all sessions                           │
└─────────────────────┬───────────────────────────────┘
                      │ one-way env injection only
┌─────────────────────▼───────────────────────────────┐
│  UNTRUSTED: Daytona Sandbox + LangGraph Agent       │
│  - Reads GITHUB_TOKEN from env — cannot request more│
│  - Cannot access other users' sandboxes             │
│  - Network allowlisted to GitHub only               │
│  - No persistent credential storage                 │
└─────────────────────────────────────────────────────┘
```

### 12.2 Credential Rules

| Credential | Where stored | Lifetime |
|---|---|---|
| GitHub App private key | FastAPI env / secret manager | Permanent (rotate manually) |
| Installation token | Memory only, injected to sandbox | 1 hour (GitHub enforced) |
| User OAuth token | Encrypted in DB via NextAuth | Session lifetime |
| Sandbox env vars | Sandbox memory only | Destroyed with sandbox |

### 12.3 Threat Model

| Threat | Mitigation |
|---|---|
| Agent exfiltrates token | Token expires 1hr; sandbox has no internet except GitHub |
| Compromised sandbox reads other tenant data | Per-task sandbox isolation; no shared volumes |
| Webhook spoofing | HMAC-SHA256 validated on every event (FastAPI) |
| Cross-tenant token use | Tokens scoped per installation; architecturally impossible to cross |
| Token leaked from DB | Tokens never written to DB |
| Replay attack on installation token | Single-tenant, short-lived; replay outside sandbox has no added access |

---

## 13. Failure Handling

### 13.1 Retry Policy (FastAPI services layer)

| Operation | Max Retries | Backoff |
|---|---|---|
| GitHub API token request | 3 | Exponential (1s, 5s, 25s) |
| Daytona sandbox creation | 3 | Linear (5s, 10s, 15s) |
| Git clone (inside sandbox) | 2 | 10s fixed |
| Git push (inside sandbox) | 3 | 5s fixed |
| PR creation | 5 | Exponential |
| Background sandbox delete | 3 | Exponential |

### 13.2 Failure Scenarios

| Scenario | Behaviour |
|---|---|
| Sandbox crash mid-task | FastAPI detects via health poll; marks failed; destroys sandbox; notifies user |
| Token expired mid-task | Task fails; user retries. Future: FastAPI proactively refreshes at T-10min |
| Git push rejected | Agent signals error; FastAPI logs via structured logger; destroys sandbox; notifies user with reason |
| GitHub API down | FastAPI retries with backoff; UI shows degraded banner |
| LangGraph agent timeout | FastAPI detects via sandbox health poll timeout; destroys sandbox; user can retry |
| Background delete fails | Worker retries 3x; logs failure with `X-Request-ID`; ops can manually clean up |

### 13.3 Idempotency

- Agent checks if branch already exists before creating
- FastAPI checks for existing open PRs on the branch before creating a new one
- Sandbox IDs are unique UUIDs — safe to retry operations without duplication

---

## 14. Database Schema

### `users`
```sql
id              UUID PRIMARY KEY
email           TEXT NOT NULL UNIQUE
github_user_id  TEXT NOT NULL UNIQUE
created_at      TIMESTAMPTZ DEFAULT now()
```

### `github_installations`
```sql
id               UUID PRIMARY KEY
installation_id  BIGINT NOT NULL UNIQUE
user_id          UUID REFERENCES users(id)
org_name         TEXT
repo_selection   TEXT[]
installed_at     TIMESTAMPTZ
revoked_at       TIMESTAMPTZ    -- null if active
```

### `projects`
```sql
id                   UUID PRIMARY KEY
user_id              UUID REFERENCES users(id)
name                 TEXT NOT NULL
arch_canvas_data     JSONB
arch_canvas_version  INTEGER DEFAULT 0
created_at           TIMESTAMPTZ DEFAULT now()
```

**ArchBoard optimistic concurrency (`arch_canvas_version`):**

Every canvas save sends the client's current `base_version`. FastAPI checks it against the DB:

```
PUT /api/v1/projects/{project_id}/arch
{ "base_version": 3, "nodes": [...], "edges": [...] }

→ version matches    → 200 OK, version incremented to 4
→ version mismatch   → 409 version_conflict → client fetches latest, retries once
```

This prevents two tabs or two users silently overwriting each other's canvas.

### `threads`
```sql
id                    UUID PRIMARY KEY
project_id            UUID REFERENCES projects(id)
langgraph_thread_id   TEXT NOT NULL
created_at            TIMESTAMPTZ DEFAULT now()
```

### `sandboxes`
```sql
id                UUID PRIMARY KEY DEFAULT gen_random_uuid()
project_id        UUID REFERENCES projects(id) ON DELETE CASCADE
installation_id   BIGINT REFERENCES github_installations(installation_id)
daytona_id        TEXT NOT NULL          -- external Daytona reference
repo              TEXT NOT NULL
base_branch       TEXT NOT NULL DEFAULT 'main'
agent_branch      TEXT NOT NULL          -- krum/agent/<sandbox_id>
status            TEXT NOT NULL          -- PENDING | RUNNING | STOPPED | FAILED
pr_url            TEXT
created_at        TIMESTAMPTZ DEFAULT now()
updated_at        TIMESTAMPTZ DEFAULT now()
```

> The `sandboxes` table is the single tracking record for every git execution. `daytona_id` is how FastAPI destroys the sandbox on completion or failure. `agent_branch` and `pr_url` give full traceability back to GitHub — no separate tasks table needed.

---

## 15. Next Changes To Make

These are the concrete next steps in priority order. Each one has a reason why it's needed now.

### 15.1 Add `github_installations` table to DB migrations

**Why now:** GitHub integration is live in production but the `github_installations` table may not exist in the actual dbmate migrations yet. Without this table, installation IDs cannot be stored and the whole GitHub flow breaks.

**What to do:**
```sql
-- db/migrations/xxxx_add_github_installations.sql
CREATE TABLE github_installations (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  installation_id  BIGINT NOT NULL UNIQUE,
  user_id          UUID REFERENCES users(id) ON DELETE CASCADE,
  org_name         TEXT,
  repo_selection   TEXT[],
  installed_at     TIMESTAMPTZ DEFAULT now(),
  revoked_at       TIMESTAMPTZ
);
```

---

### 15.2 Add GitHub token issuance to `SandboxService`

**Why now:** Currently `SandboxService` creates sandboxes but does not issue GitHub App tokens or inject them. This is the core missing piece for the git execution workflow.

**What to do:** Inside `SandboxService.create_sandbox()`:
1. Generate GitHub App JWT (sign with private key from `config.py`)
2. POST to `/app/installations/{installation_id}/access_tokens`
3. Inject returned token into sandbox env vars via `DaytonaClient`

---

### 15.3 Add LangGraph handoff call to `SandboxService`

**Why now:** After sandbox is ready and token injected, nothing currently tells LangGraph to start the programmer agent. This call is missing.

**What to do:** After `DaytonaClient.create_sandbox()` succeeds:
```python
await langgraph_client.post(
    f"/threads/{thread_id}/runs",
    json={
        "assistant_id": "programmer",
        "input": {
            "sandbox_id":   sandbox_id,
            "instruction":  instruction,
            "agent_branch": agent_branch
        }
    }
)
```

---

### 15.4 Add GitHub webhook route to FastAPI

**Why now:** Without this, GitHub cannot notify the backend when PRs are merged, installations are revoked, or pushes happen. The system is currently blind to GitHub events.

**What to do:** Add `POST /github/webhook` route that:
1. Validates HMAC-SHA256 signature
2. Routes to `GitHubWebhookService` based on event type
3. Updates DB state accordingly

---

### 15.5 Add PR creation call after agent completion

**Why now:** The agent pushes the branch but FastAPI never creates the PR. This is the last missing step in the execution workflow.

**What to do:** When FastAPI receives agent completion signal:
```python
await github_api.post(
    f"/repos/{owner}/{repo}/pulls",
    json={
        "title": f"feat: {task_summary} [krum-agent]",
        "head": agent_branch,
        "base": base_branch,
        "draft": True
    }
)
```

---

### 15.6 Add Redis rate limiting to token issuance

**Why now:** GitHub App tokens have rate limits per installation. Without rate limiting on the FastAPI side, a burst of requests could hit GitHub's rate limit and fail silently.

**What to do:** Use Redis to track token requests per `installation_id`. Reject requests that exceed threshold with a `429` response and queue them for retry.

---

## 16. Token Refresh Strategy

**Owner: FastAPI `SandboxService`**

GitHub App installation tokens expire after 1 hour. Most agent tasks complete well within this window. However for longer-running tasks, FastAPI must proactively refresh the token before it expires — the agent must never be involved in this.

### How it works

```
Sandbox created
      ↓
FastAPI stores: token + expires_at in memory (not DB)
      ↓
FastAPI background monitor checks: now > expires_at - 10 minutes?
      ↓
If yes → FastAPI requests new installation token from GitHub App
      ↓
FastAPI injects refreshed token into live sandbox via DaytonaClient
(update env var GITHUB_TOKEN in running sandbox)
      ↓
Agent continues using new token transparently
```

### Rules

- Token refresh is **FastAPI's responsibility only** — agent never requests or knows about refresh
- Refresh happens at **T-10 minutes** before expiry (proactive, not reactive)
- If refresh fails: FastAPI marks the operation as failed, destroys sandbox, notifies user
- Refreshed token is injected into the live sandbox — no restart needed
- Token is never stored in DB — only held in memory during the sandbox lifetime

### Implementation location

`app/services/sandbox_service.py` — add a background coroutine that monitors `expires_at` for all active sandboxes and triggers refresh when threshold is crossed.

```python
async def monitor_token_expiry(sandbox_id: str, initial_expires_at: datetime):
    current_expires_at = initial_expires_at
    while sandbox_is_active(sandbox_id):
        time_remaining = current_expires_at - datetime.utcnow()
        if time_remaining < timedelta(minutes=10):
            new_token = await refresh_installation_token(installation_id)
            await daytona_client.update_env(sandbox_id, {"GITHUB_TOKEN": new_token.token})
            current_expires_at = new_token.expires_at
        await asyncio.sleep(60)  # check every minute
```

---

## 17. Future Improvements

Not currently built. Scope and plan before implementing.

| Feature | Description | Owner |
|---|---|---|
| **Audit log** | Append-only event log for all token issuances, git ops, sandbox actions | FastAPI new `AuditService` |
| **Sandbox pooling** | Pre-warm idle sandboxes to reduce cold-start latency | Daytona / FastAPI |
| **Webhook-triggered tasks** | Agent tasks triggered by PR comments (`/krum fix this`) | FastAPI webhook route |
| **Commit signing** | GPG-sign agent commits for verified badge | Agent + FastAPI |
| **Job queue** | Replace background workers with Redis/BullMQ for reliability at scale | FastAPI + infra |
| **PR auto-review requests** | Request review from code owners after PR created | FastAPI |
| **Cost tracking** | Per-user sandbox usage metering for billing | FastAPI + DB |
| **Audit dashboard** | Internal ops UI for reviewing all agent actions | New service |
| **Token Broker** | Isolated service for GitHub App private key at scale | New service |

---

*Document maintained by: Krum Platform Engineering*  
*Version 4.0 — Removed task/task_id concept entirely. Token refresh brought back as a real architecture section (Section 16) with full implementation strategy. Branch naming now uses sandbox_id. All task references cleaned from diagram, env vars, DB schema, git scripts, and next steps.*