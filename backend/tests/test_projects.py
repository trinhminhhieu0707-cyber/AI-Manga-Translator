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

