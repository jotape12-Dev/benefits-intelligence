from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: str = "local"
    ai_mode: Literal["rules"] = "rules"
    java_api_base_url: AnyHttpUrl = AnyHttpUrl("http://beneficios-api:8080")
    diagnosis_timeout_ms: PositiveInt = 8000
    max_model_calls: PositiveInt = 2
    max_input_tokens: PositiveInt = 2500
    max_output_tokens: PositiveInt = 350
    requests_per_user_per_minute: PositiveInt = 10
    external_ai_daily_budget_usd: int = Field(default=0, ge=0, le=0)
    enable_merchants: bool = False
    enable_streaming: bool = False
    api_port: int = Field(default=18000, ge=1, le=65535)
    java_clone: Path = Path("../beneficios-api")
    ios_clone: Path = Path("../beneficios-ios")
