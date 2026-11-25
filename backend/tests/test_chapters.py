import pytest
from fastapi.testclient import TestClient
from app.storage.file_store import FileStore
from app.storage.paths import get_chapter_dir


def test_create_and_get_chapter(client: TestClient):
    # Create project first
    p_res = client.post("/api/v1/projects", json={"title": "Comic Project"})
    project_id = p_res.json()["id"]

    # Create chapter
    ch_payload = {
        "title": "Chapter 1: The Beginning",
        "chapter_number": 1,
        "summary": "First chapter introduction",
    }
    res = client.post(f"/api/v1/projects/{project_id}/chapters", json=ch_payload)
    assert res.status_code == 201
    ch_data = res.json()
    assert ch_data["chapter_number"] == 1
    assert ch_data["project_id"] == project_id
    chapter_id = ch_data["id"]

    # Get chapter detail
    get_res = client.get(f"/api/v1/chapters/{chapter_id}")
    assert get_res.status_code == 200
    assert get_res.json()["title"] == "Chapter 1: The Beginning"
    assert get_res.json()["page_count"] == 0


def test_duplicate_chapter_number_conflict(client: TestClient):
    p_res = client.post("/api/v1/projects", json={"title": "Comic Project 2"})
    project_id = p_res.json()["id"]

    client.post(
        f"/api/v1/projects/{project_id}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    )

    # Second creation with same chapter_number should conflict (409)
    res = client.post(
        f"/api/v1/projects/{project_id}/chapters",
        json={"title": "Ch 1 Duplicate", "chapter_number": 1},
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CONFLICT"


def test_delete_chapter_removes_disk_directory(client: TestClient, temp_storage: FileStore):
    p_res = client.post("/api/v1/projects", json={"title": "Comic Project 3"})
    project_id = p_res.json()["id"]

    ch_res = client.post(
        f"/api/v1/projects/{project_id}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    )
    chapter_id = ch_res.json()["id"]

    ch_dir = get_chapter_dir(temp_storage.root_path, project_id, 1)
    ch_dir.mkdir(parents=True, exist_ok=True)
    dummy_file = ch_dir / "dummy.png"
    dummy_file.write_bytes(b"dummy")
    assert ch_dir.exists()

    del_res = client.delete(f"/api/v1/chapters/{chapter_id}")
    assert del_res.status_code == 204
    assert not ch_dir.exists()

