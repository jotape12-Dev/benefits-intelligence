import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.diagnosis import invalid_input
from app.api.diagnosis import router as diagnosis_router
from app.api.health import router
from app.api.merchants import router as merchants_router
from app.api.ops import router as ops_router
from app.api.reports import router as reports_router
from app.config import Settings
from app.domain.limits import UserLimiter
from app.integrations.java_http import HttpJavaClient
from app.operations.app_reports import AppReportStore
from app.retrieval.database import DatabasePolicies


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(application.state.policy_repo.initialize)
    # Vale também fora do demo-ciclo: o volume é o mesmo e a rota de relatos fica desligada.
    try:
        store = AppReportStore(application.state.settings.ops_db_file)
        await asyncio.to_thread(store.purge, datetime.now(UTC))
    except (OSError, sqlite3.Error) as exc:
        logging.getLogger(__name__).error("Relatos antigos não apagados: %s", type(exc).__name__)
    yield


app = FastAPI(title="Benefits Intelligence", version="0.1.0", lifespan=lifespan)
app.state.model_client = None
app.state.last_model_result = "unknown"
app.state.settings = Settings()
app.state.policy_repo = DatabasePolicies(app.state.settings)
app.state.java = HttpJavaClient(app.state.settings) if app.state.settings.java_enabled else None
app.state.limiter = UserLimiter(app.state.settings.requests_per_user_per_minute)
app.state.report_limiter = UserLimiter(app.state.settings.reports_per_user_per_minute)
app.include_router(router)
app.add_exception_handler(RequestValidationError, invalid_input)
app.include_router(diagnosis_router)
app.include_router(ops_router)
app.include_router(merchants_router)
app.include_router(reports_router)
