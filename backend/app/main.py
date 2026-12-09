"""FastAPI application entrypoint, security & telemetry middleware, and SPA static serving."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings, get_settings
from app.observability import OperationalMetrics, configure_logging
from app.routers import (
    admin,
    agents,
    auth,
    claims,
    dashboard,
    health,
    matches,
    media,
    notifications,
    organizations,
    privacy,
    recoveries,
    reports,
)
from app.services.orchestrator import WorkflowOrchestrator
from app.storage.firestore_repo import create_repository
from app.storage.media import create_media_storage

logger = logging.getLogger("reclaimai")


class SecurityAndTelemetryMiddleware(BaseHTTPMiddleware):
    """Attach OWASP security headers, request IDs, structured access logs, and metrics."""

    def __init__(self, app, settings: Settings, metrics: OperationalMetrics) -> None:
        super().__init__(app)
        self.settings = settings
        self.metrics = metrics

    async def dispatch(self, request: Request, call_next):
        req_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        t0 = time.perf_counter()
        response: Response = await call_next(request)
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)

        self.metrics.record_request(response.status_code, duration_ms)

        response.headers["X-Request-ID"] = req_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")

        if not request.url.path.startswith("/api/auth/login"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob: https:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self' https://*.googleapis.com https://*.firebaseio.com; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
        if self.settings.force_hsts or request.headers.get("x-forwarded-proto") == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

        if request.url.path.startswith("/api/"):
            if not request.url.path.startswith("/api/media/reports/"):
                response.headers.setdefault("Cache-Control", "no-store")
            log_level = logging.ERROR if response.status_code >= 500 else logging.INFO
            logger.log(
                log_level,
                "http_request",
                extra={
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
        elif request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def create_app(custom_settings: Optional[Settings] = None) -> FastAPI:
    """Create and configure the ReclaimAI FastAPI application."""
    settings = custom_settings or get_settings()
    configure_logging(settings.log_format, settings.log_level)
    metrics = OperationalMetrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        repo = create_repository(settings)
        media_store = create_media_storage(settings)
        orchestrator = WorkflowOrchestrator(repo, media_store, settings, metrics=metrics)
        app.state.settings = settings
        app.state.repo = repo
        app.state.media = media_store
        app.state.orchestrator = orchestrator
        app.state.metrics = metrics
        yield
        if hasattr(repo, "close"):
            repo.close()

    app = FastAPI(
        title="ReclaimAI API",
        version="2.0.0",
        docs_url="/api/docs" if settings.environment != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.environment != "production" else None,
        lifespan=lifespan,
    )

    if settings.cors_origins_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-Reclaim-Request", "Idempotency-Key"],
        )

    app.add_middleware(SecurityAndTelemetryMiddleware, settings=settings, metrics=metrics)

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        if isinstance(exc.detail, dict) and "code" in exc.detail and "message" in exc.detail:
            payload = {"error": exc.detail}
        else:
            payload = {
                "error": {
                    "code": f"http_{exc.status_code}",
                    "message": str(exc.detail) if exc.detail else "The request could not be completed.",
                }
            }
        return JSONResponse(status_code=exc.status_code, content=payload, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_failed",
                    "message": "Check the submitted fields and try again.",
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled server exception", extra={"path": request.url.path})
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected service error occurred. Please retry.",
                }
            },
        )

    api_routers = [
        health.router,
        auth.router,
        organizations.router,
        privacy.router,
        dashboard.router,
        reports.router,
        matches.router,
        claims.router,
        notifications.router,
        recoveries.router,
        agents.router,
        admin.router,
        media.router,
    ]
    for r in api_routers:
        app.include_router(r, prefix="/api")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def api_not_found(rest: str):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "not_found", "message": "API endpoint not found."}},
        )

    dist_dir = settings.resolved_frontend_dist
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        media_dir = dist_dir / "media"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")
        if media_dir.is_dir():
            app.mount("/media", StaticFiles(directory=str(media_dir)), name="spa-media")

        @app.get("/{full_path:path}")
        async def spa_fallback(full_path: str):
            if full_path:
                candidate = (dist_dir / full_path).resolve()
                if candidate.is_relative_to(dist_dir) and candidate.is_file():
                    return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
