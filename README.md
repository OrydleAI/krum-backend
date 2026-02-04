# KRUM Backend

Production-grade FastAPI backend with clean architecture.

> **📋 Migration in Progress**: This backend is being integrated as the single source of truth for all business logic, replacing Next.js server-side operations. See [Migration Plan](../docs/MIGRATION_PLAN_NEXTJS_FASTAPI.md) for details.

## Architecture Role

- **All business logic** - Projects, threads, sandboxes CRUD
- **Authorization** - Validates NextAuth sessions, checks permissions
- **Daytona integration** - All sandbox operations (Python SDK)
- **Database writes** - Single source of truth for state mutations
- **Next.js is BFF only** - Forwards requests here, handles identity via NextAuth

## Tech Stack

- **FastAPI** - Async web framework
- **PostgreSQL** - Database (Neon-compatible)
- **SQLAlchemy 2.0** - Async ORM
- **Pydantic v2** - Data validation
- **dbmate** - SQL migrations
- **Daytona SDK** - Cloud sandbox management
- **pytest** - Testing

## Quick Start

```bash
# Setup
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# Configure
cp .env.example .env
# Edit .env with your database URL and Daytona API key

# Migrate
cd db && dbmate up

# Run
uvicorn app.main:app --reload
```

## Environment Variables

```bash
# Required
DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/krum
SECRET_KEY=your-secret-key

# Daytona (for sandbox features)
DAYTONA_API_KEY=your-daytona-api-key
DAYTONA_API_URL=https://app.daytona.io/api
DAYTONA_TARGET=us
DAYTONA_DEFAULT_SNAPSHOT=daytonaio/ai-starter:latest
```

## Project Structure

```
app/
├── core/           # Config, logging, security
├── api/v1/         # HTTP routes
├── domain/         # Business logic (pure Python)
├── services/       # Use-case orchestration
├── repositories/   # Data access
├── infrastructure/ # External integrations (Daytona, DB)
├── schemas/        # Pydantic models
└── tests/          # Test suite

db/migrations/      # SQL migrations (dbmate)
```

## API Endpoints

### Auth
- `POST /api/v1/auth/register` - Register new user
- `POST /api/v1/auth/login` - Login user
- `POST /api/v1/auth/refresh` - Refresh tokens
- `GET /api/v1/auth/me` - Get current user

### Projects
- `GET /api/v1/projects?limit=8&offset=0` - List user projects (paginated)
- `POST /api/v1/projects` - Create project
- `DELETE /api/v1/projects/{id}` - Delete project (async background task for sandbox)

### Threads
- `GET /api/v1/projects/{id}/threads?limit=8&offset=0` - List project threads (paginated)
- `POST /api/v1/projects/{id}/threads` - Create thread
- `PUT /api/v1/projects/{id}/latest-thread` - Update latest thread

### Sandboxes
- `POST /api/v1/sandboxes/{project_id}` - Create sandbox for project
- `GET /api/v1/sandboxes/{project_id}` - Get sandbox status
- `GET /api/v1/sandboxes/{project_id}/info` - Get detailed sandbox info
- `POST /api/v1/sandboxes/{project_id}/start` - Start sandbox
- `POST /api/v1/sandboxes/{project_id}/stop` - Stop sandbox
- `DELETE /api/v1/sandboxes/{project_id}` - Delete sandbox
- `GET /api/v1/sandboxes/{project_id}/files` - List files
- `GET /api/v1/sandboxes/{project_id}/files/read` - Read file
- `POST /api/v1/sandboxes/{project_id}/files/write` - Write file
- `DELETE /api/v1/sandboxes/{project_id}/files` - Delete file
- `POST /api/v1/sandboxes/{project_id}/files/folder` - Create folder
- `POST /api/v1/sandboxes/{project_id}/execute` - Execute command
- `POST /api/v1/sandboxes/{project_id}/run-code` - Run code
- `GET /api/v1/sandboxes/{project_id}/preview/{port}` - Get preview link

## Commands

```bash
# Development
uvicorn app.main:app --reload

# Testing
pytest
pytest --cov=app

# Migrations
cd db
dbmate new migration_name
dbmate up
dbmate down

# Code Quality
black app/
ruff check app/
mypy app/
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md) - Detailed system design
- [Database Migrations](db/README.md) - dbmate guide

## Architecture Principles

See [.github/copilot-instructions.md](.github/copilot-instructions.md) for coding standards and layer responsibilities.
