import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    google_maps_api_key: str
    ollama_base_url: str
    ollama_model: str
    allowed_origins: list[str]
    request_timeout_seconds: float
    default_search_radius_meters: float
    command_max_length: int
    max_request_body_bytes: int
    rate_limit_requests: int
    rate_limit_window_seconds: int
    rate_limit_paths: list[str]
    api_auth_enabled: bool
    api_key: str
    ollama_max_concurrency: int
    search_cache_ttl_seconds: int


def _parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache
def get_settings() -> Settings:
    load_dotenv()

    return Settings(
        google_maps_api_key=os.getenv("GOOGLE_MAPS_API_KEY", ""),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1"),
        allowed_origins=_parse_csv(os.getenv("ALLOWED_ORIGINS", "*")),
        request_timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "20")),
        default_search_radius_meters=float(os.getenv("DEFAULT_SEARCH_RADIUS_METERS", "5000")),
        command_max_length=int(os.getenv("COMMAND_MAX_LENGTH", "500")),
        max_request_body_bytes=int(os.getenv("MAX_REQUEST_BODY_BYTES", "8192")),
        rate_limit_requests=int(os.getenv("RATE_LIMIT_REQUESTS", "30")),
        rate_limit_window_seconds=int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")),
        rate_limit_paths=_parse_csv(os.getenv("RATE_LIMIT_PATHS", "/api,/search,/ui/search")),
        api_auth_enabled=_parse_bool(os.getenv("API_AUTH_ENABLED", "false")),
        api_key=os.getenv("API_KEY", ""),
        ollama_max_concurrency=int(os.getenv("OLLAMA_MAX_CONCURRENCY", "2")),
        search_cache_ttl_seconds=int(os.getenv("SEARCH_CACHE_TTL_SECONDS", "300")),
    )
