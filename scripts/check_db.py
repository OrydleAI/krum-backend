"""Check DB state for users, projects, sandboxes."""
import asyncio


async def check():
    import asyncpg
    from app.core.config import settings

    db_url = str(settings.database_url).replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(db_url)

    print("=== USERS ===")
    rows = await conn.fetch('SELECT id, email, name FROM "user" LIMIT 10')
    for r in rows:
        print(f"  id={r['id']}, email={r['email']}, name={r['name']}")
    if not rows:
        print("  (none)")

    print("\n=== PROJECTS ===")
    rows = await conn.fetch("SELECT id, name, user_id, sandbox_id, status FROM projects LIMIT 10")
    for r in rows:
        print(f"  id={r['id']}, name={r['name']}, user_id={r['user_id']}, sandbox_id={r['sandbox_id']}, status={r['status']}")
    if not rows:
        print("  (none)")

    print("\n=== SANDBOXES ===")
    rows = await conn.fetch("SELECT id, project_id, sandbox_id, sandbox_state FROM project_sandboxes LIMIT 10")
    for r in rows:
        print(f"  id={r['id']}, project_id={r['project_id']}, sandbox_id={r['sandbox_id']}, state={r['sandbox_state']}")
    if not rows:
        print("  (none)")

    await conn.close()


if __name__ == "__main__":
    asyncio.run(check())
