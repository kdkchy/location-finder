import asyncio
import hashlib
import hmac
import json
import logging
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Header, HTTPException, Request, status

from app.core.config import get_settings


logger = logging.getLogger("location_finder.security")

ASGIApp = Callable[[dict[str, Any], Callable[[], Awaitable[dict[str, Any]]], Callable[[dict[str, Any]], Awaitable[None]]], Awaitable[None]]
BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def prompt_fingerprint(command: str) -> str:
    return hashlib.sha256(command.encode("utf-8")).hexdigest()[:12]


def _response(status_code: int, detail: str) -> bytes:
    return json.dumps({"detail": detail}).encode("utf-8")


async def _send_json(send: Callable[[dict[str, Any]], Awaitable[None]], status_code: int, detail: str) -> None:
    body = _response(status_code, detail)
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _matches_path(path: str, prefixes: list[str]) -> bool:
    for prefix in prefixes:
        clean = prefix.rstrip("/") or "/"
        if path == clean or path.startswith(f"{clean}/"):
            return True
    return False


def _client_ip(scope: dict[str, Any]) -> str:
    client = scope.get("client")
    if client and client[0]:
        return str(client[0])
    return "unknown"


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        method = str(scope.get("method", "")).upper()
        if scope["type"] != "http" or method not in BODY_METHODS or self.max_body_bytes <= 0:
            await self.app(scope, receive, send)
            return

        body = bytearray()
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] != "http.request":
                continue

            chunk = message.get("body", b"")
            body.extend(chunk)
            if len(body) > self.max_body_bytes:
                logger.warning(
                    "request_body_limit_exceeded ip=%s path=%s size=%s limit=%s",
                    _client_ip(scope),
                    scope.get("path", ""),
                    len(body),
                    self.max_body_bytes,
                )
                await _send_json(send, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Request body is too large.")
                return

            more_body = bool(message.get("more_body", False))

        sent = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal sent
            if sent:
                return {"type": "http.request", "body": b"", "more_body": False}
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay_receive, send)


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, requests: int, window_seconds: int, paths: list[str]) -> None:
        self.app = app
        self.requests = requests
        self.window_seconds = window_seconds
        self.paths = paths
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        path = str(scope.get("path", ""))
        if scope["type"] != "http" or self.requests <= 0 or self.window_seconds <= 0 or not _matches_path(path, self.paths):
            await self.app(scope, receive, send)
            return

        ip = _client_ip(scope)
        key = (ip, path)
        now = time.monotonic()

        async with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window_seconds:
                hits.popleft()

            if len(hits) >= self.requests:
                logger.warning(
                    "rate_limit_exceeded ip=%s path=%s limit=%s window_seconds=%s",
                    ip,
                    path,
                    self.requests,
                    self.window_seconds,
                )
                await _send_json(send, status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please try again later.")
                return

            hits.append(now)

        await self.app(scope, receive, send)


async def require_api_key(request: Request, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    settings = get_settings()
    if not settings.api_auth_enabled:
        return

    if not settings.api_key:
        logger.error("api_auth_enabled_without_api_key path=%s", request.url.path)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="API authentication is not configured.")

    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_key):
        client = request.client.host if request.client else "unknown"
        logger.warning("api_auth_failed ip=%s path=%s", client, request.url.path)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing API key.")
