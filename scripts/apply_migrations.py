"""One-time script to apply all dbmate migrations via raw asyncpg."""
import asyncio
import os
import re

MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), "..", "db", "migrations")


async def run_migrations():
    import asyncpg
    from app.core.config import settings

    # Convert SQLAlchemy URL to plain postgres URL
    db_url = str(settings.database_url).replace("postgresql+asyncpg://", "postgresql://")
    print(f"Connecting to: {db_url[:40]}...")

    conn = await asyncpg.connect(db_url)

    # Check what tables already exist
    tables = await conn.fetch(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )
    if tables:
        print(f"Existing tables: {[t['tablename'] for t in tables]}")
    else:
        print("No tables exist yet")

    files = sorted(f for f in os.listdir(MIGRATIONS_DIR) if f.endswith(".sql"))
    print(f"Found {len(files)} migration files\n")

    for fname in files:
        fpath = os.path.join(MIGRATIONS_DIR, fname)
        with open(fpath, "r") as f:
            content = f.read()

        match = re.search(r"-- migrate:up\s*\n(.*?)(?=-- migrate:down)", content, re.DOTALL)
        if not match:
            print(f"  SKIP {fname}")
            continue

        up_sql = match.group(1).strip()
        if not up_sql:
            print(f"  SKIP {fname} (empty)")
            continue

        print(f"  Applying {fname}...")
        try:
            await conn.execute(up_sql)
            print("    OK")
        except Exception as e:
            err_msg = str(e)
            if len(err_msg) > 300:
                err_msg = err_msg[:300] + "..."
            print(f"    ERROR: {err_msg}")

    # Show final tables
    tables = await conn.fetch(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )
    print(f"\nFinal tables: {[t['tablename'] for t in tables]}")

    await conn.close()
    print("Done!")


if __name__ == "__main__":
    asyncio.run(run_migrations())
