import asyncio
from uuid import uuid4

import httpx
import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.config import Settings

router = APIRouter(prefix="/health")


def database_ready(settings: Settings) -> bool:
    try:
        with psycopg.connect(
            host=settings.db_host,
            port=settings.db_port,
            dbname=settings.db_name,
            user=settings.db_user,
            password=settings.db_password_file.read_text().strip(),
            connect_timeout=2,
            options="-c statement_timeout=1500",
        ) as conn:
            return conn.execute("SELECT vector_dims('[1]'::vector)").fetchone() == (1,)
    except OSError, psycopg.Error:
        return False


async def java_ready(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> bool:
    if not settings.java_enabled:
        return False
    try:
        async with (
            asyncio.timeout(1),
            httpx.AsyncClient(
                timeout=0.9, trust_env=False, follow_redirects=False, transport=transport
            ) as client,
        ):
            response = await client.get(
                str(settings.java_api_base_url).rstrip("/") + "/v3/api-docs"
            )
            return response.status_code == 200
    except TimeoutError, httpx.HTTPError:
        return False


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    if not await asyncio.to_thread(database_ready, settings) or not await java_ready(settings):
        return JSONResponse({"status": "unavailable", "requestId": str(uuid4())}, status_code=503)
    body = {"status": "ready"}
    if settings.ai_mode == "live":
        body["lastModelResult"] = request.app.state.last_model_result
    return JSONResponse(body)
