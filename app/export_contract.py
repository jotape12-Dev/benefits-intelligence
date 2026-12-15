import json
from pathlib import Path

from fastapi import FastAPI

from app.api.diagnosis import router

OUTPUT = Path("contracts/diagnosis.openapi.json")


def schema() -> str:
    api = FastAPI(title="Benefits Intelligence", version="0.1.0")
    api.include_router(router)
    return json.dumps(api.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(schema(), encoding="utf-8")
