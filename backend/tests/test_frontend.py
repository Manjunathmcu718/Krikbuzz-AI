"""Smoke-test the production files when Vite has produced a build."""

import re

import httpx
import pytest

from app.main import DIST, app


@pytest.mark.anyio
@pytest.mark.skipif(not (DIST / "index.html").is_file(), reason="Build frontend/dist first")
async def test_spa_routes_preserve_fastapi():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        index = await client.get("/")
        assert index.status_code == 200 and '<div id="root">' in index.text
        assert (await client.get("/match/demo")).text == index.text
        script = re.search(r'src="(/assets/[^"]+\.js)"', index.text).group(1)
        assert (await client.get(script)).status_code == 200
        assert script in (await client.get("/sw.js")).text
        assert (await client.get("/manifest.webmanifest")).json()["start_url"] == "/"
        assert (await client.get("/api/health")).json() == {"status": "ok"}
        for path in ["/assets/missing.js", "/api/missing", "/ws", "/docs/missing"]:
            assert (await client.get(path)).status_code == 404
        for path in ["/docs", "/redoc", "/openapi.json"]:
            response = await client.get(path)
            assert response.status_code == 200 and response.text != index.text
