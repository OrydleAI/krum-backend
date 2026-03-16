# Krum GitHub Integration — Production Architecture & Testing Guide

**Version:** 5.0  
**Status:** Production (Live) + Phase 5 Complete  
**Last Updated:** March 16, 2026  
**Audience:** Engineering Team & Code Reviewers  
**Note:** This replaces KRUM_GIT_INTEGERATION.md with current Phase 5 implementation + manual testing

---

## Repository Overview

| Repository | Purpose | Stack | Status |
|---|---|---|---|
| **[krum-backend](https://github.com/OrydleAI/krum-backend)** | REST API, git orchestration, PR creation | Python 3.12, FastAPI, PostgreSQL, async SQLAlchemy | ✅ Phases 1-5 Complete |
| **[krum-ui](https://github.com/OrydleAI/krum-ui)** | Next.js frontend, BFF, NextAuth, LangGraph streaming | TypeScript, Next.js 15, React 19 | ✅ Integrated |
| **[krum-langgraph](https://github.com/OrydleAI/krum-langgraph)** | Planning workflow + execution agent | Python, LangGraph, FastAPI | ✅ Running |

---

## Table of Contents

1. [System Architecture](#1-system-architecture)
2. [Phase 5: Webhook & Completion Callback (NEW)](#2-phase-5-webhook--completion-callback-new)
3. [Code Quality Improvements (14 Fixes)](#3-code-quality-improvements-14-fixes)
4. [Complete Request Flow](#4-complete-request-flow)
5. [Manual Testing Guide](#5-manual-testing-guide)
6. [Deployment Checklist](#6-deployment-checklist)
7. [Debugging & Monitoring](#7-debugging--monitoring)
8. [Known Limitations](#8-known-limitations)

---

## 1. System Architecture

### 1.1 High-Level Diagram

```
┌──────────────────────────────────────────────────────────────────────────┐
│                     KRUM-UI (Next.js Frontend)                           │
│  React UI + NextAuth (GitHub OAuth) + LangGraph SDK direct streaming    │
└────┬──────────────────────────────────────────────────────────────┬──────┘
     │ HTTPS (business logic)                          │ WS (streaming)
     │                                                 │
┌────▼────────────────────────────────┐  ┌────────────▼─────────────────┐
│      KRUM-BACKEND (FastAPI)         │  │    KRUM-LANGGRAPH SERVER    │
│  Sessions, sandboxes, PR creation   │  │  Planning + execution agents │
│  GitHub App token management        │  │                             │
│  Webhook receiver                   │  │  Streams state to frontend  │
└────┬──────────────────────────────┬─┘  └─────────────────────────────┘
     │ Daytona SDK                   │
     │                               │
┌────▼────────────────────────────┐  │
│    DAYTONA (Sandbox)             │  │
│    git clone → commit → push      │  │
│    Exit signal                    │  │
└────┬──────────────────────────────┘  │
     │ Push via injected token        │
     │                                │
┌────▼────────────────────────────────▼──────────────────┐
│            GitHub (Orydle App + Target Repo)           │
│  Installation tokens, webhooks, repo API, PR creation  │
└──────────────────────────────────────────────────────────┘
```

### 1.2 Clean Architecture Layers (krum-backend)

```
Request
  ↓
app/api/v1/              ← HTTP validation. Delegates immediately.
  ↓
app/services/            ← Business logic. Orchestrates.
  ↓
app/repositories/        ← Database access only (no logic).
app/infrastructure/      ← External APIs (Daytona, GitHub, Webhooks).
  ↓
PostgreSQL / Daytona API / GitHub API
```

**Layer Responsibilities:**
- **`api/v1/`** — Validate request shape, delegate to services, return HTTP responses
- **`services/`** — Business logic: orchestrate sandboxes, tokens, PR creation, lifecycle
- **`repositories/`** — Database CRUD only: no business logic
- **`infrastructure/`** — Daytona SDK wrapper, database adapter, external integrations
- **`workers/`** — Background async tasks (sandbox cleanup)
- **`schemas/`** — Pydantic validation models
- **`core/`** — Config, logging, security, lifespan handlers

---

## 2. Phase 5: Webhook & Completion Callback (NEW)

**What is Phase 5?** The final integration point. When the LangGraph agent completes executing code in a sandbox, it signals completion to FastAPI. FastAPI then creates the PR and cleans up. Additionally, GitHub sends webhooks to FastAPI for installation, PR, and push events.

### 2.1 Completion Callback Endpoint

**Endpoint:** `POST /api/v1/internal/completion-callback`

**Purpose:** LangGraph agent signals that sandbox execution completed

**Security:** Requires `X-Service-Key` header (service-to-service auth)

**Request:**
```json
{
  "sandbox_id": "sandbox-abc123",
  "exit_code": 0,
  "agent_output": "Created 3 files, passed all tests"
}
```

**Response:**
```json
{
  "completion_status": "success",
  "pr_url": "https://github.com/org/repo/pull/42",
  "message": "Sandbox completed. PR created at..."
}
```

**Orchestration Flow:**
1. Validate sandbox exists (404 if not found)
2. Check idempotency: if already completed, return existing state
3. If `exit_code == 0` (success):
   - Fetch GitHub installation token
   - Call `get_or_create_pr()` to avoid duplicate PR creation
   - Store `pr_url` in database
4. Update `completion_status` and `completed_at` timestamp (atomic update)
5. Queue async sandbox cleanup job
6. Return 200 with completion details

**Database Changes:**
```sql
-- New columns in project_sandboxes table
ALTER TABLE project_sandboxes ADD COLUMN completion_status TEXT;
ALTER TABLE project_sandboxes ADD COLUMN completed_at TIMESTAMPTZ;
ALTER TABLE project_sandboxes ADD COLUMN pr_url TEXT;

-- Index for efficient queries
CREATE INDEX idx_sandboxes_completion ON project_sandboxes(completion_status, completed_at);
```

**Idempotency:** Uses atomic `WHERE completion_status IS NULL` condition. Duplicate completion requests safely return existing state without creating duplicate PRs.

### 2.2 GitHub Webhook Endpoint

**Endpoint:** `POST /github/webhook`

**Purpose:** Receive GitHub App events (installations, PRs, webhooks)

**Security:** Validates `X-Hub-Signature-256` HMAC-SHA256 signature

**Headers Validated:**
- `X-Hub-Signature-256` — HMAC-SHA256(webhook_secret, payload_bytes)
- `X-GitHub-Event` — Event type (installation, pull_request, push)
- `X-GitHub-Delivery` — Unique delivery ID for deduplication

**Signature Validation Process:**
1. Extract signature from `X-Hub-Signature-256` header
2. Compute HMAC-SHA256(webhook_secret, payload_bytes)
3. Use `hmac.compare_digest()` for constant-time comparison (prevents timing attacks)
4. Return 401 Unauthorized if invalid

**Event Handlers:**
| Event | Handler | Purpose |
|---|---|---|
| `installation` | `_handle_installation_event()` | App installed/uninstalled |
| `installation_repositories` | `_handle_installation_repositories_event()` | Repo access changed |
| `pull_request` | `_handle_pull_request_event()` | External PR activity |
| `push` | `_handle_push_event()` | Code pushed to branches |

**Response:** Always 202 Accepted (webhook dispatched asynchronously)

**Non-Blocking Dispatch:**
```python
# Fire-and-forget: return 202 immediately
# Handler runs in background with exception callbacks for logging
dispatch_task = asyncio.create_task(webhook_service.dispatch_event(event_type, payload))
dispatch_task.add_done_callback(lambda t: _log_dispatch_task_exception(t, event_type, delivery_id))
```

### 2.3 PR Creation with Idempotency

**Service Method:** `GitHubService.get_or_create_pr()`

**Features:**
- Checks if PR already exists with same head/base branches
- If exists: returns existing PR URL
- If not exists: creates new PR
- Handles race conditions gracefully (if "already exists" error occurs, re-fetches and returns existing PR)

**Labels Support:**
- Configured via `GITHUB_COMPLETION_PR_LABELS` env var
- Applied via Issues API (labels not supported in PR creation endpoint)

**PR Creation Payload:**
```json
{
  "title": "AI: <agent_branch>",
  "head": "krum/agent/<sandbox_id>",
  "base": "main",
  "body": "Created by Krum agent..."
}
```

### 2.4 Configuration (krum-backend)

**New Settings (in `app/core/config.py`):**
```python
github_webhook_secret: str = Field(default="")
github_completion_pr_base_branch: str = Field(default="main")
github_completion_pr_labels: list[str] = Field(default=["ai-generated", "agent-completion"])
sandbox_cleanup_queue_name: str = Field(default="sandbox_destruction")
```

**Environment Variables:**
```bash
GITHUB_WEBHOOK_SECRET=<secret>
GITHUB_COMPLETION_PR_BASE_BRANCH=main
GITHUB_COMPLETION_PR_LABELS='["ai-generated","agent-completion"]'
SANDBOX_CLEANUP_QUEUE_NAME=sandbox_destruction
```

---

## 3. Code Quality Improvements (14 Fixes)

Phase 5 implementation revealed and fixed 14 code quality issues:

### Race Conditions & Atomicity (3 fixes)
1. **Completion Status TOCTOU** — Made `mark_as_complete()` atomic with `WHERE completion_status IS NULL`
2. **PR Creation Race** — Graceful handling when PR "already exists" error occurs (re-fetch + return)
3. **GitHub API 403 Handling** — Treat 403 (permission denied) same as 401 (auth error)

### Exception Handling & Logging (4 fixes)
4. **Webhook Task Exception Loss** — Added exception callback to fire-and-forget dispatch task
5. **Logger.exception Misuse** — Fixed incorrect `exc_info=e` parameter in logger.exception()
6. **Completion Callback Error Handling** — Passthrough HTTPException to prevent wrapping as 500
7. **Sandbox Service Errors** — Update DB record on error before raising (prevents orphan records)

### GitHub API Issues (2 fixes)
8. **PR Labels Not Supported** — Removed labels from PR endpoint, added via Issues API
9. **Webhook Secret Validation** — Changed missing-secret behavior from silent acceptance to fail-closed

### Code Structure & Safety (5 fixes)
10. **Mutable Default Arguments** — Changed dict default to callable lambda in ProjectSandboxModel
11. **Duplicate Method Definition** — Removed duplicate `reset()` method in CircuitBreakerState
12. **Test Assertion Logic** — Changed conditional mocks to unconditional assertions
13. **Missing Service Context** — Wrapped GitHubService in try/finally for proper cleanup
14. **Idempotency Docstring** — Updated completion callback docs to reflect graceful degradation

**Verification:** All 14 fixes applied across 11 files with zero syntax/type errors

---

## 4. Complete Request Flow

### 4.1 User Request → Sandbox Execution → PR Creation

```
1. USER SUBMITS REQUEST (from krum-ui)
   POST /api/v1/projects/{project_id}/threads
   {
     "instruction": "Add dark mode toggle to settings page",
     "base_branch": "main"
   }

2. FASTAPI VALIDATES & CREATES SANDBOX
   └─ AuthService: Verify user owns project
   └─ ProjectService: Fetch project details
   └─ GitHubService: Request installation token (1 hour lifetime)
   └─ SandboxService: Create Daytona sandbox
   └─ SandboxRepository: Store sandbox record in DB (status: RUNNING)

3. FASTAPI INJECTS ENVIRONMENT
   The sandbox receives these env vars (and nothing else):
   
   GITHUB_TOKEN=ghs_install_token_1234567890...
   REPO_OWNER=myorg
   REPO_NAME=myrepo
   BASE_BRANCH=main
   AGENT_BRANCH=krum/agent/sandbox-abc123
   SANDBOX_ID=sandbox-abc123

4. FASTAPI SIGNALS LANGGRAPH AGENT
   POST https://langgraph-server/threads/{thread_id}/runs
   {
     "assistant_id": "programmer",
     "input": {
       "sandbox_id": "sandbox-abc123",
       "instruction": "Add dark mode toggle...",
       "agent_branch": "krum/agent/sandbox-abc123"
     }
   }

5. LANGGRAPH AGENT EXECUTES (inside sandbox)
   ├─ git clone https://github.com/myorg/myrepo
   ├─ git checkout -b krum/agent/sandbox-abc123 main
   ├─ [AI modifies files]
   ├─ git add .
   ├─ git commit -m "...by Krum Agent"
   ├─ git push origin krum/agent/sandbox-abc123
   └─ Return exit_code: 0, output: "..."

6. AGENT SIGNALS COMPLETION TO FASTAPI
   POST /api/v1/internal/completion-callback
   X-Service-Key: <api_key>
   {
     "sandbox_id": "sandbox-abc123",
     "exit_code": 0,
     "agent_output": "Changes committed successfully"
   }

7. FASTAPI CREATES PR
   POST /repos/myorg/myrepo/pulls
   {
     "title": "AI: Add dark mode toggle",
     "head": "krum/agent/sandbox-abc123",
     "base": "main",
     "body": "..."
   }
   └─ Handles idempotency (no duplicate PRs on retry)
   └─ Adds labels via Issues API

8. FASTAPI UPDATES DATABASE
   UPDATE project_sandboxes
   SET completion_status = 'success',
       pr_url = 'https://github.com/myorg/myrepo/pull/42',
       completed_at = NOW()
   WHERE sandbox_id = 'sandbox-abc123'
   AND completion_status IS NULL  ← Atomic!

9. FASTAPI QUEUES CLEANUP
   queue_sandbox_destruction(sandbox_id, queue_name)
   └─ Returns immediately (202 Accepted for webhook, 200 for callback)
   └─ Cleanup happens in background workers

10. FRONTEND SHOWS RESULT
    LangGraph stream updates with completion state
    User clicks "View PR" → Navigates to GitHub
```

### 4.2 Webhook Flow

```
GITHUB → POST /github/webhook
         with X-Hub-Signature-256: sha256=<hmac>

1. FASTAPI VALIDATES SIGNATURE
   └─ Extracts signature, computes HMAC-SHA256
   └─ Uses hmac.compare_digest() (constant-time)
   └─ Returns 401 if invalid

2. FASTAPI RETURNS 202 ACCEPTED IMMEDIATELY
   └─ Webhook handler dispatched asynchronously
   └─ Exception callback logs any errors

3. EVENT HANDLER EXECUTES IN BACKGROUND
   ├─ installation → Update DB install status
   ├─ installation_repositories → Refresh repo access
   ├─ pull_request → Handle merged/closed events
   └─ push → Update branch state

4. MONITORING
   └─ Structured logging with delivery_id, event_type
   └─ GitHub webhook history shows delivery status
```

---

## 5. Manual Testing Guide

### 5.1 Prerequisites

**Backend Setup:**
```bash
# Clone and setup
cd krum-backend
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -e .

# Copy env template
cp .env.example .env
# Edit .env with:
# - DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/krum
# - GITHUB_WEBHOOK_SECRET=test_secret_for_local_testing
# - GITHUB_APP_ID=<from GitHub settings>
# - GITHUB_APP_PRIVATE_KEY=<from GitHub settings>
# - DAYTONA_API_KEY=<your_key>

# Run migrations
python -m alembic upgrade head

# Start backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

**Database:**
```bash
# PostgreSQL (via Docker)
docker run --name krum-postgres \
  -e POSTGRES_PASSWORD=password \
  -e POSTGRES_DB=krum \
  -p 5432:5432 \
  postgres:15
```

**Optional Testing Repos:**
- Create a private test repo in Orydle org for webhook testing
- Add Krum GitHub App to this repo

### 5.2 Test 1: Health Check

**Verify backend is running:**
```bash
curl -X GET http://localhost:8000/health
# Expected: 200 OK
```

### 5.3 Test 2: Webhook Signature Validation

**Valid Signature:**
```bash
# Generate valid HMAC
PAYLOAD='{"action":"opened","installation":{"id":12345}}'
SECRET="test_secret_for_local_testing"

# Python
python3 << 'EOF'
import hmac
import hashlib
payload = b'{"action":"opened","installation":{"id":12345}}'
secret = b"test_secret_for_local_testing"
sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
print(f"sha256={sig}")
EOF

# Then send:
curl -X POST http://localhost:8000/github/webhook \
  -H "Content-Type: application/json" \
  -H "X-Hub-Signature-256: sha256=<output_from_above>" \
  -H "X-GitHub-Event: installation" \
  -H "X-GitHub-Delivery: 12345-67890" \
  -d '{"action":"opened","installation":{"id":12345}}'

# Expected: 202 Accepted
```

**Invalid Signature:**
```bash
curl -X POST http://localhost:8000/github/webhook \
  -H "Content-Type: application/json" \
  -H "X-Hub-Signature-256: sha256=invalid_signature_here" \
  -H "X-GitHub-Event: installation" \
  -H "X-GitHub-Delivery: 12345-67890" \
  -d '{"action":"opened","installation":{"id":12345}}'

# Expected: 401 Unauthorized
```

### 5.4 Test 3: Completion Callback

**Test successful completion:**
```bash
# First create a sandbox in your test project
# Then signal completion:

curl -X POST http://localhost:8000/api/v1/internal/completion-callback \
  -H "Content-Type: application/json" \
  -H "X-Service-Key: <your_internal_service_key>" \
  -d '{
    "sandbox_id": "sandbox-abc123",
    "exit_code": 0,
    "agent_output": "Changes applied successfully"
  }'

# Expected: 200 OK with response:
# {
#   "completion_status": "success",
#   "pr_url": "https://github.com/...",
#   "message": "..."
# }
```

**Test idempotency (call twice):**
```bash
# Call the same request twice with identical sandbox_id
# First call: 200 with PR creation
# Second call: 200 with same PR URL (no duplicate created)
```

**Test failure case:**
```bash
curl -X POST http://localhost:8000/api/v1/internal/completion-callback \
  -H "Content-Type: application/json" \
  -H "X-Service-Key: <your_internal_service_key>" \
  -d '{
    "sandbox_id": "sandbox-abc123",
    "exit_code": 1,
    "agent_output": "Error occurred"
  }'

# Expected: 200 OK with:
# {
#   "completion_status": "failure",
#   "pr_url": null,
#   "message": "..."
# }
```

### 5.5 Test 4: Integration with krum-ui

**Start krum-ui (in separate terminal):**
```bash
# Clone and setup
cd krum-ui
npm install
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

**From krum-ui:**
1. Login via GitHub OAuth
2. Create a new project
3. Select a repository you have access to
4. Submit an instruction
5. Observe:
   - Sandbox creation in backend logs
   - Agent execution in LangGraph stream
   - Completion callback in backend logs
   - PR created in GitHub repository

**Verify in backend logs:**
```
[INFO] SandboxService: Created sandbox sandbox-abc123
[INFO] GitHubService: Creating PR on myorg/myrepo
[INFO] CompletionCallback: Sandbox sandbox-abc123 completed with status=success
[INFO] SandboxRepository: Marked sandbox as complete, PR URL = https://github.com/...
```

### 5.6 Test 5: Circuit Breaker (LangGraph Resilience)

**Run unit test:**
```bash
pytest tests/unit/test_langgraph_service.py::test_circuit_breaker_opens_after_threshold -v

# Expected output:
# test_circuit_breaker_opens_after_threshold PASSED
```

This verifies that the circuit breaker opens after 5 consecutive failures, preventing cascading LangGraph failures.

### 5.7 Load Testing (Optional)

**Simulate rapid completion callbacks:**
```bash
for i in {1..10}; do
  curl -X POST http://localhost:8000/api/v1/internal/completion-callback \
    -H "Content-Type: application/json" \
    -H "X-Service-Key: <key>" \
    -d "{\"sandbox_id\": \"sandbox-$i\", \"exit_code\": 0}"
  sleep 0.1
done
```

**Monitor:**
- Database connection pool utilization
- Async task queue depth
- Response latency (should remain < 100ms)

---

## 6. Deployment Checklist

### 6.1 Pre-Deployment Validation

- [ ] All 14 code quality fixes applied (grep for fix markers in git log)
- [ ] Unit tests passing: `pytest tests/unit/ -q`
- [ ] Circuit breaker test passing: `pytest tests/unit/test_langgraph_service.py::test_circuit_breaker_opens_after_threshold`
- [ ] Code linting: `flake8 app/ tests/`
- [ ] Type checking: `mypy app/`
- [ ] No uncommitted changes: `git status`

### 6.2 Database Migration

```bash
# On production database:
psql -f db/migrations/20260316120000_add_completion_fields_to_sandboxes.sql

# Verify new columns exist:
psql -c "\d project_sandboxes" | grep -E "completion_|pr_url"
```

### 6.3 GitHub App Configuration

1. Go to: https://github.com/settings/apps/krum
2. Navigate to **Webhook** section
3. Set **Webhook URL**: `https://your-domain/github/webhook`
4. Set **Webhook secret**: (store in `GITHUB_WEBHOOK_SECRET` env var)
5. Subscribe to events:
   - ✅ Repositories (Repository data)
   - ✅ Installation (App installation)
   - ✅ Installation repositories (App installation repositories)
   - ✅ Pull requests (Pull request)
   - ✅ Pushes (Push)
6. Click **Save changes**

### 6.4 Environment Variables

Set on production server:
```bash
# Database (existing)
DATABASE_URL=postgresql+asyncpg://user:pass@db:5432/krum

# GitHub (existing + new)
GITHUB_APP_ID=123456
GITHUB_APP_PRIVATE_KEY=-----BEGIN RSA PRIVATE KEY-----...
GITHUB_WEBHOOK_SECRET=whsec_xxxxxxxxxxxxx  # NEW

# PR defaults (new)
GITHUB_COMPLETION_PR_BASE_BRANCH=main
GITHUB_COMPLETION_PR_LABELS='["ai-generated","agent-completion"]'

# Background jobs (new)
SANDBOX_CLEANUP_QUEUE_NAME=sandbox_destruction

# Existing
DAYTONA_API_KEY=...
SECRET_KEY=...
REDIS_URL=...
```

### 6.5 Application Startup

```bash
# Restart FastAPI
systemctl restart krum-backend

# Verify health
curl https://your-domain/health

# Tail logs (watch for startup errors)
journalctl -u krum-backend -f
```

### 6.6 Post-Deployment Smoke Tests

- [ ] POST to `/github/webhook` with valid signature → 202 Accepted
- [ ] POST to `/github/webhook` with invalid signature → 401 Unauthorized
- [ ] Create sandbox via UI → Logs show "Created sandbox..."
- [ ] Complete sandbox → Completion callback received
- [ ] PR created in GitHub → Contains correct branch, title, labels
- [ ] Verify no orphan sandboxes left in DB after cleanup
- [ ] Monitor webhook deliveries in GitHub App webhook history (all green)

---

## 7. Debugging & Monitoring

### 7.1 Structured Logging

**Search logs for specific operations:**
```bash
# All webhook events for a delivery
grep "X-GitHub-Delivery: 12345-67890" logs/app.log

# All sandbox lifecycle events
grep "SandboxService" logs/app.log

# All GitHub API errors
grep "GitHubService" logs/app.log | grep -E "ERROR|Exception"

# Completion callbacks
grep "completion-callback" logs/app.log
```

### 7.2 Database Queries for Monitoring

```sql
-- Sandboxes in progress
SELECT sandbox_id, status, created_at FROM project_sandboxes 
WHERE status = 'RUNNING' AND created_at > NOW() - INTERVAL '1 hour';

-- Recently completed sandboxes
SELECT sandbox_id, completion_status, pr_url, completed_at FROM project_sandboxes 
WHERE completion_status IS NOT NULL 
ORDER BY completed_at DESC LIMIT 10;

-- Orphan sandboxes (should be empty)
SELECT sandbox_id, created_at FROM project_sandboxes 
WHERE status = 'RUNNING' AND created_at < NOW() - INTERVAL '2 hours';

-- PR creation success rate
SELECT 
  completion_status,
  COUNT(*) as count,
  ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM project_sandboxes WHERE completion_status IS NOT NULL), 2) as percentage
FROM project_sandboxes 
WHERE completion_status IS NOT NULL
GROUP BY completion_status;
```

### 7.3 GitHub API Rate Limiting

**Monitor rate limits:**
```bash
# View current rate limit status
curl -H "Authorization: Bearer <token>" \
  https://api.github.com/rate_limit | jq '.rate_limit'

# Expected: 5000 requests/hour for OAuth apps
```

**If getting 403 errors:** Check that installation token is being refreshed (1 hour TTL) and hasn't expired.

### 7.4 Common Issues & Solutions

| Symptom | Cause | Solution |
|---|---|---|
| Webhook returns 401 | Invalid HMAC signature | Verify webhook secret matches in GitHub settings and .env |
| Completion callback returns 404 | Sandbox not found in DB | Check sandbox_id is correct and was actually created |
| PR not created | GitHub auth token expired | Verify token refresh logic (should be < 1 hour old) |
| Duplicate PRs created | Idempotency not working | Check database `WHERE completion_status IS NULL` clause |
| Sandbox never cleaned up | Background worker not running | Verify `workers/` tasks are being executed |

---

## 8. Known Limitations

### 8.1 Test Environment Limitations

**Integration Tests Requiring Real DB:**
- Tests that require actual database authentication currently fail in isolated test environments
- Workaround: Run integration tests against staging database or skip in CI
- Future: Implement in-memory test database fixture

### 8.2 Deferred Features

| Feature | Status | Timeline |
|---|---|---|
| ProjectModel github_owner/repo_name fields | ⏳ Planned | Phase 6 |
| Background queue integration (Redis/Celery) | ⏳ Placeholder | Phase 6 |
| Webhook retry with dead-letter queue | ⏳ Planned | Phase 6 |
| Production test suite with mocked GitHub API | ⏳ Planned | Phase 6 |

### 8.3 GitHub API Quirks

- **PR Labels:** Cannot be applied at creation time; must be added separately via Issues API
- **PR Permissions:** Requires `repos:write` scope on installation token
- **Webhook Retries:** GitHub retries failed webhooks; idempotency is critical

---

## Code Review Checklist for Teammates

When reviewing this implementation:

1. **Architecture** ✅
   - [ ] Completion callback properly validates service key
   - [ ] Webhook signature validation uses constant-time comparison
   - [ ] Fire-and-forget pattern used for webhook dispatch

2. **Database** ✅
   - [ ] Atomic `WHERE completion_status IS NULL` prevents race conditions
   - [ ] Migration ran successfully on target database
   - [ ] Indexes created for performance

3. **Error Handling** ✅
   - [ ] All 14 fixes properly applied
   - [ ] No silent failures (proper logging/callbacks)
   - [ ] Graceful degradation for missing repo metadata

4. **Testing** ✅
   - [ ] Unit circuit breaker test passes
   - [ ] Idempotency tested with duplicate requests
   - [ ] Signature validation rejects invalid HMAC

5. **Security** ✅
   - [ ] Service key required for internal callback
   - [ ] Webhook secret validated on every request
   - [ ] No long-lived credentials exposed

6. **Integration with krum-ui** ✅
   - [ ] Frontend can stream agent state via LangGraph
   - [ ] Completion signal properly triggers PR creation
   - [ ] User sees PR link after completion

---

**Questions or Issues?** Open an issue in [krum-backend](https://github.com/OrydleAI/krum-backend) with "Phase 5" label.
