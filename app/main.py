from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.controllers.api import router as api_router
from app.core.config import get_settings
from app.core.protection import RateLimitMiddleware, RequestBodyLimitMiddleware
from app.views.location_finder import router as view_router


app = FastAPI(
    title="Location Finder API",
    version="0.1.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
settings = get_settings()

app.add_middleware(
    RequestBodyLimitMiddleware,
    max_body_bytes=settings.max_request_body_bytes,
)
app.add_middleware(
    RateLimitMiddleware,
    requests=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window_seconds,
    paths=settings.rate_limit_paths,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(view_router)
