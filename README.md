# AI Comic Translator (M2a: Detection + OCR + Reading Order Backend)

Ứng dụng web mã nguồn mở tự động nhận diện chữ, tẩy chữ, dịch theo ngữ cảnh và xuất ảnh đã dịch (giấy phép **GPL-3.0**, xem [`LICENSE`](./LICENSE) và [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md)).

> **Trạng thái hiện tại:**  
> - Hoàn thành **M1** (Backend FastAPI + SQLite WAL + Worker độc lập + WebSocket + Frontend React).  
> - Hoàn thành **M2a** (Backend/Pipeline/Worker/DB/API cho Detection + OCR tiếng Nhật + Reading Order + Tiling + Benchmark CPU).  
> - **M2b** (Giao diện Overlay SVG & sửa OCR/khung trực quan trên Web) sẽ triển khai ở bước kế tiếp sau khi nghiệm thu M2a.
> - Chi tiết license model/dataset/font xem [`docs/MODEL_LICENSES.md`](./docs/MODEL_LICENSES.md) và số đo benchmark CPU xem [`docs/BENCHMARK_M2.md`](./docs/BENCHMARK_M2.md).

---

## 1. Yêu cầu hệ thống

- **Backend**: Python 3.11+ (đã kiểm tra trên Python 3.12.9)
- **Frontend**: Node.js 18+ (đã kiểm tra trên Node.js v24.11.0, npm v11.6.1)
- **Hệ điều hành**: Windows / Linux / macOS (Ưu tiên Windows CPU)

---

## 2. Cấu trúc dự án

```
D:\AI\AI Comic Translator\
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
├── .env
├── .env.example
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
cd "D:\AI\AI Comic Translator\backend"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
- API Docs (Swagger UI): `http://127.0.0.1:8000/docs`
- Healthcheck: `http://127.0.0.1:8000/api/v1/health` (trả về cả `worker_online: true/false` và `active_workers`)

#### Terminal 2: Background Worker Process
```powershell
cd "D:\AI\AI Comic Translator\backend"
.\.venv\Scripts\python.exe -m app.pipeline.worker
```
*(Worker sẽ báo `Worker registered`, bắt đầu nhịp tim và chờ nhận job pending từ SQLite)*

#### Terminal 3: Frontend (React + Vite)
```powershell
cd "D:\AI\AI Comic Translator\frontend"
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
  - Trường hợp dùng PowerShell thường: script tự động gọi hàm Win32 `SetConsoleMode` cục bộ cho riêng cửa sổ console đó thông qua [disable_quickedit.ps1](file:///D:/AI/AI%20Comic%20Translator/disable_quickedit.ps1) để tắt QuickEdit tạm thời trong phiên làm việc.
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
cd "D:\AI\AI Comic Translator\backend"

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
cd "D:\AI\AI Comic Translator"

# 1. Tải model ONNX và kiểm tra SHA-256 checksum vào thư mục models/
.\backend\.venv\Scripts\python.exe .\scripts\download_models.py

# 2. (Tùy chọn) Tải thêm bản PyTorch gốc để chạy đối chiếu ONNX vs PyTorch >=30 crops
.\backend\.venv\Scripts\python.exe .\scripts\download_models.py --include-eval-pytorch
.\backend\.venv\Scripts\python.exe .\scripts\eval_ocr_onnx_vs_pytorch.py

# 3. Chạy benchmark CPU thật (cập nhật docs/BENCHMARK_M2.md)
.\backend\.venv\Scripts\python.exe .\scripts\benchmark_cpu.py
```

### 5.4 Chạy Detect qua API / Worker (M2a)
- Kiểm tra trạng thái provider: `GET /api/v1/providers`
- Khởi động worker bằng venv: `cd backend && .\.venv\Scripts\python.exe -m app.pipeline.worker`
- Tạo job detect trang: `POST /api/v1/pages/{page_id}/detect` (hoặc cả chapter: `POST /api/v1/chapters/{chapter_id}/detect`)
- Xem/sửa kết quả bubble & OCR: `GET /api/v1/pages/{page_id}/bubbles`, `PUT /api/v1/bubbles/{bubble_id}`, `PUT /api/v1/bubbles/{bubble_id}/ocr`, `PATCH /api/v1/pages/{page_id}/bubbles/reorder`

### 5.2 Kiểm thử Frontend (13/13 vitest pass, Typecheck & Lint sạch sẽ)
```powershell
cd "D:\AI\AI Comic Translator\frontend"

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
