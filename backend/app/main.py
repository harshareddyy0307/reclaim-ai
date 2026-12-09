"""FastAPI application entrypoint, security middleware, and SPA static serving."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings, get_settings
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
    recoveries,
    reports,
)
from app.services.orchestrator import WorkflowOrchestrator
from app.storage.firestore_repo import create_repository
from app.storage.media import create_media_storage

logger = logging.getLogger("reclaimai")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach OWASP security headers and safe cache controls."""

    def __init__(self, app, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

        # CSP tailored for compiled Vite React app + Firebase Auth (when enabled)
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
        elif request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def create_app(custom_settings: Optional[Settings] = None) -> FastAPI:
    """Create and configure the ReclaimAI FastAPI application."""
    settings = custom_settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        repo = create_repository(settings)
        media_store = create_media_storage(settings)
        orchestrator = WorkflowOrchestrator(repo, media_store, settings)
        app.state.settings = settings
        app.state.repo = repo
        app.state.media = media_store
        app.state.orchestrator = orchestrator
        yield
        if hasattr(repo, "close"):
            repo.close()

    app = FastAPI(
        title="ReclaimAI API",
        version="1.0.0",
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

    app.add_middleware(SecurityHeadersMiddleware, settings=settings)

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
        logger.exception("Unhandled server exception on %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected service error occurred. Please retry.",
                }
            },
        )

    # Register all API routes under /api
    api_routers = [
        health.router,
        auth.router,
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

    # Never fall through /api/* to SPA HTML
    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def api_not_found(rest: str):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "not_found", "message": "API endpoint not found."}},
        )

    # Serve compiled React frontend if present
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
            # Serve static root files (e.g. robots.txt) if directly present inside dist
            if full_path:
                candidate = (dist_dir / full_path).resolve()
                if str(candidate).startswith(str(dist_dir)) and candidate.is_file():
                    return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
