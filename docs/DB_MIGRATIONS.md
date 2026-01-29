# Database Migrations Guide

Complete guide for managing database migrations with **dbmate**.

## Installation

**macOS (Homebrew):**
```bash
brew install dbmate
```

**Linux:**
```bash
sudo curl -fsSL -o /usr/local/bin/dbmate https://github.com/amacneil/dbmate/releases/latest/download/dbmate-linux-amd64
sudo chmod +x /usr/local/bin/dbmate
```

**Windows (PowerShell):**
```powershell
# Download from: https://github.com/amacneil/dbmate/releases
# Add to PATH
```

## Configuration

Edit `db/dbmate.env` with your database credentials:

```bash
DATABASE_URL="postgresql://user:password@localhost:5432/krum_dev"
```

## Common Commands

### Create a new migration
```bash
cd db
dbmate new create_users_table
```

This creates a new file: `migrations/YYYYMMDDHHMMSS_create_users_table.sql`

### Apply pending migrations
```bash
cd db
dbmate up
```

### Rollback last migration
```bash
cd db
dbmate down
```

### Check migration status
```bash
cd db
dbmate status
```

### Create/rebuild schema file
```bash
cd db
dbmate dump
```

## Migration File Format

Each migration file contains two sections:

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

- **migrate:up**: Applied when running `dbmate up`
- **migrate:down**: Applied when running `dbmate down` (rollback)

## Best Practices

1. **Always test migrations locally first**
2. **Write both up and down migrations**
3. **Make migrations atomic and reversible**
4. **Use transactions (dbmate does this by default)**
5. **Never edit applied migrations** - create a new one instead
6. **Keep migrations focused** - one logical change per migration
7. **Add indexes for foreign keys and commonly queried columns**
8. **Use constraints for data integrity**

## Migration Workflow

1. Create migration:
   ```bash
   dbmate new add_projects_table
   ```

2. Edit the generated SQL file

3. Test locally:
   ```bash
   dbmate up
   ```

4. Test rollback:
   ```bash
   dbmate down
   dbmate up
   ```

5. Commit the migration file

6. Deploy to staging/production

## Schema Management

dbmate can generate a `schema.sql` file that represents the current state:

```bash
dbmate dump
```

This is useful for:
- Quick database recreation
- Reviewing the full schema
- Database documentation

## Docker Usage

If using Docker, you can run dbmate in a container:

```bash
docker run --rm -it \
  -e DATABASE_URL="postgresql://user:pass@host:5432/db" \
  -v "$(pwd)/migrations:/db/migrations" \
  amacneil/dbmate up
```

## Integration with Backend

The backend uses **async SQLAlchemy** for database access, while dbmate uses **synchronous connections** for migrations.

**Two connection strings:**
- `DATABASE_URL` (async): Used by SQLAlchemy in the backend
  - Format: `postgresql+asyncpg://...`
- `DATABASE_URL_SYNC` (sync): Used by dbmate for migrations
  - Format: `postgresql://...`

This separation ensures:
- Migrations are independent of ORM
- No mixing of sync/async code
- Clean separation of concerns

## Troubleshooting

**Migration fails:**
- Check database connectivity
- Verify DATABASE_URL is correct
- Look at migration SQL for syntax errors
- Check if tables/columns already exist

**Can't rollback:**
- Ensure `migrate:down` section is implemented
- Some operations can't be rolled back (data loss)

**Migration out of order:**
- Migrations are applied in alphabetical order
- Timestamp prefix ensures correct ordering
- Avoid modifying applied migrations

## Additional Resources

- [dbmate Documentation](https://github.com/amacneil/dbmate)
- [PostgreSQL Documentation](https://www.postgresql.org/docs/)
- [Neon Documentation](https://neon.tech/docs/introduction)
