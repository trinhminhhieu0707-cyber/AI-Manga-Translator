# AI Comic Translator

Ứng dụng web mã nguồn mở hỗ trợ nhận diện khung thoại/chữ, OCR, xóa chữ (inpainting), dịch theo ngữ cảnh bằng LLM và xuất trang truyện đã dịch (giấy phép **GPL-3.0**, xem [`LICENSE`](./LICENSE) và [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md)).

> **Lưu ý phát triển & bản quyền:**
> - Dự án **đang trong quá trình phát triển**, chưa hoàn thiện toàn bộ luồng đầu-cuối.
> - Repo **không** chứa truyện tranh có bản quyền hay model weights; người dùng tự nhập tệp ảnh cục bộ của mình và tự tải model qua `scripts/download_models.py`.
> - **Đã hoàn thành:** **M1** (Upload, SQLite WAL, Worker độc lập, WebSocket), **M2a/M2b** (Detection, OCR tiếng Nhật + tiếng Anh, Reading Order, giao diện chỉnh sửa khung/OCR), **M3a/M3b** (Tạo mặt nạ & Inpainting OpenCV cục bộ, gợi ý `text_free`), **M4a** (Backend dịch thuật ngữ cảnh qua Gemini API, lưu khóa bằng OS Keyring).
> - **Chưa hoàn thành:** **M4b** (Giao diện tab Dịch & Glossary), **M5** (Typesetting / chèn chữ), **M6–M7** (Konva editor & Export).
> - Chi tiết license xem [`docs/MODEL_LICENSES.md`](./docs/MODEL_LICENSES.md); benchmark xem [`docs/BENCHMARK_M2.md`](./docs/BENCHMARK_M2.md) và [`docs/BENCHMARK_M3.md`](./docs/BENCHMARK_M3.md).

---

## 1. Yêu cầu hệ thống

- **Backend**: Python 3.11+ (đã kiểm tra trên Python 3.12.9)
- **Frontend**: Node.js 18+ (đã kiểm tra trên Node.js v24.11.0, npm v11.6.1)
- **Hệ điều hành**: Windows / Linux / macOS (Ưu tiên Windows CPU)

---

## 2. Cấu trúc dự án

```
AI Comic Translator/
├── backend/
│   ├── app/
│   │   ├── api/v1/{projects,chapters,pages,jobs}.py
│   │   ├── core/{database,exceptions,logging}.py
│   │   ├── imaging/{validate.py,thumbnail.py}
│   │   ├── models/{base,project,chapter,page,asset,job,worker}.py
│   │   ├── pipeline/worker.py             # Dedicated Worker process (atomic claim, heartbeat thread)
│   │   ├── schemas/{common,project,chapter,page,job}.py
│   │   ├── services/{project_service,chapter_service,upload_service,page_service,job_service,reaper_service}.py
│   │   ├── storage/{paths.py,file_store.py}
│   │   └── websocket/job_events.py
│   ├── migrations/versions/
│   │   ├── 0001_initial_schema.py
│   │   └── 0002_worker_heartbeat.py
│   ├── tests/{test_projects,test_chapters,test_upload,test_pages,test_jobs}.py
│   ├── alembic.ini
│   ├── .env                               # Nguồn cấu hình duy nhất của Backend & Worker (copy từ .env.example)
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── components/{common,dashboard,project,chapter,pages,upload}/
│   │   ├── hooks/{useProjects,useChapters,usePages,useHealth,useJobProgress}.ts
│   │   ├── layouts/RootLayout.tsx
│   │   ├── pages/{DashboardPage,ProjectDetailPage,ChapterDetailPage,SettingsPage,NotFoundPage}.tsx
│   │   ├── services/{apiClient,projectsApi,chaptersApi,pagesApi,jobsApi}.ts
│   │   ├── stores/{uiStore,uploadQueueStore}.ts
│   │   ├── test/{setup,fileValidation,naturalSort,uploadQueue,apiClient}.test.ts
│   │   ├── types/index.ts
│   │   └── utils/{fileValidation,naturalSort}.ts
│   ├── package.json
│   ├── vite.config.ts
│   └── tailwind.config.js
├── storage/projects/
├── start_dev.ps1                          # Script khởi động tự động 3 tiến trình
├── .env.example                           # Mẫu cấu hình tham khảo (copy vào backend/.env khi cần tùy chỉnh)
├── .gitignore
└── README.md
```

---

## 3. Kiến trúc Worker & Xử lý bất đồng bộ (Spec v3)

Để đảm bảo tính tin cậy tuyệt đối và không phụ thuộc vào tiến trình API:
1. **API Server (FastAPI)**: Chỉ tiếp nhận yêu cầu từ client, ghi bản ghi Job với trạng thái `PENDING` vào database SQLite (WAL mode). API **không** trực tiếp chạy tác vụ nặng.
2. **Worker Process độc lập (`app.pipeline.worker`)**:
   - Chạy thành một tiến trình Python riêng biệt.
   - Nhận job nguyên tử (`atomic claim`) bằng câu lệnh `UPDATE processing_jobs SET status='running' WHERE status='pending'` để loại bỏ hoàn toàn khả năng 2 worker nhận trùng job.
   - Luồng nền `JobHeartbeatThread` định kỳ cập nhật `updated_at` mỗi 3s trong suốt thời gian xử lý stage (dù stage nặng kéo dài).
   - Đăng ký và cập nhật nhịp tim trong bảng `worker_heartbeats`.
   - Worker **chỉ ghi vào SQLite**, không kết nối WebSocket trực tiếp, đảm bảo an toàn đa tiến trình.
3. **Reaper Background Task**: Chạy trong API Server khi khởi động và định kỳ mỗi 30s. Tự động đánh dấu các job `RUNNING` thành `FAILED` nếu heartbeat của worker đã quá hạn (`WORKER_TIMEOUT_SECONDS >= 60s`), giải quyết triệt để trường hợp worker bị crash hoặc tắt đột ngột.
4. **WebSocket & Polling dự phòng**:
   - WebSocket `/api/v1/jobs/{job_id}/ws` đọc snapshot trạng thái từ DB một cách non-blocking (`run_in_threadpool`), đẩy xuống client khi có thay đổi và đóng kết nối khi job kết thúc.
   - Frontend kích hoạt cơ chế Polling dự phòng mỗi 1.5s nếu WebSocket bị ngắt. Cả hai luồng dữ liệu đều được kiểm soát thứ tự bằng `updated_at` (bỏ qua bản tin cũ đến muộn).

---

## 4. Cài đặt & Khởi chạy ứng dụng

> **Cấu hình môi trường (`.env` duy nhất):** Backend (`uvicorn`), Worker (`app.pipeline.worker`) và các script chỉ đọc **một file duy nhất** là `backend/.env` (được cố định qua đường dẫn `BACKEND_DIR / ".env"` trong `backend/app/config.py`). Để tùy chỉnh ngưỡng hoặc cấu hình local, hãy sao chép `.env.example` ở thư mục gốc vào **`backend/.env`** — không tạo bản `.env` thứ hai ở thư mục gốc.

### Cách 1: Khởi động tự động bằng Script (Khuyên dùng trên Windows)

Chỉ cần chạy file `start_dev.ps1` trong thư mục gốc bằng PowerShell:
```powershell
.\start_dev.ps1
```
Script sẽ tự động mở 3 cửa sổ terminal riêng biệt cho:
- **Cửa sổ 1**: FastAPI API Server (`http://127.0.0.1:8000`)
- **Cửa sổ 2**: Background Worker Process (lắng nghe job & heartbeat)
- **Cửa sổ 3**: Frontend Vite Dev Server (`http://localhost:5173`)

---

### Cách 2: Khởi động thủ công qua từng Terminal

#### Terminal 1: Backend API (FastAPI)
```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
- API Docs (Swagger UI): `http://127.0.0.1:8000/docs`
- Healthcheck: `http://127.0.0.1:8000/api/v1/health` (trả về cả `worker_online: true/false` và `active_workers`)

#### Terminal 2: Background Worker Process
```powershell
cd backend; .\.venv\Scripts\python.exe -m app.pipeline.worker
```
*(Worker sẽ báo `Worker registered`, bắt đầu nhịp tim và chờ nhận job pending từ SQLite)*

#### Terminal 3: Frontend (React + Vite)
```powershell
cd frontend
npm.cmd run dev
```
- Mở trình duyệt tại: `http://localhost:5173`

---

### ⚠️ Lưu ý quan trọng trên Windows (Hiện tượng đóng băng do QuickEdit Mode)

- Trên Windows PowerShell / Command Prompt mặc định, tính năng **QuickEdit Mode** sẽ kích hoạt khi người dùng vô tình nhấp chuột vào cửa sổ console (thanh tiêu đề sẽ chuyển thành `Select Windows PowerShell`).
- Khi ở chế độ này, **Windows tạm dừng (freeze) toàn bộ tiến trình** (API hoặc Worker) đang in log ra màn hình cho đến khi bạn thoát chế độ chọn. Điều này khiến giao diện Web bị kẹt ở trạng thái `CONNECTING` hoặc `Đang tạo job...`.
- **Cơ chế xử lý của `start_dev.ps1`:**
  - Script **không can thiệp Registry** toàn hệ thống.
  - Tự động ưu tiên khởi chạy qua **Windows Terminal** (`wt.exe`) nếu máy có cài đặt.
  - Trường hợp dùng PowerShell thường: script tự động gọi hàm Win32 `SetConsoleMode` cục bộ cho riêng cửa sổ console đó thông qua [`disable_quickedit.ps1`](./disable_quickedit.ps1) để tắt QuickEdit tạm thời trong phiên làm việc.
- **Cách phòng tránh & giải phóng thủ công:**
  - Không click chọn bôi đen văn bản vào cửa sổ terminal API / worker đang chạy.
  - Nếu thấy tiêu đề cửa sổ có chữ `Select ...` hoặc tiến trình bị tạm dừng: **nhấp vào cửa sổ đó và bấm phím `Esc` (hoặc `Enter`)** để giải phóng ngay lập tức.
- **Khôi phục Registry (nếu bạn từng chạy phiên bản script cũ ghi vào Registry):**
  Mở PowerShell và chạy lệnh sau để đặt lại QuickEdit mặc định của Windows về `1` (bật):
  ```powershell
  Set-ItemProperty -Path "HKCU:\Console" -Name "QuickEdit" -Value 1
  ```

---

## 5. Chạy kiểm thử tự động

### 5.1 Kiểm thử Backend & M2a
Mọi lệnh backend chạy bằng virtual environment riêng của dự án (`backend\.venv`):

```powershell
cd backend

# Tạo và cài đặt virtual environment (nếu chưa có)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,eval]"

# Migration DB & kiểm tra schema
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check

# Chạy bộ test nhanh (unit + cache/invalidate/tiling/reading order với TEST DOUBLE)
.\.venv\Scripts\python.exe -m pytest -m "not slow" -v

# Chạy bộ test slow (model ONNX thật trên ảnh tổng hợp Pillow)
.\.venv\Scripts\python.exe -m pytest -m slow -v
```

### 5.3 Tải Model, Đánh giá & Benchmark CPU (M2a)
```powershell
# Từ thư mục gốc dự án

# 1. Tải model ONNX và kiểm tra SHA-256 checksum vào thư mục models/
.\backend\.venv\Scripts\python.exe .\scripts\download_models.py

# 2. (Tùy chọn) Tải thêm bản PyTorch gốc để chạy đối chiếu ONNX vs PyTorch >=30 crops
.\backend\.venv\Scripts\python.exe .\scripts\download_models.py --include-eval-pytorch
.\backend\.venv\Scripts\python.exe .\scripts\eval_ocr_onnx_vs_pytorch.py

# 3. Chạy benchmark CPU thật (cập nhật docs/BENCHMARK_M2.md)
.\backend\.venv\Scripts\python.exe .\scripts\benchmark_cpu.py
```

### 5.4 Chạy Detect & Chỉnh sửa thủ công qua API / Worker (M2a + M2b)
- Kiểm tra trạng thái provider & worker: `GET /api/v1/providers`
- Khởi động worker bằng venv (từ thư mục gốc): `cd backend; .\.venv\Scripts\python.exe -m app.pipeline.worker`
- Tạo job detect trang/chapter: `POST /api/v1/pages/{page_id}/detect`, `POST /api/v1/chapters/{chapter_id}/detect`
  - **Chế độ `mode`**:
    - `keep_manual` (mặc định): Bảo toàn khung tạo tay (`is_manual`), thứ tự đọc đã khóa (`order_locked`), cờ bỏ qua (`is_ignored`), các bản sửa tay OCR hợp lệ, đồng thời giữ nguyên ID bubble & lịch sử OCR cho các vùng khớp lại (`IoU ≥ 0.5`).
    - `reset_all`: Xóa toàn bộ bubble hiện có (kể cả sửa đổi thủ công) và phát hiện lại từ đầu.
- Xem/sửa kết quả bubble & OCR:
  - Danh sách bubble & panel: `GET /api/v1/pages/{page_id}/bubbles`
  - Thêm khung thủ công: `POST /api/v1/pages/{page_id}/bubbles`
  - Sửa khung / loại / cờ bỏ qua: `PUT|PATCH /api/v1/bubbles/{bubble_id}`
  - Xóa khung (tự đánh số lại `1..N`): `DELETE /api/v1/bubbles/{bubble_id}`
  - Sửa text OCR thủ công: `PUT /api/v1/bubbles/{bubble_id}/ocr`
  - Chạy lại OCR cho 1 khung: `POST /api/v1/bubbles/{bubble_id}/ocr/rerun`
  - Đổi thứ tự đọc (`1..N`, tự đặt `order_locked=True`): `PATCH /api/v1/pages/{page_id}/bubbles/reorder`
  - Bỏ qua / khôi phục hàng loạt nguyên tử: `PATCH /api/v1/pages/{page_id}/bubbles/batch` với payload `{"bubble_ids": ["..."], "is_ignored": true|false}`

### 5.5 Phím tắt & Quy tắc dữ liệu / Invalidate khi sửa tay (M2b)
- **Phím tắt trong trình xem & sửa trang** (chỉ kích hoạt khi **không** focus trong `input` / `textarea` / `select`):
  - `V`: Chế độ chọn, kéo di chuyển & resize 8 hướng.
  - `B` hoặc `D`: Chế độ vẽ thêm khung bubble mới trên ảnh.
  - `O`: Bật/tắt chế độ nhấp tuần tự trên ảnh để đánh số thứ tự đọc `1..N`.
  - `K`: Bật/tắt đánh dấu bỏ qua (`is_ignored`) cho bubble đang chọn.
  - `Delete`: Xóa bubble đang chọn.
  - `←` / `→`: Chuyển trang trước / sau (tự động lưu nháp OCR đang sửa dở hoặc cảnh báo nếu lưu lỗi).
  - `Esc`: Thoát chế độ vẽ/nhấp thứ tự hoặc đóng modal.
  - Trong ô sửa text OCR: tự động lưu sau ~650ms hoặc khi rời ô (`onBlur`), nhấn `Ctrl+Enter` để lưu ngay, `Esc` để hoàn tác nháp chưa lưu.
- **Quy tắc Invalidate & Trạng thái (`status` / `needs_review`)**:
  - **Sửa hình học (`geometry`)**: tự động kẹp tọa độ vào biên ảnh `(0..width, 0..height)` (tối thiểu `8×8px`), đặt `is_manual=True`, `status="needs_review"`, đánh dấu kết quả OCR hiện tại của bubble là `invalidated`, và invalidate các stage `ocr`, `reading_order`, `translation`, `typesetting` của trang.
  - **Sửa text OCR thủ công**: lưu bản ghi `OCRResult` mới (`is_manual_edit=True`, giữ nguyên lịch sử cũ), đặt `status="reviewed"`, và invalidate `translation`, `typesetting`.
  - **OCR tự động hoặc chạy lại OCR (`/ocr/rerun`)**: **không** tự đặt `status="reviewed"` và **không** tự xóa cờ `needs_review`; hệ thống chỉ đặt `needs_review` (nếu có lý do `ocr_low`, `ocr_empty`, `ocr_suspect`, `text_free`...) hoặc `detected`. Chỉ thao tác sửa tay / xác nhận của người dùng mới đặt `reviewed`.
  - **Đổi thứ tự / `bubble_type` / `is_ignored` / thêm hoặc xóa khung**: đổi thứ tự khóa `order_locked=True`; thêm/xóa khung invalidate `reading_order`, `translation`, `typesetting`; đổi `bubble_type` hoặc `is_ignored` (kể cả batch) invalidate `translation`, `typesetting`. `is_ignored` là cột độc lập với `status` và `needs_review`.
  - **Nhóm hiển thị, huy hiệu `!N`, `needs_review_count` và lọc `Bị bỏ qua`**: xem chi tiết tại [`docs/BUBBLE_GROUPS.md`](./docs/BUBBLE_GROUPS.md) (4 nhóm chính theo ưu tiên `Chưa xóa xong > Cần xem lại chữ > Chỉ có dấu câu > Ổn`; `is_ignored` là lọc trực giao; GET không ghi DB).

### 5.2 Kiểm thử Frontend (13/13 vitest pass, Typecheck & Lint sạch sẽ)
```powershell
cd frontend

# Chạy test Vitest
npm.cmd run test -- --run

# Kiểm tra kiểu dữ liệu TypeScript (Strict mode)
npx.cmd tsc -b

# Kiểm tra cú pháp ESLint
npm.cmd run lint

# Build sản phẩm hoàn chỉnh
npm.cmd run build
```

---

## 6. Quy trình trải nghiệm thực tế (M1 User Journey)

1. **Dashboard**: Mở `http://localhost:5173`, thấy huy hiệu trạng thái `Backend Online` và `Worker Online` màu xanh.
2. **Tạo Dự án mới**: Nhấn "Tạo dự án mới", chọn ngôn ngữ gốc (Auto Detect / Nhật / Hàn / Trung / Anh), ngôn ngữ đích (Tiếng Việt), hướng đọc (RTL / LTR), nhập ghi chú xưng hô nhân vật.
3. **Quản lý Chapter**: Mở dự án, nhấn "Thêm Chapter" để tạo chapter mới.
4. **Tải ảnh lên (Upload)**:
   - Kéo thả nhiều ảnh hoặc chọn cả thư mục.
   - Hệ thống hiển thị thumbnail xem trước tại client.
   - Tự động lọc tệp hỏng: nếu tải kèm 1 tệp `.txt` đổi đuôi `.png`, hệ thống sẽ gắn nhãn lỗi màu đỏ cho tệp đó, các ảnh hợp lệ còn lại vẫn tải lên bình thường (partial failure).
   - Hỗ trợ mượt mà các ảnh webtoon siêu dài (>10.000px chiều cao).
5. **Thư viện trang & Đổi thứ tự**:
   - Các trang hiển thị thumbnail lấy từ backend kèm kích thước thực và số trang.
   - Nhấn mũi tên lên/xuống để đổi thứ tự trang (gọi API reorder lưu ngay vào DB).
   - Nhấp vào ảnh để mở modal xem ảnh gốc phóng to, điều hướng bằng phím mũi tên `←` / `→` và cuộn webtoon mượt mà.
6. **Tiến trình thử nghiệm (Demo Job)**:
   - Nhấn "Chạy Job thử nghiệm" ở chapter.
   - Nếu worker đang tắt: Sau 3 giây pending, UI hiển thị banner cảnh báo vàng `Đang chờ worker...` kèm câu lệnh khởi động worker.
   - Khi worker chạy: Nhận job ngay lập tức, chuyển trạng thái `RUNNING`, cập nhật tiến độ (0% → 100%) và từng stage mô phỏng theo thời gian thực qua WebSocket.
   - Có thể nhấn "Hủy tiến trình" bất cứ lúc nào.
