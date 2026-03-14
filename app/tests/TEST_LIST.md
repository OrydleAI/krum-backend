# krum-backend Test List

> Status key: `active` | `quarantined` | `legacy-compat`

---

## Unit Tests

| File | Purpose / Behaviour Covered | Run Tag | Status |
|------|----------------------------|---------|--------|
| `unit/test_sandbox_cache.py` | In-memory TTL cache: get/set/invalidate/stats, expired-entry eviction | `unit` | active |
| `unit/test_sandbox_cleanup_worker.py` | Worker strict mode: idle sandbox auto-stop, active-terminal skip, pending-deletion message retention | `unit` | active |
| `unit/test_sandbox_state_normalization.py` | `_normalize_state()` maps all Daytona state strings to canonical DB states | `unit` | active |
| `unit/test_circuit_breaker.py` | `_is_circuit_broken()` threshold, cooldown, expiry reset, missing-timestamp safety | `unit` | active |
| `test_arch_normalization.py` | `normalize_arch_canvas_data()` – empty/malformed/legacy-edge inputs | `unit` | active |

---

## Service Tests

| File | Purpose / Behaviour Covered | Run Tag | Status |
|------|----------------------------|---------|--------|
| `service/test_thread_service.py` | Thread create (single-latest invariant), ownership guard, update_latest_thread cross-project guard | `service` | active |
| `service/test_project_service.py` | Project create/read/delete/update ownership; soft-delete schedules background sandbox task | `service` | active |
| `service/test_sandbox_service.py` | Cache-hit fast path (0 Daytona calls), stopped → auto-start path, circuit-breaker trip | `service` | active |

---

## API Tests

| File | Purpose / Behaviour Covered | Run Tag | Status |
|------|----------------------------|---------|--------|
| `api/test_tools_routes.py` | `/execute` response shape, 422 validation, 500 on service exception, project_id forwarding | `api` | active |
| `api/test_project_routes.py` | Auth guard (401), create/delete/list contracts, thread create ownership 404 | `api` | active |
| `test_arch_routes.py` | Arch GET/PUT contracts: ETag, 409 conflict payload, 404 ownership, empty-payload normalisation | `api` | active |
| `test_health.py` | Health and readiness endpoint shape | `api` | active |

---

## Integration Tests (require test DB)

| File | Purpose / Behaviour Covered | Run Tag | Status |
|------|----------------------------|---------|--------|
| *(planned)* `integration/test_project_repository.py` | Project CRUD via asyncpg against ephemeral test DB | `integration` | planned |
| *(planned)* `integration/test_thread_repository.py` | Thread ordering and is_latest DB constraint | `integration` | planned |

---

## External / Opt-in Tests

| File | Purpose / Behaviour Covered | Run Tag | Status |
|------|----------------------------|---------|--------|
| `test_execute_integration.py` | Real sandbox execute via live backend (requires project_id=87 + running sandbox) | `external` | quarantined |

---

## Run Commands

```bash
# Fast (unit + service + api) – default PR gate
.venv/Scripts/python -m pytest app/tests/ -m "unit or service or api" -v

# Unit only
.venv/Scripts/python -m pytest app/tests/ -m unit -v

# Service only
.venv/Scripts/python -m pytest app/tests/ -m service -v

# API only
.venv/Scripts/python -m pytest app/tests/ -m api -v

# Integration (requires local DB)
.venv/Scripts/python -m pytest app/tests/ -m integration -v

# External sandbox tests (opt-in)
.venv/Scripts/python -m pytest app/tests/test_execute_integration.py -v -s
```
