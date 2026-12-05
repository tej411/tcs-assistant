"""Central configuration. Values come from environment variables or ../.env.

Secrets (ServiceNow credentials, API keys) ONLY live in .env / env vars,
never in code or git. .env is in .gitignore.
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    data_dir: Path = REPO_ROOT / "data"
    database_url: str = f"sqlite:///{REPO_ROOT / 'app.db'}"

    # ServiceNow: "mock" (offline, tests) or "real" (PDI)
    servicenow_mode: str = "mock"
    servicenow_instance_url: str = ""      # e.g. https://devXXXXX.service-now.com
    servicenow_client_id: str = ""
    servicenow_client_secret: str = ""
    servicenow_username: str = ""          # least-privilege integration user
    servicenow_password: str = ""

    # LLM (Ollama's OpenAI-compatible endpoint by default)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "llama3.2:3b"
    llm_timeout_s: float = 30.0
    embedding_model: str = "all-MiniLM-L6-v2"

    # Thresholds from the PRD
    intent_confidence_threshold: float = 0.75
    auto_approve_confidence: float = 0.85
    max_message_chars: int = 2000
    rate_limit: str = "20/minute"

    # Demo auth
    auth_secret: str = "change-me-in-.env"


settings = Settings()
