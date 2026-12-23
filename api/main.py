"""FastAPI entrypoint for Industrial Blueprint AI."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.blueprint_routes import router as blueprint_router
from api.hazard_routes import router as hazard_router
from api.orchestrator_routes import router as orchestrator_router
from api.safety_zone_routes import router as safety_zone_router
from api.training_routes import router as training_router
from config.settings import get_settings
from config.taxonomy import TAXONOMY_MAP
from src.db.session import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        description="Industrial Blueprint Understanding AI for fire prediction, prevention, and emergency response.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(blueprint_router)
    app.include_router(hazard_router)
    app.include_router(safety_zone_router)
    app.include_router(training_router)
    app.include_router(orchestrator_router)

    @app.get("/", tags=["system"])
    def root():
        return {
            "app": settings.APP_NAME,
            "status": "ok",
            "api_docs": "/docs",
            "health": "/api/health",
            "frontend_dev_url": "http://localhost:5173",
        }

    @app.get("/api/health", tags=["system"])
    def health_check():
        return {
            "status": "ok",
            "service": "agni-blueprint-ai",
            "app": settings.APP_NAME,
            "version": "1.0.0",
            "stage": "production_ready",
            "storage_backend": settings.STORAGE_BACKEND,
            "database_driver": settings.DATABASE_URL.split(":")[0],
            "supported_formats": sorted(settings.allowed_extension_set),
        }

    @app.get("/api/taxonomy", tags=["system"])
    def get_taxonomy():
        return {"taxonomy": {k.value: v for k, v in TAXONOMY_MAP.items()}}

    return app


app = create_app()
