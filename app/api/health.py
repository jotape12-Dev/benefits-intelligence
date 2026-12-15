from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/health")


def database_ready() -> bool:
    try:
        with psycopg.connect(
            host="db",
            dbname="intelligence",
            user="intelligence",
            password=Path("/run/secrets/db_password").read_text().strip(),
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
def ready() -> JSONResponse:
    if not database_ready():
        return JSONResponse({"status": "unavailable", "requestId": str(uuid4())}, status_code=503)
    return JSONResponse({"status": "ready"})
