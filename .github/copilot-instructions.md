---
applyTo: 'krum-backend/**'
---

# KRUM Backend - Copilot Instructions

## Layer Separation Rules

- **API routes** (`app/api/v1/*/routes.py`): Handle HTTP only. Use Pydantic schemas. Inject `DBSessionDep`, `CurrentUserDep`. Delegate immediately to services. Never contain business logic.
- **Services** (`app/services/`): Orchestrate use-cases. Coordinate repositories and domain. Manage transactions. Never import FastAPI types.
- **Domain** (`app/domain/*/`): Pure Python - zero framework imports. Business entities, value objects, rules only.
- **Repositories** (`app/repositories/`): Convert between domain entities and ORM models. Query database only. All async methods.
- **Infrastructure** (`app/infrastructure/`): Database connections, ORM models, external clients. Models inherit from `Base`, represent tables only.

## Naming Conventions

- ORM Models: `UserModel` in `infrastructure/db/models/`
- Domain Entities: `User` in `domain/users/`
- API Schemas: `UserCreate`, `UserUpdate`, `UserResponse` in `schemas/`
- Services: `UserService` in `services/`
- Repositories: `UserRepository` in `repositories/`

## Database & Migrations

- Use **dbmate** for migrations, NOT Alembic
- Connection strings: `DATABASE_URL` (async: `postgresql+asyncpg://`) for app, `DATABASE_URL_SYNC` (sync: `postgresql://`) for dbmate
- Create migration: `cd db && dbmate new name`
- Migration format: `-- migrate:up` and `-- migrate:down` sections
- Apply: `dbmate up`

## Feature Implementation Order

1. Migration (`db/migrations/`) - schema
2. ORM model (`infrastructure/db/models/`)
3. Domain entity (`domain/{feature}/entities.py`)
4. Repository (`repositories/`)
5. Service (`services/`)
6. Schemas (`schemas/`)
7. Routes (`api/v1/{feature}/routes.py`)
8. Register router in `api/v1/router.py`
9. Tests

## Dependency Injection

Use type aliases from `app/api/deps.py`:
```python
async def route(db: DBSessionDep, user_id: CurrentUserDep):
```

## Required Patterns

- All code must be async/await
- Use `from app.core.config import settings` for config
- Domain exceptions in `domain/*/exceptions.py`
- API raises `HTTPException`
- Tests use fixtures: `db_session`, `client`, `async_client`
- Convert at boundaries: Domain Entity ⟷ ORM Model ⟷ Pydantic Schema

## Never Do

- Business logic in API routes
- FastAPI imports in domain
- ORM models in services/domain
- Direct DB access from API
- Circular dependencies between layers
- Hardcoded config values
- Mix sync/async code

## Commands

- Run: `uvicorn app.main:app --reload`
- Test: `pytest` or `pytest --cov=app`
- Format: `black app/`
- Lint: `ruff check app/`
