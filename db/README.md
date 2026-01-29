# Database Migrations

Database migrations managed by **dbmate**.

## Common Commands

```bash
cd db

# Create migration
dbmate new migration_name

# Apply migrations
dbmate up

# Rollback last migration
dbmate down

# Check status
dbmate status
```

## Migration File Format

```sql
-- migrate:up
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- migrate:down
DROP TABLE IF EXISTS users;
```

See [docs/DB_MIGRATIONS.md](../docs/DB_MIGRATIONS.md) for full documentation.
