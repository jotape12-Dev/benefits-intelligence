from uuid import uuid4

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


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request) -> JSONResponse:
    if not database_ready(request.app.state.settings):
        return JSONResponse({"status": "unavailable", "requestId": str(uuid4())}, status_code=503)
    return JSONResponse({"status": "ready"})
