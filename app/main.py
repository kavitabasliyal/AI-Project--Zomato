"""FastAPI HTTP surface over RecommendationService."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.catalog.store import BUILD_COMMAND, CatalogNotFoundError, CatalogStore
from app.config import Settings, get_settings
from app.models import Preferences, RecommendationResult
from app.service import (
    PreferenceValidationError,
    RecommendationService,
    SupportsComplete,
)

_WEB_DIR = Path(__file__).resolve().parents[1] / "web"


class HealthResponse(BaseModel):
    """Catalog availability for operators and clients."""

    catalog_loaded: bool
    restaurant_count: int = Field(ge=0)


def create_app(
    *,
    catalog_dir: Path | str | None = None,
    llm: Optional[SupportsComplete] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    """Build the API app. Catalog load failures keep ``/health`` available."""
    resolved_settings = settings if settings is not None else get_settings()
    catalog: CatalogStore | None = None
    catalog_error: str | None = None
    service: RecommendationService | None = None

    try:
        catalog = CatalogStore(catalog_dir)
        service = RecommendationService(
            catalog,
            llm=llm,
            settings=resolved_settings,
        )
    except CatalogNotFoundError as exc:
        catalog_error = str(exc)

    application = FastAPI(
        title="Restaurant Recommender",
        version="0.1.0",
    )
    application.state.catalog = catalog
    application.state.catalog_error = catalog_error
    application.state.service = service
    application.state.settings = resolved_settings

    @application.exception_handler(PreferenceValidationError)
    async def preference_validation_handler(
        _request: Request,
        exc: PreferenceValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": {
                    "field": exc.field,
                    "message": str(exc),
                }
            },
        )

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        store: CatalogStore | None = application.state.catalog
        if store is None:
            return HealthResponse(catalog_loaded=False, restaurant_count=0)
        return HealthResponse(
            catalog_loaded=True,
            restaurant_count=store.restaurant_count,
        )

    @application.get("/api/options")
    def options() -> dict[str, Any]:
        store = _require_catalog(application)
        return store.options()

    @application.post(
        "/api/recommendations",
        response_model=RecommendationResult,
    )
    def recommendations(preferences: Preferences) -> RecommendationResult:
        svc = _require_service(application)
        return svc.recommend(preferences)

    if _WEB_DIR.is_dir():
        index_path = _WEB_DIR / "index.html"
        app_js_path = _WEB_DIR / "app.js"
        app_css_path = _WEB_DIR / "app.css"
        font_dir = _WEB_DIR / "fonts" / "familjen-grotesk"
        font_types = {
            "font.css": "text/css",
            "latin.woff2": "font/woff2",
            "OFL.txt": "text/plain; charset=utf-8",
        }

        @application.get("/")
        def nammacrave_home() -> FileResponse:
            return FileResponse(index_path)

        @application.get("/app.js")
        def nammacrave_app_js() -> FileResponse:
            return FileResponse(
                app_js_path,
                media_type="application/javascript",
            )

        @application.get("/app.css")
        def nammacrave_app_css() -> FileResponse:
            return FileResponse(app_css_path, media_type="text/css")

        @application.get("/fonts/familjen-grotesk/{name}")
        def nammacrave_font(name: str) -> FileResponse:
            media_type = font_types.get(name)
            target = font_dir / name
            if media_type is None or not target.is_file():
                raise HTTPException(status_code=404, detail="Font file not found.")
            return FileResponse(target, media_type=media_type)

    return application


def _require_catalog(application: FastAPI) -> CatalogStore:
    store: CatalogStore | None = application.state.catalog
    if store is None:
        raise HTTPException(
            status_code=503,
            detail=_catalog_missing_detail(application),
        )
    return store


def _require_service(application: FastAPI) -> RecommendationService:
    service: RecommendationService | None = application.state.service
    if service is None:
        raise HTTPException(
            status_code=503,
            detail=_catalog_missing_detail(application),
        )
    return service


def _catalog_missing_detail(application: FastAPI) -> str:
    error = application.state.catalog_error
    if isinstance(error, str) and error.strip():
        return error
    return f"Restaurant catalog not found. Build it with: {BUILD_COMMAND}"


app = create_app()
