from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator, model_validator
import urllib.parse
import os
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENV_PATH = os.path.join(BASE_DIR, ".env")


class Settings(BaseSettings):
    PROJECT_NAME: str = "SABHA API"
    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/sabha_db"

    # JWT Settings
    SECRET_KEY: str = "sabha-secret-key-phase1-backend-dev-mode-32bytes"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days (10,080 minutes)

    # Supabase Storage Settings
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    SUPABASE_KEY: str = ""  # Operator-friendly alias for SUPABASE_SERVICE_KEY
    SUPABASE_STORAGE_BUCKET: str = "lectures"

    # Groq ASR & LLM Settings
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "whisper-large-v3"
    GROQ_LLM_MODEL: str = "openai/gpt-oss-120b"
    GROQ_LLM_MODELS_FALLBACK: str = "openai/gpt-oss-120b,openai/gpt-oss-20b"
    GROQ_ASK_AI_MODEL: str = "openai/gpt-oss-20b"
    ASK_AI_DAILY_STUDENT_LIMIT: int = 15

    # Job Concurrency & Stale Recovery Settings
    STALE_JOB_TIMEOUT_SECONDS: int = 300  # 5 minutes (300 seconds) for pilot responsiveness

    # Audio Upload & Preprocessing Settings
    MAX_UPLOAD_SIZE_BYTES: int = 45 * 1024 * 1024  # 45 MB maximum upload size
    TARGET_AUDIO_SAMPLE_RATE: int = 16000           # 16 kHz sample rate optimal for Whisper
    TARGET_AUDIO_CHANNELS: int = 1                  # Mono single channel
    TARGET_AUDIO_BITRATE: str = "32k"               # 32 kbps compressed MP3

    # Embedding & Semantic Search Settings
    ENABLE_NOTE_EMBEDDINGS: bool = False

    # Local Storage Settings (Fallback / Dev)
    UPLOAD_DIR: str = os.path.join(BASE_DIR, "uploads")

    # Deployment & API Documentation Settings
    ENVIRONMENT: str = "development"
    PORT: int = 7860
    DOCS_ENABLED: bool = True

    # CORS Settings
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:5174"

    @property
    def cors_origins_list(self) -> list[str]:
        default_dev_origins = ["http://localhost:5173", "http://localhost:5174"]
        if not self.CORS_ORIGINS:
            return default_dev_origins

        raw = self.CORS_ORIGINS
        parsed_items: list[str] = []
        if isinstance(raw, list):
            parsed_items = [str(item) for item in raw]
        elif isinstance(raw, str):
            raw_str = raw.strip()
            if raw_str.startswith("[") and raw_str.endswith("]"):
                try:
                    parsed = json.loads(raw_str)
                    if isinstance(parsed, list):
                        parsed_items = [str(item) for item in parsed]
                    else:
                        parsed_items = raw_str.split(",")
                except Exception:
                    parsed_items = raw_str.split(",")
            else:
                parsed_items = raw_str.split(",")

        cleaned: list[str] = []
        for item in parsed_items:
            normalized = item.strip().rstrip("/")
            # Disallow insecure wildcards in production origin lists
            if normalized and normalized != "*" and normalized not in cleaned:
                cleaned.append(normalized)

        # Preserve local development origins if not already present
        for dev_origin in default_dev_origins:
            if dev_origin not in cleaned:
                cleaned.append(dev_origin)

        return cleaned or default_dev_origins

    @property
    def llm_fallback_models(self) -> list[str]:
        raw = self.GROQ_LLM_MODELS_FALLBACK
        if not raw:
            return [self.GROQ_LLM_MODEL] if self.GROQ_LLM_MODEL else []
        if isinstance(raw, list):
            return [str(m).strip() for m in raw if str(m).strip()]
        return [str(m).strip() for m in raw.split(",") if str(m).strip()]


    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore"
    )

    @model_validator(mode="after")
    def validate_production_configuration(self) -> "Settings":
        # Resolve SUPABASE_KEY alias if SUPABASE_SERVICE_KEY is empty
        if not self.SUPABASE_SERVICE_KEY and self.SUPABASE_KEY:
            self.SUPABASE_SERVICE_KEY = self.SUPABASE_KEY

        is_production = self.ENVIRONMENT.lower() in ("production", "prod")
        insecure_fallbacks = [
            "sabha-secret-key-phase1-backend-dev-mode-32bytes",
            "your-secret-key-change-in-production-please",
            "secret",
            "changeme",
        ]
        if is_production:
            if not self.SECRET_KEY or self.SECRET_KEY.strip() in insecure_fallbacks:
                raise ValueError(
                    "Production environment requires an explicitly configured SECRET_KEY. "
                    "Insecure development fallback is prohibited."
                )
            if len(self.SECRET_KEY.strip()) < 32:
                raise ValueError(
                    "Production SECRET_KEY must be at least 32 characters long."
                )
        return self

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def assemble_db_connection(cls, v: str | None) -> str:
        if not v:
            return "postgresql+psycopg://postgres:postgres@localhost:5432/sabha_db"
        if v.startswith("postgres://"):
            v = v.replace("postgres://", "postgresql+psycopg://", 1)
        elif v.startswith("postgresql://") and not v.startswith("postgresql+psycopg://"):
            v = v.replace("postgresql://", "postgresql+psycopg://", 1)

        try:
            if "://" in v:
                scheme, rest = v.split("://", 1)
                if "@" in rest:
                    user_pass, host_db = rest.rsplit("@", 1)
                    if ":" in user_pass:
                        user, pwd = user_pass.split(":", 1)
                        unquoted_pwd = urllib.parse.unquote(pwd)
                        quoted_pwd = urllib.parse.quote(unquoted_pwd, safe="")
                        return f"{scheme}://{user}:{quoted_pwd}@{host_db}"
        except Exception:
            pass

        return v


settings = Settings()
