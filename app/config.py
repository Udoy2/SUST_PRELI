from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    port: int = 8000
    debug: bool = False

    groq_api_key: str = ""

    # Routing tiers
    model_fast: str = "llama-3.1-8b-instant"
    model_strong: str = "llama-3.3-70b-versatile"

    # Latency controls — total request budget ≤ 5s p95
    per_call_timeout_s: float = 3.0
    confidence_threshold: float = 0.7

    # Safety
    safety_force_review_on_violation: bool = True


settings = Settings()