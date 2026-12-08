from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    SUPABASE_URL: str = ""
    SUPABASE_PUBLISHABLE_KEY: str = ""
    SUPABASE_SECRET_KEY: str = ""

    GEMINI_API_KEY: str = ""
    GEMINI_API_KEY2: str = ""
    GEMINI_API_KEY3: str = ""
    GEMINI_MODEL_EXTRACTION: str = "gemini-4-hydrogen"
    GEMINI_MODEL_MATCHING: str = "gemini-4-hydrogen"
    GEMINI_MODEL_FALLBACK: str | None = "gemini-3.5-flash-lite"
    GEMINI_MODEL_INTERVIEW: str = "gemini-3.5-flash-lite"
    GEMINI_MODEL_EMBEDDING: str = "gemini-embedding-001"
    GEMINI_EXTRACTION_TIMEOUT_SECONDS: float = 45.0
    GEMINI_MATCHING_TIMEOUT_SECONDS: float = 60.0
    GEMINI_INTERVIEW_TIMEOUT_SECONDS: float = 35.0
    GEMINI_EXTRACTION_THINKING_LEVEL: str = "low"
    GEMINI_MATCHING_THINKING_LEVEL: str = "medium"
    GITHUB_TOKEN: str = ""
    TAVILY_API_KEY: str = ""
    MATCH_RETRIEVAL_MODE: str = "hybrid"
    JOB_SYNC_SECRET: str = ""

    @property
    def gemini_key_slots(self) -> tuple[tuple[str, str], ...]:
        """Return configured deduplicated (slot_name, api_key) pairs in priority order."""
        candidates = (
            ("GEMINI_API_KEY", self.GEMINI_API_KEY),
            ("GEMINI_API_KEY2", self.GEMINI_API_KEY2),
            ("GEMINI_API_KEY3", self.GEMINI_API_KEY3),
        )
        slots: list[tuple[str, str]] = []
        seen_keys: set[str] = set()
        for slot_name, raw_key in candidates:
            clean = raw_key.strip()
            if clean and clean not in seen_keys:
                seen_keys.add(clean)
                slots.append((slot_name, clean))
        return tuple(slots)

    @property
    def job_sync_secret(self) -> str:
        return self.JOB_SYNC_SECRET

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
