from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.diagnosis import invalid_input
from app.api.diagnosis import router as diagnosis_router
from app.api.health import router
from app.api.merchants import router as merchants_router
from app.api.ops import router as ops_router
from app.config import Settings
from app.domain.limits import UserLimiter
from app.integrations.java_http import HttpJavaClient

app = FastAPI(title="Benefits Intelligence", version="0.1.0")
app.state.sections = ()
app.state.model_client = None
app.state.settings = Settings()
app.state.java = HttpJavaClient(app.state.settings) if app.state.settings.java_enabled else None
app.state.limiter = UserLimiter(app.state.settings.requests_per_user_per_minute)
app.include_router(router)
app.add_exception_handler(RequestValidationError, invalid_input)
app.include_router(diagnosis_router)
app.include_router(ops_router)
app.include_router(merchants_router)
