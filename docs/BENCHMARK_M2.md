# Benchmark CPU M2a (`docs/BENCHMARK_M2.md`)

## 1. Cấu hình máy đo thực tế
- OS: `Windows-10-10.0.19045-SP0`
- Python (venv): `3.12.9`
- CPU logical/physical: `12` logical threads (ONNX `intra_op_num_threads=4`)
- RAM tổng / trống lúc benchmark: `15.61 GB` / `5.53 GB`
- Bộ mẫu: ảnh tổng hợp Pillow + Noto Sans JP (`backend/tests/fixtures/synthetic_manga/`): `manga_page_01.png` (1200×1700, 6 bubble) và `webtoon_10500px.png` (800×10500, 6 bubble gồm 1 bubble nằm ngay ranh giới tile `y=1280`).

## 2. So sánh Detector theo kích thước đầu vào & biến thể ONNX

| Model Variant | Input Size | Cold Load (s) | Warm Detect / trang (s) | RSS tổng lúc chạy (MB) | Bubbles tìm được | Recall (IoU≥0.5) | Precision (IoU≥0.5) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `detector.onnx` | 480×480 | 0.90s | 0.48s | 338.0 MB | 3/6 | 50.0% (3/6) | 100.0% |
| `detector.onnx` | 640×640 | 0.91s | 0.86s | 406.0 MB | 6/6 | 100.0% (6/6) | 100.0% |
| `detector.onnx` | 800×800 | 0.98s | 1.37s | 469.5 MB | 4/6 | 50.0% (3/6) | 75.0% |
| `detector_int8.onnx` | 640×640 | 0.88s | 1.11s | 359.7 MB | 6/6 | 100.0% (6/6) | 100.0% |
| `detector-v4-s_int8.onnx` | 640×640 | 0.40s | 0.37s | 252.4 MB | 6/6 | 100.0% (6/6) | 100.0% |

## 3. Pipeline đầy đủ (Detection `detector.onnx` 640×640 + OCR `mayocream/manga-ocr-onnx`)
- Thời gian tải model: Detection `1.13s` + OCR `1.27s` (lazy-load 1 lần trong worker).
- **Trang manga thường (`1200×1700`, 6 bubbles)**:
  - Detection (lần chạy ấm): `0.87s`
  - OCR (6 bubbles / các vùng text): `1.87s` (`0.31s`/bubble)
  - Tổng trang: `2.74s`
- **Webtoon dài (`800×10500`, 11 tiles, 6 bubbles)**:
  - Detection (11 tiles + gộp overlap): `11.45s`
  - OCR (6 bubbles): `2.12s`
  - Tổng trang webtoon: `13.57s`
  - Số bubbles tìm được: `6/6` | Recall=`100.0%`, Precision=`100.0%` (không nhân đôi/cắt đôi bubble ở ranh giới `y=1280`).
- **RAM đỉnh tiến trình (`psutil` RSS)**: `937.8 MB` (~`0.92 GB`).

## 4. Đối chiếu OCR ONNX vs PyTorch gốc (`>= 30` crops) & Hiệu chỉnh ngưỡng Confidence
Đo bằng `scripts/eval_ocr_onnx_vs_pytorch.py` trên **32 crop tiếng Nhật** + **5 crop suy giảm chất lượng** (`blur_heavy`, `low_contrast_tiny`, `rotated_sfx`, `clipped_partial`, `halftone_non_text`):
- **Độ khớp `mayocream/manga-ocr-onnx` vs `kha-white/manga-ocr-base` (PyTorch)**:
  - **Exact agreement**: **32 / 32 (100.0%)**
  - **Mean CER giữa ONNX và PyTorch**: **0.00%**
  - Thời gian tải: ONNX `1.01s` vs PyTorch `11.24s`; thời gian chạy ấm trung bình: ONNX `404.2 ms/crop` vs PyTorch `365.8 ms/crop` (bản PyTorch dùng `num_beams=1` có KV-cache, bản ONNX không KV-cache nhưng tiết kiệm đáng kể chi phí nạp & RAM).
- **Hiệu chỉnh tách hai ngưỡng review (`LOW_OCR_CONFIDENCE_THRESHOLD` & `LOW_DETECTION_SCORE_THRESHOLD`)**:
  - Crop đúng hoàn toàn trên tập sạch: `min = 0.8559`, `mean = 0.9908`.
  - Các lỗi OCR thực tế (chèn ký tự `「`/`一`/`。` ở câu 2 cột dọc): confidence trong khoảng `0.8251` – `0.9322` (đa số `<= 0.88`).
  - Crop suy giảm mạnh/nhận diện sai (`low_contrast_tiny`, `rotated_sfx`, `clipped_partial`, `halftone_non_text`): confidence `0.4485` – `0.8371`.
  - **Tách 2 ngưỡng tạm thời**:
    - `LOW_OCR_CONFIDENCE_THRESHOLD = 0.88`: chỉ so với điểm OCR (bắt các ca lỗi OCR / mờ / SFX sai).
    - `LOW_DETECTION_SCORE_THRESHOLD = 0.50`: chỉ so với điểm detector (tránh đánh dấu nhầm các `speech` bubble hợp lệ có điểm detector ~`0.75–0.87`).
    - Kèm danh sách lý do cụ thể (`review_reasons`: `ocr_low`, `detection_low`, `text_free`, `bubble_only`, `text_bubble_orphan`, `ocr_empty`, `ocr_invalidated`).

## 5. Khuyến nghị & Lưu ý giới hạn của bộ đo
- **Lưu ý quan trọng về bộ mẫu**: Bộ ảnh benchmark hiện tại hoàn toàn là **ảnh tổng hợp sinh bằng Pillow** (`backend/tests/fixtures/synthetic_manga/`) nên các chỉ số Recall/Precision ở trên **chỉ mang tính tham khảo kỹ thuật**, chưa phản ánh đầy đủ độ phức tạp của trang truyện scan thật (nhiễu giấy, SFX vẽ tay, nét mảnh, bóng thoại chồng nhau).
- **Hai ngưỡng `LOW_OCR_CONFIDENCE_THRESHOLD = 0.88` và `LOW_DETECTION_SCORE_THRESHOLD = 0.50` là tạm thời**: sẽ được rà soát lại sau khi chạy kiểm thử thực tế trên truyện thật bằng `scripts/debug_detect.py`.
- Giữ kích thước đầu vào detector ở **`640×640`** (tăng lên `800×800` hoặc giảm xuống `480×480` đều làm giảm Recall xuống `50.0%` vì model được train ở `640`).
- Mặc định giữ **`DETECTION_MODEL_VARIANT=fp32` (`detector.onnx`)** (`0.86s`/trang, tổng RAM đỉnh cả Detection + OCR ~`0.92 GB`); có thể chuyển nhanh sang `int8` hoặc `v4-s_int8` (`0.37s`/trang, `252.4 MB` RSS cho detector) qua biến `.env` `DETECTION_MODEL_VARIANT` để đối chiếu trên truyện thật.

