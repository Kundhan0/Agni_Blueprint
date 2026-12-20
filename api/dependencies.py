"""FastAPI dependency providers for database sessions, auth, and pipeline services."""

from fastapi import Depends, Header, HTTPException, status

from config.settings import Settings, get_settings
from src.blueprint_pipeline import BlueprintPipelineService
from src.events.bus import get_event_bus
from src.storage.object_store import get_object_store


def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Enforce X-API-Key when API_KEY is configured in environment."""
    if not settings.API_KEY:
        return "dev_anonymous"
    if x_api_key != settings.API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )
    return "api_client"


def get_pipeline_service(settings: Settings = Depends(get_settings)) -> BlueprintPipelineService:
    """Construct pipeline service bound to active settings."""
    return BlueprintPipelineService(
        settings=settings,
        store=get_object_store(settings),
        event_bus=get_event_bus(settings),
    )
