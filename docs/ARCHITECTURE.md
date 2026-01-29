# KRUM Backend - Architecture Documentation

## 🏛️ System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         HTTP Requests                            │
└────────────────────────────┬────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────┐
│                     FastAPI Application                          │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  Middleware Layer                                         │  │
│  │  - CORS                                                   │  │
│  │  - Request Logging                                        │  │
│  │  - Error Handling                                         │  │
│  │  - Authentication (JWT)                                   │  │
│  └──────────────────────────────────────────────────────────┘  │
└────────────────────────────┬────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────┐
│                         API Layer                                │
│  /api/v1/                                                        │
│  ├── health/          (Health checks)                            │
│  ├── auth/            (Authentication - TODO)                    │
│  ├── users/           (User management - TODO)                   │
│  ├── projects/        (Project management - TODO)                │
│  └── workflows/       (Workflow orchestration - TODO)            │
│                                                                   │
│  Responsibilities:                                               │
│  - HTTP request/response handling                                │
│  - Input validation (Pydantic)                                   │
│  - Authentication checks                                         │
│  - Call services (delegate business logic)                       │
└────────────────────────────┬────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────┐
│                      Services Layer                              │
│  - UserService                                                   │
│  - ProjectService                                                │
│  - WorkflowService                                               │
│                                                                   │
│  Responsibilities:                                               │
│  - Orchestrate use-cases                                         │
│  - Coordinate domain logic                                       │
│  - Manage transactions                                           │
│  - Emit domain events                                            │
└──────────────┬─────────────────────────────┬────────────────────┘
               │                             │
               │                             │
    ┌──────────▼──────────┐      ┌──────────▼──────────┐
    │   Domain Layer      │      │  Repositories       │
    │                     │      │                     │
    │  Pure Business      │      │  Data Access        │
    │  Logic              │      │  Abstraction        │
    │                     │      │                     │
    │  - Entities         │      │  - UserRepo         │
    │  - Value Objects    │      │  - ProjectRepo      │
    │  - Domain Events    │      │  - WorkflowRepo     │
    │  - Business Rules   │      │                     │
    │                     │      │  Converts between:  │
    │  NO FRAMEWORK       │      │  Domain ⟷ Models   │
    │  DEPENDENCIES       │      │                     │
    └─────────────────────┘      └──────────┬──────────┘
                                            │
                             ┌──────────────▼──────────────┐
                             │  Infrastructure Layer       │
                             │                             │
                             │  Database (PostgreSQL)      │
                             │  - Async SQLAlchemy         │
                             │  - Connection pooling       │
                             │  - ORM Models               │
                             │                             │
                             │  External Services          │
                             │  - LangGraph (TODO)         │
                             │  - Daytona (TODO)           │
                             │  - Redis (TODO)             │
                             │  - S3/Storage (TODO)        │
                             └─────────────────────────────┘
```

## 🔄 Request Flow

```
1. Client Request
   ↓
2. FastAPI Middleware
   - CORS validation
   - Request logging
   - JWT authentication
   ↓
3. API Route Handler
   - Parse request (Pydantic)
   - Validate input
   - Extract dependencies (DB session, user)
   ↓
4. Service Layer
   - Orchestrate business logic
   - Call repositories
   - Apply domain rules
   - Manage transactions
   ↓
5. Repository Layer
   - Fetch/persist data
   - Convert models ⟷ entities
   ↓
6. Database
   - Execute queries
   - Return results
   ↓
7. Response
   - Serialize to Pydantic schema
   - Return JSON to client
```

## 📦 Layer Responsibilities

### 1. API Layer (`app/api/`)
**Purpose:** HTTP interface to the application

**Responsibilities:**
- Handle HTTP requests/responses
- Validate input via Pydantic schemas
- Authenticate/authorize requests
- Delegate to services
- Format responses

**Rules:**
- ❌ NO business logic
- ❌ NO direct database access
- ✅ Thin controllers
- ✅ Dependency injection

**Example:**
```python
@router.post("/users", response_model=UserResponse)
async def create_user(
    user_data: UserCreate,
    db: DBSessionDep,
    service: UserService = Depends(get_user_service)
):
    user = await service.create_user(user_data)
    return user
```

### 2. Services Layer (`app/services/`)
**Purpose:** Orchestrate use-cases and business workflows

**Responsibilities:**
- Implement application use-cases
- Coordinate between repositories
- Apply business logic (via domain)
- Manage transactions
- Emit domain events

**Rules:**
- ❌ NO HTTP concerns
- ❌ NO ORM models (use domain entities)
- ✅ Transaction management
- ✅ Coordinate multiple repos

**Example:**
```python
class UserService:
    def __init__(self, user_repo: UserRepository):
        self.user_repo = user_repo
    
    async def create_user(self, data: UserCreate) -> User:
        # Validate via domain
        user = User.create(email=data.email, ...)
        
        # Persist via repository
        saved_user = await self.user_repo.create(user)
        
        # Emit event
        await event_bus.emit(UserCreated(user_id=saved_user.id))
        
        return saved_user
```

### 3. Domain Layer (`app/domain/`)
**Purpose:** Pure business logic and rules

**Responsibilities:**
- Define business entities
- Enforce business rules
- Define domain events
- Value objects

**Rules:**
- ❌ NO framework imports (FastAPI, SQLAlchemy, etc.)
- ❌ NO infrastructure concerns
- ✅ Pure Python classes
- ✅ Rich domain models

**Example:**
```python
@dataclass
class User:
    id: UUID
    email: Email  # Value object
    password_hash: str
    
    @classmethod
    def create(cls, email: str, password: str) -> "User":
        # Business rule: email must be valid
        email_vo = Email.create(email)
        
        # Business rule: password must be strong
        if not is_strong_password(password):
            raise WeakPasswordError()
        
        return cls(
            id=uuid4(),
            email=email_vo,
            password_hash=hash_password(password)
        )
```

### 4. Repositories Layer (`app/repositories/`)
**Purpose:** Abstract data access

**Responsibilities:**
- CRUD operations
- Query building
- Convert ORM models ⟷ domain entities
- Hide persistence details

**Rules:**
- ❌ NO business logic
- ❌ NO HTTP concerns
- ✅ Work with domain entities (not ORM models)
- ✅ Database queries only

**Example:**
```python
class UserRepository:
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def get_by_id(self, user_id: UUID) -> User | None:
        result = await self.db.execute(
            select(UserModel).where(UserModel.id == user_id)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None
    
    async def create(self, user: User) -> User:
        model = self._to_model(user)
        self.db.add(model)
        await self.db.flush()
        return self._to_entity(model)
    
    def _to_entity(self, model: UserModel) -> User:
        # Convert ORM model to domain entity
        pass
```

### 5. Infrastructure Layer (`app/infrastructure/`)
**Purpose:** External system integrations

**Responsibilities:**
- Database connections
- External API clients
- File storage
- Message queues
- Caching

**Rules:**
- ✅ Isolate external dependencies
- ✅ Make swappable via interfaces
- ✅ Configuration-driven

## 🔐 Security Architecture

```
┌──────────────────┐
│  Client Request  │
└────────┬─────────┘
         │
    ┌────▼────┐
    │  JWT    │  Bearer Token in Authorization header
    │  Token  │
    └────┬────┘
         │
    ┌────▼────────────────┐
    │  Authentication     │  Validate & decode JWT
    │  Middleware         │
    └────┬────────────────┘
         │
    ┌────▼────────────────┐
    │  Extract User ID    │  From token payload
    └────┬────────────────┘
         │
    ┌────▼────────────────┐
    │  Dependency         │  CurrentUserDep
    │  Injection          │
    └────┬────────────────┘
         │
    ┌────▼────────────────┐
    │  Route Handler      │  Access authenticated user
    └─────────────────────┘
```

## 🗄️ Database Architecture

### Migration Strategy (dbmate)

```
Developer                     Database
    │                            │
    │  1. Create migration       │
    │  $ dbmate new             │
    │                            │
    │  2. Write SQL              │
    │  (migrate:up/down)         │
    │                            │
    │  3. Apply migration        │
    │  $ dbmate up              │
    ├────────────────────────────▶
    │                            │ Execute SQL
    │                            │ Update schema_migrations
    │                            │
    │  4. Application uses       │
    │     async SQLAlchemy       │
    │     (not for migrations)   │
    │                            │
```

**Two Connection Types:**
- **Migrations**: Synchronous (`postgresql://...`) via dbmate
- **Application**: Async (`postgresql+asyncpg://...`) via SQLAlchemy

## 🔄 Background Jobs Architecture (Placeholder)

```
┌─────────────────┐     ┌──────────────┐     ┌─────────────────┐
│  FastAPI App    │────▶│   Message    │────▶│   Worker        │
│                 │     │   Queue      │     │   (Celery/RQ)   │
│  Emit Task      │     │   (Redis)    │     │                 │
└─────────────────┘     └──────────────┘     └─────────────────┘
                                                      │
                                                      │
                                              ┌───────▼────────┐
                                              │  Execute Task  │
                                              │  - Send email  │
                                              │  - Process     │
                                              │  - Workflows   │
                                              └────────────────┘
```

## 🎯 Design Patterns Used

1. **Repository Pattern**: Data access abstraction
2. **Dependency Injection**: Loose coupling
3. **Service Layer**: Business logic orchestration
4. **Domain-Driven Design**: Rich domain models
5. **CQRS** (future): Command/Query separation
6. **Event-Driven** (future): Domain events

## 📈 Scalability Considerations

- ✅ Async I/O throughout
- ✅ Connection pooling
- ✅ Stateless design
- ✅ Background job support
- ✅ Horizontal scaling ready
- 🔜 Caching layer (Redis)
- 🔜 Read replicas
- 🔜 Rate limiting

## 🔗 Integration Points

### LangGraph Integration (TODO)
```python
# app/infrastructure/langgraph/
class LangGraphClient:
    async def run_workflow(self, workflow_id: str, input: dict):
        # Execute LangGraph workflow
        pass
```

### Daytona Integration (TODO)
```python
# app/infrastructure/daytona/
class DaytonaClient:
    async def create_sandbox(self, config: dict):
        # Create Daytona sandbox
        pass
```

## 📝 Adding a New Feature

Follow this order:
1. **Migration** (db schema)
2. **Domain** (business logic)
3. **Model** (ORM)
4. **Repository** (data access)
5. **Service** (orchestration)
6. **Schema** (API contract)
7. **Routes** (HTTP handlers)
8. **Tests** (unit + integration)

## 🎓 Principles Summary

✅ **DO:**
- Keep layers separated
- Use dependency injection
- Write async code
- Test thoroughly
- Document complex logic
- Follow type hints

❌ **DON'T:**
- Mix concerns across layers
- Put business logic in API layer
- Use ORM models in domain
- Access database from API
- Skip tests
- Hardcode configuration

---

This architecture is designed for:
- **Maintainability**: Clear boundaries
- **Testability**: Isolated layers
- **Scalability**: Async + stateless
- **Team collaboration**: Modular structure
- **Long-term growth**: Extensible design
