# Benchmark CPU M3a (`docs/BENCHMARK_M3.md`)

> [!NOTE]
> Toàn bộ số liệu dưới đây được đo trực tiếp trên bộ **ảnh tổng hợp sinh bằng Pillow + Noto Sans JP** (`backend/tests/fixtures/synthetic_manga/` và `synthetic_regions_source.png`), **chỉ mang tính tham khảo kỹ thuật**. Kết quả trên truyện scan thật (nhiễu giấy, screentone dày, chữ sát viền, nét mảnh) cần đo thêm tại local bằng `scripts/debug_inpaint.py <thư_mục_truyện_thật>`.

---

## 1. Cấu hình máy đo thực tế
- **OS**: `Windows-10-10.0.19045-SP0`
- **CPU**: `12` logical threads (`Intel Core i7-10850H`), ONNX Runtime `intra_op_num_threads=4`
- **RAM tổng / trống lúc benchmark**: `15.61 GB` / `4.81 GB`
- **Python (venv)**: `3.12.9` (`opencv-python-headless 5.1.0.95`, `pillow 13.0.0`, `numpy 2.5.5`, `onnxruntime 1.32.0`)
- **Nhà cung cấp Inpainting M3a**: `OpenCVInpaintProvider` (`opencv_inpaint` v1.0.0 — `solid_fill`, `opencv_telea`, `opencv_ns`). `LaMa ONNX` giữ trạng thái `NOT_IMPLEMENTED`.

---

## 2. Thời gian & RAM theo phương pháp (đo bằng `scripts/debug_inpaint.py --synthetic-benchmark`)

| Bộ ảnh / Kích thước | Số bubble | Phương pháp | Thời gian Inpaint (ms) | RAM đỉnh (`psutil` RSS) | Ghi chú |
|---|---:|---|---:|---:|---|
| `synthetic_regions_source.png` (`900×900`) | 4 | `auto` | **62.5 ms** | `89.1 MB` | Chọn `solid_fill` cho nền phẳng, `opencv_telea` cho `complex_bg` (`needs_review`) |
| `synthetic_regions_source.png` (`900×900`) | 4 | `solid_fill` | **50.3 ms** | `90.0 MB` | Cả 4 vùng (vùng `complex_bg` vẫn gắn `needs_review`) |
| `synthetic_regions_source.png` (`900×900`) | 4 | `opencv_telea` | **67.2 ms** | `90.0 MB` | ~`9.4 – 19.2 ms` / bubble |
| `synthetic_regions_source.png` (`900×900`) | 4 | `opencv_ns` | **71.5 ms** | `90.3 MB` | ~`8.8 – 21.4 ms` / bubble |
| `manga_page_01.png` (`1200×1700`) | 6 | `auto` (`solid_fill`) | **91.9 ms** | `109.3 MB` | ~`12.5 – 16.4 ms` / bubble |
| `manga_page_01.png` (`1200×1700`) | 6 | `solid_fill` | **89.3 ms** | `109.4 MB` | ~`13.0 – 14.9 ms` / bubble |
| `manga_page_01.png` (`1200×1700`) | 6 | `opencv_telea` | **150.2 ms** | `109.8 MB` | ~`22.0 – 26.2 ms` / bubble |
| `manga_page_01.png` (`1200×1700`) | 6 | `opencv_ns` | **178.8 ms** | `109.8 MB` | ~`22.9 – 40.7 ms` / bubble |
| **`webtoon_10500px.png` (`800×10500`)** | 6 | `auto` (`solid_fill`) | **88.2 ms** | **`212.5 MB`** | Xử lý theo crop; không bùng RAM |
| **`webtoon_10500px.png` (`800×10500`)** | 6 | `solid_fill` | **86.0 ms** | **`212.5 MB`** | ~`12.6 – 16.6 ms` / bubble |
| **`webtoon_10500px.png` (`800×10500`)** | 6 | `opencv_telea` | **295.4 ms** | **`213.1 MB`** | ~`32.6 – 64.1 ms` / bubble |
| **`webtoon_10500px.png` (`800×10500`)** | 6 | `opencv_ns` | **152.9 ms** | **`213.2 MB`** | ~`20.0 – 30.2 ms` / bubble |

### Pipeline end-to-end (Detector ONNX thật `detector.onnx` 640×640 + M3a `auto` trên `manga_page_01.png`)
- **Detection**: `1871.3 ms` (lần chạy lạnh/đầu trong script), phát hiện `6/6` bubble.
- **Inpainting M3a (`auto`)**: **`91.7 ms`** (`11.2 – 16.8 ms` / bubble), toàn bộ `6/6` chọn `uniform_white` → `solid_fill` (`quality_flag=ok`).
- **RAM đỉnh tiến trình (`psutil` RSS)**: **`379.8 MB`**.

---

## 3. Phân loại theo từng loại vùng trên `synthetic_regions_source.png` (`auto`)

| Region ID | Loại vùng (`region_class`) | `ring_std` | `dominant_ratio` | `edge_density` | `mask_px` | Phương pháp chọn | Cờ chất lượng | Thời gian (`auto`) |
|---|---|---:|---:|---:|---:|---|---|---:|
| `reg_white` | `uniform_white` | `0.00` | `1.000` | `0.000` | `3694` | `solid_fill` | `ok` | `18.62 ms` |
| `reg_solid` | `uniform_solid` | `0.00` | `1.000` | `0.000` | `4624` | `solid_fill` | `ok` | `15.26 ms` |
| `reg_grad` | `uniform_solid` *(vòng cục bộ `8px`)* | `6.67` | `1.000` | `0.000` | `3115` | `solid_fill` | `ok` | `6.20 ms` |
| `reg_comp` | `complex_bg` *(screentone bàn cờ)* | `47.43` | `0.528` | `0.890` | `11042` | `opencv_telea` | **`needs_review`** | `19.57 ms` |

---

## 4. Hướng dẫn tinh chỉnh ngưỡng trên trang truyện thật

```powershell
# Xuất ảnh before/after/mask/overlay và báo cáo JSON vào debug_output/inpaint/
backend\.venv\Scripts\python.exe scripts\debug_inpaint.py test_samples\real --method auto --dilate 4

# Thử nới hoặc siết ngưỡng từ CLI (hoặc đặt vào .env)
backend\.venv\Scripts\python.exe scripts\debug_inpaint.py test_samples\real --uniform-max-std 12.0 --complex-min-edge 0.12
```

- Các biến `.env` tương ứng trong `Settings` (`backend/app/config.py`):
  - `INPAINT_UNIFORM_WHITE_MIN_LUMA` (`232.0`), `INPAINT_UNIFORM_MAX_STD` (`10.0`), `INPAINT_UNIFORM_MIN_DOMINANT_RATIO` (`0.88`), `INPAINT_UNIFORM_DOMINANT_TOL` (`12`)
  - `INPAINT_SIMPLE_MAX_STD` (`28.0`), `INPAINT_SIMPLE_MIN_DOMINANT_RATIO` (`0.15`), `INPAINT_COMPLEX_MIN_EDGE_DENSITY` (`0.14`)
  - `INPAINT_MAX_RING_TRIM_FRACTION` (`0.50`) — **ngưỡng khởi điểm** cho tỷ lệ cắt vòng tham chiếu
  - `INPAINT_DEFAULT_DILATE_PX` (`4`), `INPAINT_BUBBLE_BORDER_INSET_PX` (`3`), `INPAINT_FEATHER_PX` (`2`), `INPAINT_MAX_ASSET_VERSIONS` (`3`)

---

## 5. Phân loại nền v1.2.0 & ngưỡng khởi điểm `INPAINT_MAX_RING_TRIM_FRACTION=0.50`

- Classifier `v1.2.0` lưu cả 4 số đo thô trước khi loại góc ngoài elip / viền bubble vào `inpaint_report.json` và API `inpaint/info` (`raw_ring_std`, `raw_dominant_ratio`, `ring_trimmed_ratio`, `ellipse_applied`).
- **Ngưỡng khởi điểm (`INPAINT_MAX_RING_TRIM_FRACTION=0.50`)**:
  - Giá trị `0.50` (50%) hiện là **ngưỡng khởi điểm được hiệu chỉnh tạm từ 3 trang thật sẵn có** trong `test_samples/real/` (`ccjdo.webp`, `haclong2.jpg`, `tr.webp`), nơi bubble hẹp nhất đạt `ring_trimmed_ratio = 45.0%` (`tr.webp b_007`).
  - Khi bộ mẫu thật có thêm ảnh (đặc biệt trang lệch/screentone nặng còn thiếu trong hồi quy), cần chạy lại `scripts/debug_inpaint.py test_samples/real` và điều chỉnh ngưỡng này trong `.env` nếu thấy dấu hiệu cắt quá đà hoặc gắn cờ nhầm.
  - Nếu `ring_trimmed_ratio > INPAINT_MAX_RING_TRIM_FRACTION`, hệ thống chuyển vùng về `complex_bg`, không dùng `solid_fill` và gắn cờ `needs_review` (`reason="excessive_ring_trim_review"`). Trên UI, cột danh sách bubble và thẻ chi tiết hiển thị tooltip `ring_trimmed_ratio` và cảnh báo trực quan khi đạt từ `40%` trở lên (sát ngưỡng `50%`).

---

## 6. Kích thước file PNG & thời gian lưu (Trang thường vs Webtoon 10.500 px)

Hiện tại [pipeline/stages/inpainting.py](../backend/app/pipeline/stages/inpainting.py) lưu `inpainted_v{N}.png` và `mask_v{N}.png` bằng Pillow mặc định (`format="PNG"`, tức `compress_level=6`). Đo thực tế encode + ghi đĩa trên máy cấu hình mục 1:

| Ảnh / Kích thước | PNG mặc định (`lvl=6`) | PNG `compress_level=1` | PNG `compress_level=9` | WebP lossless (`method=4`) | WebP lossless (`method=6`) |
|---|---:|---:|---:|---:|---:|
| `tr.webp` (`562×853`, thường) | `389.2 KB` (`44.6 ms`) + mask `1.3 KB` (`1.2 ms`) | `487.6 KB` (`13.8 ms`) | `387.3 KB` (`77.2 ms`) | **`193.4 KB`** (`72.9 ms`) + mask `0.1 KB` | `194.4 KB` (`83.7 ms`) |
| `haclong2.jpg` (`462×663`, thường) | `307.4 KB` (`16.7 ms`) + mask `1.0 KB` (`0.9 ms`) | `378.7 KB` (`9.7 ms`) | `306.6 KB` (`56.8 ms`) | `149.9 KB` (`210.8 ms`) + mask `0.1 KB` | **`147.3 KB`** (`393.3 ms`) |
| `ccjdo.webp` (`584×838`, thường) | `509.4 KB` (`32.0 ms`) + mask `1.3 KB` (`1.3 ms`) | `642.8 KB` (`16.7 ms`) | `506.5 KB` (`105.7 ms`) | **`265.9 KB`** (`117.0 ms`) + mask `0.1 KB` | `267.3 KB` (`135.1 ms`) |
| `manga_page_01.png` (`1200×1700`, tổng hợp) | `69.4 KB` (`31.3 ms`) + mask `2.8 KB` (`2.7 ms`) | `125.6 KB` (`27.3 ms`) | `64.8 KB` (`103.7 ms`) | **`20.0 KB`** (`102.5 ms`) + mask `0.2 KB` | **`20.0 KB`** (`83.8 ms`) |
| `webtoon_10500px_clean_manga` (`800×10500`, nền phẳng) | `46.7 KB` (`85.2 ms`) + mask `9.5 KB` (`10.2 ms`) | `256.0 KB` (`55.7 ms`) | `38.5 KB` (`150.0 ms`) | **`1.7 KB`** (`267.7 ms`) + mask `0.4 KB` | **`1.7 KB`** (`174.0 ms`) |
| `webtoon_10500px_real_tiled` (`800×10500`, scan ghép) | `6573.0 KB` (`494.0 ms`) + mask `9.5 KB` (`10.7 ms`) | `8880.2 KB` (`259.3 ms`) | `6539.5 KB` (`1543.3 ms`) | **`3549.6 KB`** (`4589.9 ms`) + mask `0.4 KB` | `3556.6 KB` (`5347.1 ms`) |

- Bổ sung WebP lossless nhanh trên `webtoon_10500px_real_tiled` (`method=0`): `4732.3 KB` trong `2567.7 ms` (trên `tr.webp`: `219.1 KB` trong `59.4 ms`).
- **Nhận xét & Đề xuất**:
  1. **Không nên tăng PNG lên `compress_level=9`**: hầu như không giảm dung lượng (chỉ giảm ~0.3%–0.6%, ví dụ `6573 KB -> 6539 KB`), nhưng thời gian lưu chậm hơn **2.0–3.4 lần** (`~1.54s` cho webtoon dài).
  2. **Trang thường (~300–510 KB PNG, 17–46 ms)**: PNG mặc định `compress_level=6` nhanh, lossless chuẩn chỉnh và dung lượng ổn; kết hợp giới hạn `INPAINT_MAX_ASSET_VERSIONS=3` không gây phình đĩa đáng kể.
  3. **Webtoon scan dài (`~6.4 MB` PNG/version, ~500 ms)**: nếu lưu nhiều chapter webtoon (ví dụ 100 trang × 3 phiên bản ~ 1.9 GB), nên mở tùy chọn cấu hình lưu **WebP lossless** (giảm **46%–52%** dung lượng xuống ~`3.5 MB` ở `method=4` hoặc `4.6 MB` ở `method=0`, đánh đổi ~`2.6–4.6 giây` CPU lúc lưu job nền) và/hoặc giảm `INPAINT_MAX_ASSET_VERSIONS=1..2` cho webtoon dài.
