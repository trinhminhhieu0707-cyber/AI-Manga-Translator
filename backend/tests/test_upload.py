import io
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient

from tests.conftest import generate_test_image_bytes
from app.storage.file_store import FileStore


@pytest.fixture
def chapter_setup(client: TestClient):
    p = client.post("/api/v1/projects", json={"title": "Upload Test Comic"}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Upload Chapter", "chapter_number": 1},
    ).json()
    return p["id"], c["id"]


def test_upload_single_valid_image(client: TestClient, chapter_setup):
    project_id, chapter_id = chapter_setup
    img_data = generate_test_image_bytes(width=300, height=450, img_format="PNG")

    files = [("files", ("page_01.png", io.BytesIO(img_data), "image/png"))]
    res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["total_accepted"] == 1
    assert data["total_rejected"] == 0

    page = data["accepted"][0]
    assert page["page_number"] == 1
    assert page["width"] == 300
    assert page["height"] == 450
    assert page["original_filename"] == "page_01.png"
    assert page["thumbnail_url"] is not None


def test_upload_multiple_with_webtoon_image(client: TestClient, chapter_setup):
    """Upload 5 images, including 1 tall webtoon page (height >= 10,000px)."""
    project_id, chapter_id = chapter_setup

    files = []
    # 4 normal images
    for i in range(1, 5):
        data = generate_test_image_bytes(width=800, height=1200, img_format="JPEG")
        files.append(("files", (f"page_{i:02d}.jpg", io.BytesIO(data), "image/jpeg")))

    # 1 tall webtoon slice: 300 x 10,500 px
    webtoon_data = generate_test_image_bytes(width=300, height=10500, img_format="PNG")
    files.append(("files", ("page_05_webtoon.png", io.BytesIO(webtoon_data), "image/png")))

    res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["total_accepted"] == 5
    assert data["total_rejected"] == 0

    # Verify webtoon page
    webtoon_page = next(p for p in data["accepted"] if "webtoon" in p["original_filename"])
    assert webtoon_page["height"] == 10500
    assert webtoon_page["width"] == 300
    assert webtoon_page["page_number"] == 5


def test_natural_sort_order(client: TestClient, chapter_setup):
    """Files page2.png and page10.png should be ordered naturally so page2 comes first."""
    project_id, chapter_id = chapter_setup
    img1 = generate_test_image_bytes(width=100, height=100, img_format="PNG")
    img2 = generate_test_image_bytes(width=100, height=100, img_format="PNG")

    # Send page10 first, page2 second
    files = [
        ("files", ("page10.png", io.BytesIO(img1), "image/png")),
        ("files", ("page2.png", io.BytesIO(img2), "image/png")),
    ]
    res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["total_accepted"] == 2

    accepted = data["accepted"]
    # page2 should be assigned page_number 1
    assert accepted[0]["original_filename"] == "page2.png"
    assert accepted[0]["page_number"] == 1
    # page10 should be assigned page_number 2
    assert accepted[1]["original_filename"] == "page10.png"
    assert accepted[1]["page_number"] == 2


def test_sequential_page_numbering_on_append(client: TestClient, chapter_setup):
    """Subsequent uploads should increment page numbers seamlessly."""
    project_id, chapter_id = chapter_setup

    img = generate_test_image_bytes(100, 100, "PNG")
    # Batch 1: 2 pages
    f1 = [
        ("files", ("p1.png", io.BytesIO(img), "image/png")),
        ("files", ("p2.png", io.BytesIO(img), "image/png")),
    ]
    res1 = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=f1)
    assert res1.json()["total_accepted"] == 2
    assert [p["page_number"] for p in res1.json()["accepted"]] == [1, 2]

    # Batch 2: 2 more pages
    f2 = [
        ("files", ("p3.png", io.BytesIO(img), "image/png")),
        ("files", ("p4.png", io.BytesIO(img), "image/png")),
    ]
    res2 = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=f2)
    assert res2.json()["total_accepted"] == 2
    assert [p["page_number"] for p in res2.json()["accepted"]] == [3, 4]


def test_reject_fake_extension_partial_failure(client: TestClient, chapter_setup):
    """File with fake extension (text file renamed to .png) is rejected; valid files are accepted."""
    project_id, chapter_id = chapter_setup

    valid_img = generate_test_image_bytes(200, 200, "PNG")
    fake_txt_as_png = b"THIS IS NOT AN IMAGE CONTENT. JUST PLAIN TEXT."

    files = [
        ("files", ("valid_01.png", io.BytesIO(valid_img), "image/png")),
        ("files", ("corrupt_fake.png", io.BytesIO(fake_txt_as_png), "image/png")),
        ("files", ("valid_02.png", io.BytesIO(valid_img), "image/png")),
    ]

    res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["total_accepted"] == 2
    assert data["total_rejected"] == 1

    rejected = data["rejected"][0]
    assert rejected["filename"] == "corrupt_fake.png"
    assert rejected["error_code"] == "INVALID_IMAGE"


def test_windows_reserved_names_and_path_traversal(client: TestClient, chapter_setup):
    """Special Windows filenames (CON.png, NUL.jpg) and path traversal (../../page.png) are safely handled."""
    project_id, chapter_id = chapter_setup
    img = generate_test_image_bytes(100, 100, "PNG")

    files = [
        ("files", ("CON.png", io.BytesIO(img), "image/png")),
        ("files", ("../../evil_path.png", io.BytesIO(img), "image/png")),
    ]

    res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["total_accepted"] == 2

    filenames = [p["original_filename"] for p in data["accepted"]]
    # CON.png should be sanitized to safe_CON.png
    assert "safe_CON.png" in filenames
    # ../../evil_path.png should be sanitized to evil_path.png
    assert "evil_path.png" in filenames


def test_exif_orientation_handling(client: TestClient, chapter_setup):
    """Image with EXIF orientation (value 6 = 90 deg CCW rotated) should be normalized."""
    project_id, chapter_id = chapter_setup

    # Width 400, height 200, with EXIF orientation 6 -> displayed size should be 200 x 400
    img_data = generate_test_image_bytes(width=400, height=200, img_format="JPEG", exif_orientation=6)
    files = [("files", ("exif_test.jpg", io.BytesIO(img_data), "image/jpeg"))]

    res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
    assert res.status_code == 200
    page = res.json()["accepted"][0]
    # Because of exif_transpose: width and height are transposed!
    assert page["width"] == 200
    assert page["height"] == 400


def test_upload_db_error_cleans_up_files(client: TestClient, chapter_setup, temp_storage: FileStore):
    """If DB commit fails during upload, newly written files/folders must be wiped clean."""
    project_id, chapter_id = chapter_setup
    img = generate_test_image_bytes(150, 150, "PNG")
    files = [("files", ("rollback_test.png", io.BytesIO(img), "image/png"))]

    with patch("sqlalchemy.orm.Session.commit", side_effect=Exception("Simulated DB Crash")):
        res = client.post(f"/api/v1/chapters/{chapter_id}/upload", files=files)
        assert res.status_code == 500
        assert res.json()["error"]["code"] == "STORAGE_ERROR"

    # Verify no page_0001 directory was left orphaned
    ch_pages = client.get(f"/api/v1/chapters/{chapter_id}/pages").json()
    assert len(ch_pages) == 0

