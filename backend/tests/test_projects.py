import pytest
from fastapi.testclient import TestClient
from app.storage.file_store import FileStore
from app.storage.paths import get_project_dir


def test_create_and_get_project(client: TestClient):
    payload = {
        "title": "Manga Adventure 1",
        "description": "A test adventure project",
        "source_language": "ja",
        "target_language": "vi",
        "reading_direction": "rtl",
        "translation_style": "shonen",
        "character_notes": "Hero is male, polite tone.",
    }
    response = client.post("/api/v1/projects", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Manga Adventure 1"
    assert data["source_language"] == "ja"
    assert data["target_language"] == "vi"
    assert data["reading_direction"] == "rtl"
    assert data["status"] == "active"
    project_id = data["id"]

    # Get project detail
    get_res = client.get(f"/api/v1/projects/{project_id}")
    assert get_res.status_code == 200
    detail = get_res.json()
    assert detail["id"] == project_id
    assert detail["chapter_count"] == 0


def test_list_projects(client: TestClient):
    client.post("/api/v1/projects", json={"title": "Project A"})
    client.post("/api/v1/projects", json={"title": "Project B"})

    res = client.get("/api/v1/projects")
    assert res.status_code == 200
    items = res.json()
    assert len(items) >= 2


def test_update_project(client: TestClient):
    res = client.post("/api/v1/projects", json={"title": "Initial Title"})
    project_id = res.json()["id"]

    patch_res = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"title": "Updated Title", "reading_direction": "ltr"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["title"] == "Updated Title"
    assert patch_res.json()["reading_direction"] == "ltr"


def test_update_project_language_and_invalidate_runs(client: TestClient, db_session, temp_storage):
    from app.models.chapter import Chapter
    from app.models.page import Page
    from app.models.processing_run import ProcessingRun

    res = client.post(
        "/api/v1/projects",
        json={"title": "Bleach", "source_language": "en", "target_language": "vi"},
    )
    assert res.status_code == 201
    project_id = res.json()["id"]

    chap = Chapter(project_id=project_id, title="Ch 1", chapter_number=1)
    db_session.add(chap)
    db_session.flush()
    page = Page(
        chapter_id=chap.id,
        page_number=1,
        original_path="projects/x/p1.jpg",
        original_filename="p1.jpg",
        width=800,
        height=1200,
        file_size=1024,
        checksum="abc",
        status="detected",
    )
    db_session.add(page)
    db_session.flush()
    ocr_run = ProcessingRun(
        page_id=page.id,
        stage_name="ocr",
        status="completed",
        input_hash="h1",
        provider="manga_ocr_onnx",
        provider_version="1.0",
    )
    tr_run = ProcessingRun(
        page_id=page.id,
        stage_name="translation",
        status="cached",
        input_hash="h2",
        provider="stub",
        provider_version="1.0",
    )
    db_session.add_all([ocr_run, tr_run])
    db_session.commit()

    # Change source_language from 'en' -> 'ja' -> invalidates ocr & translation runs
    upd = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"source_language": "ja", "target_language": "en"},
    )
    assert upd.status_code == 200
    assert upd.json()["source_language"] == "ja"
    assert upd.json()["target_language"] == "en"

    db_session.expire_all()
    assert db_session.get(ProcessingRun, ocr_run.id).status == "invalidated"
    assert db_session.get(ProcessingRun, tr_run.id).status == "invalidated"


def test_delete_project_removes_disk_directory(client: TestClient, temp_storage: FileStore):
    res = client.post("/api/v1/projects", json={"title": "To Be Deleted"})
    project_id = res.json()["id"]

    # Create dummy folder inside project directory
    proj_dir = get_project_dir(temp_storage.root_path, project_id)
    proj_dir.mkdir(parents=True, exist_ok=True)
    dummy_file = proj_dir / "test.txt"
    dummy_file.write_text("sample content")
    assert proj_dir.exists()

    # Delete project
    del_res = client.delete(f"/api/v1/projects/{project_id}")
    assert del_res.status_code == 204

    # Verify directory on disk was completely cleaned up
    assert not proj_dir.exists()

    # Verify 404 in DB
    get_res = client.get(f"/api/v1/projects/{project_id}")
    assert get_res.status_code == 404

