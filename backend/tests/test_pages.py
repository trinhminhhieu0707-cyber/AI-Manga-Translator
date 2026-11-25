import io
import pytest
from fastapi.testclient import TestClient

from tests.conftest import generate_test_image_bytes


@pytest.fixture
def page_setup(client: TestClient):
    p = client.post("/api/v1/projects", json={"title": "Page Test Comic"}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Page Chapter", "chapter_number": 1},
    ).json()

    img1 = generate_test_image_bytes(200, 200, "PNG", color="red")
    img2 = generate_test_image_bytes(200, 200, "PNG", color="green")
    img3 = generate_test_image_bytes(200, 200, "PNG", color="blue")

    files = [
        ("files", ("p1.png", io.BytesIO(img1), "image/png")),
        ("files", ("p2.png", io.BytesIO(img2), "image/png")),
        ("files", ("p3.png", io.BytesIO(img3), "image/png")),
    ]
    client.post(f"/api/v1/chapters/{c['id']}/upload", files=files)
    pages = client.get(f"/api/v1/chapters/{c['id']}/pages").json()
    return p["id"], c["id"], pages


def test_get_page_detail_and_assets(client: TestClient, page_setup):
    project_id, chapter_id, pages = page_setup
    first_page = pages[0]

    res = client.get(f"/api/v1/pages/{first_page['id']}")
    assert res.status_code == 200
    detail = res.json()
    assert detail["id"] == first_page["id"]
    assert len(detail["assets"]) >= 1
    assert detail["assets"][0]["asset_type"] == "thumbnail"


def test_get_page_image_and_thumbnail_files(client: TestClient, page_setup):
    project_id, chapter_id, pages = page_setup
    first_page = pages[0]

    # Get raw image
    img_res = client.get(f"/api/v1/pages/{first_page['id']}/image")
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "image/png"
    assert "public, max-age=" in img_res.headers.get("cache-control", "")
    assert len(img_res.content) > 0

    # Get thumbnail
    thumb_res = client.get(f"/api/v1/pages/{first_page['id']}/thumbnail")
    assert thumb_res.status_code == 200
    assert thumb_res.headers["content-type"] == "image/jpeg"
    assert len(thumb_res.content) > 0


def test_reorder_pages(client: TestClient, page_setup):
    project_id, chapter_id, pages = page_setup
    p1, p2, p3 = pages[0], pages[1], pages[2]

    # Reverse order: p3 -> 1, p2 -> 2, p1 -> 3
    reorder_payload = {
        "orders": [
            {"page_id": p3["id"], "page_number": 1},
            {"page_id": p2["id"], "page_number": 2},
            {"page_id": p1["id"], "page_number": 3},
        ]
    }
    patch_res = client.patch(f"/api/v1/chapters/{chapter_id}/pages/reorder", json=reorder_payload)
    assert patch_res.status_code == 200
    new_pages = patch_res.json()
    assert new_pages[0]["id"] == p3["id"]
    assert new_pages[0]["page_number"] == 1
    assert new_pages[2]["id"] == p1["id"]
    assert new_pages[2]["page_number"] == 3


def test_delete_page(client: TestClient, page_setup):
    project_id, chapter_id, pages = page_setup
    page_to_del = pages[0]

    del_res = client.delete(f"/api/v1/pages/{page_to_del['id']}")
    assert del_res.status_code == 204

    # Verify 404 in DB
    get_res = client.get(f"/api/v1/pages/{page_to_del['id']}")
    assert get_res.status_code == 404

    # Check remaining pages
    rem_res = client.get(f"/api/v1/chapters/{chapter_id}/pages")
    assert len(rem_res.json()) == 2

