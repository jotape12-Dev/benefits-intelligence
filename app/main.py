from fastapi import FastAPI

from app.api.health import router
from app.config import Settings

app = FastAPI(title="Benefits Intelligence")
app.state.settings = Settings()
app.include_router(router)
