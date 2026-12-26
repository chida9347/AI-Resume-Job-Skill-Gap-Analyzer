"""Request logging and a small in-process rate limiter.

The limiter is intentionally simple: it protects a single-process deployment from
accidental abuse without adding Redis. For multi-replica deployments, replace the
store with Redis (documented in the deployment guide).
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.routing import Match

from config import get_settings
from ratelimit import SlidingWindowLimiter
from security import client_ip

logger = logging.getLogger("roleprint.request")
access_logger = logging.getLogger("roleprint.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration = (time.perf_counter() - started) * 1000
            access_logger.exception(
                "request_id=%s method=%s path=%s status=500 duration_ms=%.1f",
                request_id,
                request.method,
                request.url.path,
                duration,
            )
            raise
        duration = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        access_logger.info(
            "request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration,
        )
        return response


def _route_key(request: Request) -> str:
    """Route template, so invented paths or ids cannot mint unlimited buckets."""
    for route in getattr(request.app.state, "limited_routes", ()):
        if route.matches(request.scope)[0] != Match.NONE:
            return route.path
    return "unmatched"


class RateLimitMiddleware(BaseHTTPMiddleware):
    limiter = SlidingWindowLimiter()

    async def dispatch(self, request: Request, call_next):
        settings = get_settings()
        if not settings.enable_rate_limit or request.url.path in {"/health", "/docs", "/openapi.json"}:
            return await call_next(request)

        retry_after = self.limiter.hit(
            f"{client_ip(request)}:{_route_key(request)}",
            settings.rate_limit_requests,
            settings.rate_limit_window_seconds,
        )
        if retry_after:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Too many requests. Please slow down and try again shortly.",
                    "error": {"code": "rate_limited", "message": "Too many requests."},
                },
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)


class UploadLimitMiddleware:
    """Count upload bytes as they stream in, without holding the body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/upload_resume":
            return await self.app(scope, receive, send)
        # The extra 64 KB allows for multipart framing; the parser checks the file itself.
        limit = get_settings().max_upload_bytes + 64 * 1024
        message = "The uploaded file is too large."
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            return await JSONResponse(status_code=413, content={"detail": message})(scope, receive, send)
        size = 0

        async def counted():
            nonlocal size
            chunk = await receive()
            size += len(chunk.get("body", b""))
            if size > limit:
                raise HTTPException(status_code=413, detail=message)
            return chunk

        await self.app(scope, counted, send)


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=False,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
