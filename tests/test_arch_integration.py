"""
Integration test: exercises the full architecture diagram pipeline.

1. Creates a temporary project in the DB (bypasses auth).
2. Sends a Mermaid C4 diagram to the update_arch_canvas endpoint.
3. Verifies the response and the persisted canvas.
4. Sends a second (incremental) diagram and verifies smart merge.
5. Cleans up the test project.
"""

import asyncio
import httpx

BASE = "http://localhost:8000"

MERMAID_1 = """C4Context
    title E-Commerce System

    Person(customer, "Customer", "Online shopper")
    System(webstore, "Web Store", "Next.js frontend")
    System(api, "API Gateway", "FastAPI backend")
    SystemDb(db, "PostgreSQL", "Main database")
    System_Ext(payment, "Payment Provider", "Stripe")

    Rel(customer, webstore, "Browses products")
    Rel(webstore, api, "REST calls")
    Rel(api, db, "Reads/Writes")
    Rel(api, payment, "Processes payments")
"""

MERMAID_2 = """C4Context
    title E-Commerce System v2

    Person(customer, "Customer", "Online shopper")
    System(webstore, "Web Store", "Next.js frontend")
    System(api, "API Gateway", "FastAPI backend")
    SystemDb(db, "PostgreSQL", "Main database")
    System_Ext(payment, "Payment Provider", "Stripe")
    System(cache, "Redis Cache", "Session and product cache")

    Rel(customer, webstore, "Browses products")
    Rel(webstore, api, "REST calls")
    Rel(api, db, "Reads/Writes")
    Rel(api, payment, "Processes payments")
    Rel(api, cache, "Caches data")
"""


async def create_test_project():
    """Create a project directly via the DB (no auth needed)."""
    from app.infrastructure.db.session import get_db_session
    from app.repositories.project_repository import ProjectRepository

    async for session in get_db_session():
        repo = ProjectRepository(session)
        project = await repo.create(user_id=1, name="__arch_test__", description="Integration test project")
        await session.commit()
        return project.id


async def delete_test_project(project_id: int):
    from app.infrastructure.db.session import get_db_session
    from app.repositories.project_repository import ProjectRepository

    async for session in get_db_session():
        repo = ProjectRepository(session)
        await repo.soft_delete(project_id)
        await session.commit()


async def get_project_canvas(project_id: int):
    from app.infrastructure.db.session import get_db_session
    from app.repositories.project_repository import ProjectRepository

    async for session in get_db_session():
        repo = ProjectRepository(session)
        project = await repo.get_by_id(project_id)
        return project.arch_canvas_data, project.arch_canvas_version


async def main():
    # Need to initialize DB first
    from app.infrastructure.db.session import init_db
    await init_db()

    project_id = await create_test_project()
    print(f"Created test project: {project_id}")

    try:
        # ── Test 1: Initial diagram (empty canvas -> revamp) ──
        print("\n--- Test 1: Initial diagram ---")
        with httpx.Client(timeout=30) as client:
            resp = client.post(
                f"{BASE}/api/v1/tools/{project_id}/update_arch_canvas",
                json={"arch_canvas_data": _pipeline(MERMAID_1)},
            )
            assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
            result = resp.json()
            print(f"  Success: {result['success']}")
            print(f"  Strategy: {result['merge_strategy']}")
            print(f"  Similarity: {result['similarity']:.0%}")
            print(f"  New version: {result['new_version']}")
            print(f"  Stats: {result['stats']}")

        canvas, version = await get_project_canvas(project_id)
        node_ids = [n["id"] for n in canvas.get("nodes", [])]
        print(f"  Persisted nodes: {node_ids}")
        assert "customer" in node_ids
        assert "webstore" in node_ids
        assert "api" in node_ids
        assert "db" in node_ids
        assert "payment" in node_ids
        assert len(node_ids) == 5
        print("  PASS: 5 nodes persisted correctly")

        # ── Test 2: Incremental update (add cache node) ──
        print("\n--- Test 2: Incremental update ---")
        with httpx.Client(timeout=30) as client:
            resp = client.post(
                f"{BASE}/api/v1/tools/{project_id}/update_arch_canvas",
                json={"arch_canvas_data": _pipeline(MERMAID_2)},
            )
            assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"
            result = resp.json()
            print(f"  Success: {result['success']}")
            print(f"  Strategy: {result['merge_strategy']}")
            print(f"  Similarity: {result['similarity']:.0%}")
            print(f"  New version: {result['new_version']}")
            print(f"  Stats: {result['stats']}")

        canvas2, version2 = await get_project_canvas(project_id)
        node_ids2 = [n["id"] for n in canvas2.get("nodes", [])]
        print(f"  Persisted nodes: {node_ids2}")
        assert "cache" in node_ids2, "Expected new 'cache' node"
        assert len(node_ids2) == 6, f"Expected 6 nodes, got {len(node_ids2)}"
        assert version2 == version + 1, f"Expected version {version + 1}, got {version2}"
        print("  PASS: 6 nodes, cache added, version incremented")

        # ── Check positions preserved for existing nodes ──
        old_positions = {n["id"]: n["position"] for n in canvas.get("nodes", [])}
        new_positions = {n["id"]: n["position"] for n in canvas2.get("nodes", [])}
        for nid in ["customer", "webstore", "api", "db", "payment"]:
            if old_positions.get(nid) == new_positions.get(nid):
                print(f"  Position preserved: {nid}")
            else:
                print(f"  Position changed: {nid} ({old_positions.get(nid)} -> {new_positions.get(nid)})")

        print("\n=== ALL TESTS PASSED ===")

    finally:
        await delete_test_project(project_id)
        print(f"\nCleaned up test project {project_id}")


def _pipeline(mermaid_text: str) -> dict:
    """Run the Mermaid -> WorkflowJSON conversion pipeline via the langgraph venv."""
    import subprocess
    import json

    script = (
        "import sys, json\n"
        "sys.path.insert(0, r'c:\\Agent\\krum-langgraph')\n"
        "from tools.mermaid_parser import parse_mermaid_c4\n"
        "from tools.c4_converter import convert_to_workflow_json\n"
        "from tools.graph_layout import layout_workflow\n"
        "mermaid = sys.stdin.read()\n"
        "d = parse_mermaid_c4(mermaid)\n"
        "w = convert_to_workflow_json(d)\n"
        "w = layout_workflow(w)\n"
        "print(json.dumps(w))\n"
    )
    result = subprocess.run(
        [r"c:\Agent\krum-langgraph\.venv\Scripts\python.exe", "-c", script],
        input=mermaid_text,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Pipeline failed: {result.stderr}")
    return json.loads(result.stdout)


if __name__ == "__main__":
    asyncio.run(main())
