"""Check active projects and recent sandboxes."""
import asyncio


async def check():
    import asyncpg
    from app.core.config import settings

    db_url = str(settings.database_url).replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(db_url)

    print("=== ACTIVE PROJECTS ===")
    rows = await conn.fetch(
        "SELECT id, name, user_id, sandbox_id, status FROM projects WHERE status = 'active' ORDER BY id DESC LIMIT 10"
    )
    for r in rows:
        print(f"  id={r['id']}, name={r['name']}, user_id={r['user_id']}, sandbox_id={r['sandbox_id']}")
    if not rows:
        print("  (none)")

    print("\n=== RECENT SANDBOXES (last 5) ===")
    rows = await conn.fetch(
        "SELECT id, project_id, sandbox_id, sandbox_state, error_message, created_at FROM project_sandboxes ORDER BY id DESC LIMIT 5"
    )
    for r in rows:
        print(f"  id={r['id']}, project={r['project_id']}, sandbox={r['sandbox_id']}, state={r['sandbox_state']}")
        if r['error_message']:
            msg = r['error_message'][:150]
            print(f"    error: {msg}")
        print(f"    created: {r['created_at']}")

    print("\n=== PROJECT COUNT BY STATUS ===")
    rows = await conn.fetch(
        "SELECT status, count(*) as cnt FROM projects GROUP BY status"
    )
    for r in rows:
        print(f"  {r['status']}: {r['cnt']}")

    await conn.close()


if __name__ == "__main__":
    asyncio.run(check())
