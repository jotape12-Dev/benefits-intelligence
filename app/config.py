from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: str = "local"
    ai_mode: Literal["rules", "replay", "live"] = "rules"
    enable_local_live_model: bool = False
    allow_ollama_docker_host: bool = False
    enable_semantic_search: bool = True
    live_explanation: bool = False
    # EXPERIMENTO, só com AI_MODE=live. `model`: o modelo decide em toda pergunta sem compra
    # escolhida. `combined`: só quando a regra fica na dúvida e orientaria.
    balance_recognizer: Literal["rules", "model", "combined"] = "rules"
    ollama_base_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    ollama_model: str = "qwen2.5:7b-instruct"
    replay_fixture_path: Path = Path("fixtures/replay/explanations.json")
    java_enabled: bool = False
    java_api_base_url: AnyHttpUrl = AnyHttpUrl("http://beneficios-api:8080")
    diagnosis_timeout_ms: PositiveInt = 8000
    max_model_calls: PositiveInt = 2
    max_input_tokens: PositiveInt = 2500
    max_output_tokens: PositiveInt = 350
    requests_per_user_per_minute: PositiveInt = 10
    external_ai_daily_budget_usd: int = Field(default=0, ge=0, le=0)
    enable_merchants: bool = False
    enable_streaming: bool = False
    ops_token_file: Path = Path(".local/ops_token")
    ops_alerts_file: Path = Path("contracts/ops-alerts.example.jsonl")
    ops_reports_file: Path = Path(".local/ops/review.jsonl")
    # Só o compose.ciclo.yaml define. Sem ela, POST /v1/reports responde 404.
    report_key_file: Path | None = None
    reports_per_user_per_minute: PositiveInt = 3
    ops_db_file: Path = Path(".local/ops.sqlite3")
    db_host: str = Field(default="db", min_length=1)
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = Field(default="intelligence", min_length=1)
    db_user: str = Field(default="intelligence", min_length=1)
    db_password_file: Path = Path("/run/secrets/db_password")
    api_port: int = Field(default=18000, ge=1, le=65535)
    java_api_clone: Path = Path("../beneficios-api")
    java_port: int = Field(default=18080, ge=1, le=65535)
    ios_clone: Path = Path("../beneficios-ios")
