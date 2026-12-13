"""Configuration for HoverNotes AI - Local Edition & HoverBrain Engine."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
BACKUPS_DIR = DATA_DIR / "backups"
FRONTEND_DIR = BASE_DIR / "frontend"


class Settings(BaseSettings):
    """Application settings loaded from environment or .env, 100% local."""

    app_name: str = "HoverNotes AI – Local Edition"
    app_version: str = "1.0.0"

    # Local Ollama & HoverBrain configuration (upgradeable without code changes)
    ollama_base_url: str = "http://localhost:11434"
    hoverbrain_model: str = "HoverBrain:latest"
    hoverbrain_fallback_model: str = "qwen2.5:1.5b"
    ollama_timeout_seconds: float = 90.0
    ollama_connect_timeout_seconds: float = 5.0

    # Local SQLite database
    database_path: Path = DATA_DIR / "hovernotes.db"

    # Server
    host: str = "127.0.0.1"
    port: int = 8000

    # Slide / duplicate detection thresholds
    duplicate_hamming_threshold: int = 4
    slide_change_threshold: float = 0.08  # 8% mean pixel difference

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_prefix="HOVERNOTES_",
        extra="ignore",
    )


settings = Settings()

# Ensure local storage directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
