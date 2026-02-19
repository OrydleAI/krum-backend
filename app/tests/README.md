# krum-backend – Test Suite README

## Test List

See [TEST_LIST.md](./TEST_LIST.md) for the full inventory of test suites, run tags, and status.

---

## Overview

This test suite validates the correctness of `krum-backend`'s business logic,
service workflows, and API contracts. Tests are organised in four layers that
mirror the clean-architecture layers of the application itself.

```
app/tests/
├── unit/          Pure logic tests – no IO, no DB, no async deps
├── service/       Business workflow tests with mocked repositories
├── api/           Route contract tests with mocked services
├── factories.py   Shared factory helpers (make_project, make_sandbox, …)
├── conftest.py    Session-scoped DB fixtures (used by integration tests)
├── TEST_LIST.md
└── README.md  ← you are here
```

---

## Test Philosophy

> **Tests should express what the code is *intended* to do, not just
> mirror what it currently does.**

- Every test describes a *behaviour* in its name (e.g. `test_raises_not_found_when_project_not_owned`).
- Tests use the **Arrange → Act → Assert** pattern with comments separating each section.
- Mocks are injected via pytest fixtures or `monkeypatch`, never via global patching.
- No test shares mutable state with another test (each fixture is function-scoped by default).

---

## Pytest Markers

| Marker | Meaning | When it runs |
|--------|---------|-------------|
| `unit` | Pure functions/classes, no IO | PR gate (fast) |
| `service` | Service layer with mocked repos | PR gate (fast) |
| `api` | Route contracts with mocked services | PR gate (fast) |
| `integration` | Requires ephemeral PostgreSQL test DB | Branch/nightly |
| `external` | Requires live Daytona sandbox | Manual opt-in only |

---

## Running Tests

### Prerequisites

```bash
# Install project with dev dependencies using the project venv
.venv/Scripts/pip install -e ".[dev]"
```

### Fast suite (unit + service + api) – runs on every PR

```bash
.venv/Scripts/python -m pytest app/tests/ -m "unit or service or api" -v
```

### Individual layers

```bash
.venv/Scripts/python -m pytest app/tests/ -m unit -v
.venv/Scripts/python -m pytest app/tests/ -m service -v
.venv/Scripts/python -m pytest app/tests/ -m api -v
```

### Integration (requires test DB)

```bash
.venv/Scripts/python -m pytest app/tests/ -m integration -v
```

### Coverage report

```bash
.venv/Scripts/python -m pytest app/tests/ -m "unit or service or api" --cov=app --cov-report=term-missing
```

---

## Adding New Tests

1. Choose the right layer (`unit/`, `service/`, or `api/`).
2. Use factory helpers from `factories.py` instead of constructing models by hand.
3. Mark the test with the appropriate pytest marker (`@pytest.mark.unit`, etc.).
4. Name the test: `test_<verb>_<subject>_when_<condition>`.
5. Add a one-line docstring describing the *intended behaviour*.
6. Update `TEST_LIST.md`.

---

## CI Stage Map

| Stage | Marker expression | Trigger |
|-------|------------------|---------|
| Stage A (PR) | `unit or service or api` | On every PR |
| Stage B (nightly) | `integration` | Branch merge / nightly |
| Stage C (manual) | `external` | Manually triggered |
