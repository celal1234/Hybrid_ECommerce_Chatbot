from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_provider: str = "mock"  # mock | gemini | openai
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash-lite"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    orchestrator: str = "builtin"  # builtin | dify
    dify_api_url: str = "http://api:5001/v1"
    dify_api_key: str = ""

    semantic_redis_host: str = "semantic_cache_redis"
    semantic_redis_port: int = 6379
    semantic_redis_password: str = "demo_local_redis_pass_2026"

    ollama_base_url: str = "http://ollama:11434"
    embedding_model: str = "bge-m3"
    embedding_dim: int = 1024
    embedding_timeout_sec: float = 5.0

    semantic_distance_threshold: float = 0.14
    semantic_verify_loose_threshold: float = 0.32
    enable_llm_cache_verifier: bool = False
    shadow_mode: bool = False

    ttl_faq_sec: int = 86400
    ttl_product_sec: int = 7200
    ttl_live_sec: int = 300

    # Yonetim uclari (fiyat, cache yazma/temizleme, runtime ayar) icin zorunlu token.
    # Bos birakilirsa bu uclar tamamen kapali kalir (fail-closed).
    admin_api_token: str = ""
    # Harici webhook (ornek: magaza stok/fiyat sistemi) icin yalnizca /api/cache/invalidate.
    invalidate_webhook_token: str = ""
    cache_version: str = "v1"


settings = Settings()
