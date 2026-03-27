"""Test sandbox creation for a project."""
import asyncio


async def test_create_sandbox():
    import httpx
    import json

    url = "http://localhost:8000/api/v1/sandboxes/305"
    headers = {
        "X-User-ID": "5",
        "X-User-Email": "ishaan.sharma434@gmail.com",
        "Content-Type": "application/json",
    }

    print(f"POST {url}")
    print(f"Headers: {headers}\n")

    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(url, headers=headers, json={})
        print(f"Status: {r.status_code}")
        try:
            body = r.json()
            print(f"Body: {json.dumps(body, indent=2)}")
        except Exception:
            print(f"Raw: {r.text}")


if __name__ == "__main__":
    asyncio.run(test_create_sandbox())
