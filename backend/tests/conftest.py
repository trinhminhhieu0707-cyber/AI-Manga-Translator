import io
import os
import shutil
import tempfile
from pathlib import Path
from typing import Generator
import pytest
from PIL import Image
from sqlalchemy import create_engine, event, Engine
from sqlalchemy.orm import sessionmaker, Session
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.core.database import get_db, set_sqlite_pragma
from app.models.base import Base
from app.storage.file_store import FileStore
from app.api.v1.projects import get_file_store as project_get_file_store
from app.api.v1.chapters import get_file_store as chapter_get_file_store
from app.api.v1.pages import get_file_store as page_get_file_store
from app.api.v1.bubbles import get_file_store as bubble_get_file_store
from app.main import app


@pytest.fixture(scope="session")
def test_temp_dir() -> Generator[Path, None, None]:
    temp_dir = Path(tempfile.mkdtemp(prefix="comic_trans_test_"))
    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def temp_storage(tmp_path: Path) -> FileStore:
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    return FileStore(storage_dir)


@pytest.fixture
def db_session(tmp_path: Path, monkeypatch) -> Generator[Session, None, None]:
    db_file = tmp_path / "test.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    event.listen(engine, "connect", set_sqlite_pragma)
    Base.metadata.create_all(bind=engine)

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

    # Patch SessionLocal in database and worker modules so background tasks/workers use test DB
    import app.core.database
    import app.pipeline.worker
    monkeypatch.setattr(app.core.database, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(app.pipeline.worker, "SessionLocal", TestingSessionLocal)

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def client(db_session: Session, temp_storage: FileStore) -> Generator[TestClient, None, None]:
    def override_get_db():
        yield db_session

    def override_get_file_store():
        return temp_storage

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[project_get_file_store] = override_get_file_store
    app.dependency_overrides[chapter_get_file_store] = override_get_file_store
    app.dependency_overrides[page_get_file_store] = override_get_file_store
    app.dependency_overrides[bubble_get_file_store] = override_get_file_store

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def generate_test_image_bytes(
    width: int = 100,
    height: int = 100,
    img_format: str = "PNG",
    color: str = "blue",
    exif_orientation: int = None,
) -> bytes:
    """Generate synthetic image bytes using Pillow."""
    img = Image.new("RGB", (width, height), color=color)

    if exif_orientation is not None and img_format.upper() in ("JPEG", "JPG"):
        exif = img.getexif()
        exif[0x0112] = exif_orientation  # 0x0112 is EXIF Orientation tag
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif)
        return buf.getvalue()

    buf = io.BytesIO()
    save_format = "JPEG" if img_format.upper() in ("JPEG", "JPG") else img_format.upper()
    img.save(buf, format=save_format)
    return buf.getvalue()
