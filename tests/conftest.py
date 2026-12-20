"""Pytest fixtures providing isolated temp database, storage, and FastAPI test client."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from api.dependencies import get_pipeline_service
from api.main import create_app
from config.settings import Settings, get_settings
from src.blueprint_pipeline import BlueprintPipelineService
from src.db.models import Base
from src.db.session import get_db
from src.events.bus import BlueprintEventBus
from src.storage.object_store import LocalObjectStore


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'test_blueprint_ai.db').as_posix()}",
        STORAGE_BACKEND="local",
        LOCAL_RAW_DIR=tmp_path / "raw",
        LOCAL_PROCESSED_DIR=tmp_path / "processed",
        LOCAL_OUTPUTS_DIR=tmp_path / "outputs",
        EVENT_BUS_BACKEND="memory",
        API_KEY="",
    )


@pytest.fixture()
def client(test_settings: Settings):
    engine = create_engine(
        test_settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

    store = LocalObjectStore(test_settings)
    event_bus = BlueprintEventBus(test_settings)
    pipeline_service = BlueprintPipelineService(
        settings=test_settings,
        store=store,
        event_bus=event_bus,
    )

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_service

    with TestClient(app) as test_client:
        test_client.event_bus = event_bus  # type: ignore[attr-defined]
        yield test_client

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
