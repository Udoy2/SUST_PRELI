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

    # Smart routing — derived from the decision, not hardcoded complaint keywords
    # If the deterministic engine's evidence_verdict is "insufficient_data" OR
    # confidence is below this, skip 8B and go straight to 70B.
    smart_skip_8b_confidence: float = 0.55
    # Same for ambiguous reason codes (forces 70B without trying 8B)
    ambiguous_reason_codes: tuple[str, ...] = (
        "ambiguous_match",
        "needs_clarification",
        "no_matching_pair",
        "no_transfer_in_history",
        "no_payment_in_history",
        "no_tx_in_history",
        "vague_complaint",
    )

    # Safety
    safety_force_review_on_violation: bool = True

    # Caching — semantic draft cache (in-process LRU)
    cache_max_size: int = 256
    cache_ttl_s: int = 600  # 10 minutes

    # Monitoring
    metrics_enabled: bool = True


settings = Settings()