import json
from pathlib import Path

from fastapi import APIRouter, FastAPI

from app.api.diagnosis import router
from app.api.merchants import router as merchants_router
from app.api.ops import router as ops_router
from app.api.reports import router as reports_router

OUTPUT = Path("contracts/diagnosis.openapi.json")
OPERATIONS = Path("contracts/operations.openapi.json")


def schema(*routers: APIRouter) -> str:
    api = FastAPI(title="Benefits Intelligence", version="0.1.0")
    for item in routers or (router,):
        api.include_router(item)
    return json.dumps(api.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(schema(), encoding="utf-8")
    OPERATIONS.write_text(schema(ops_router, merchants_router, reports_router), encoding="utf-8")
