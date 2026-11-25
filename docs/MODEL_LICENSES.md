# Model, Dataset & Font Licenses (`docs/MODEL_LICENSES.md`)

**Dự án AI Comic Translator phát hành theo giấy phép GNU General Public License v3.0 (`GPL-3.0`).**
Mọi model weights **không** được commit vào repository; người dùng tự tải về máy cục bộ qua `scripts/download_models.py` (kèm kiểm tra SHA-256).

---

## 1. Bảng tổng hợp Model & Trạng thái tại M2a

| Thành phần | Nguồn | Vai trò | Trạng thái M2a | License Code / Model Card | Tương thích GPL-3.0 | Ghi chú Dataset & Cần người dùng kiểm tra |
|---|---|---|---|---|---|---|
| **`ogkalu/comic-text-and-bubble-detector`** (ONNX) | Hugging Face: `ogkalu/comic-text-and-bubble-detector` | Detection (`bubble`, `text_bubble`, `text_free`) | `IMPLEMENTED` | **Apache-2.0** | **Có** | Model card ghi fine-tune RT-DETR-v2 trên ~11.000 ảnh Manga/Webtoon/Manhua/Comic nhưng không liệt kê danh sách ảnh gốc chi tiết. **Cần bạn tự kiểm tra/chấp nhận mức độ sử dụng weights Apache-2.0 này.** Không có pixel mask. |
| **`mayocream/manga-ocr-onnx`** (ONNX export của `kha-white/manga-ocr-base`) | Hugging Face: `mayocream/manga-ocr-onnx` | OCR tiếng Nhật (dọc/ngang, furigana) | `IMPLEMENTED` | **Apache-2.0** | **Có** | Upstream `kha-white/manga-ocr-base` (Apache-2.0) gắn tag dataset `hal-utokyo/Manga109-s` (cấm phân phối lại dataset) bên cạnh `CC-100` và dữ liệu tổng hợp từ font. **Không bundle weights vào repo**; chỉ để người dùng tải qua `scripts/download_models.py`. |
| **`kha-white/manga-ocr-base`** (PyTorch) | Hugging Face: `kha-white/manga-ocr-base` | Bản gốc dùng riêng cho eval so sánh ONNX vs PyTorch (`[eval]`) | Optional Eval Only | **Apache-2.0** | **Có** | Như trên. Không nạp trong worker runtime mặc định ở M2a. |
| **RapidOCR (`zh` / `ko` / `en`)** | `RapidAI/RapidOCR` + PaddleOCR PP-OCRv4 | OCR Trung / Hàn / Anh | `NOT_IMPLEMENTED` (thiết kế slot) | **Apache-2.0** (code & weights) | **Có** | Để `NOT_IMPLEMENTED` ở M2a theo phạm vi đã chốt (ưu tiên tiếng Nhật). |

---

## 2. Thành phần đã loại trừ / Hoãn để giữ sạch License & CPU

| Thành phần | License | Quyết định | Lý do |
|---|---|---|---|
| **`ultralytics`** (YOLOv8/YOLO11) | **AGPL-3.0** | **Không sử dụng** | Dù về nguyên tắc ghép được với GPL-3.0, điều khoản mạng (network clause) của AGPL-3.0 áp dụng cho phần dùng `ultralytics`. Dự án chọn RT-DETR-v2 (`Apache-2.0`) qua `onnxruntime` (`MIT`) để tránh hoàn toàn ràng buộc AGPL-3.0. |
| **`dmMaze/comic-text-detector`** (`comictextdetector.pt.onnx`) | Code **GPL-3.0**; thông tin license weights không đồng nhất giữa các nguồn phụ | **Chưa thêm ở M2a** (xem xét ở M3) | README gốc ghi 1/3 tập train từ `Manga109-s`. Sẽ đánh giá kỹ lại ở M3 khi cần pixel mask cho Inpainting. |

---

## 3. Font & Ảnh mẫu kiểm thử

- **Font sinh ảnh mẫu Pillow**: **Noto Sans JP** (`assets/fonts/NotoSansJP.ttf`) lấy từ `google/fonts` (`ofl/notosansjp`).
  - **License**: **SIL Open Font License 1.1 (SIL OFL 1.1)** — lưu nguyên văn tại [`assets/fonts/OFL.txt`](../assets/fonts/OFL.txt).
  - **Tương thích GPL-3.0**: Có thể phân phối kèm dự án dưới dạng asset độc lập (aggregation), giữ nguyên copyright notice & file `OFL.txt`, không sửa giấy phép file font sang GPL-3.0.
- **Ảnh truyện thật của người dùng (`test_samples/`)**: Đã thêm vào `.gitignore`, tuyệt đối **không** commit vào repository. Repo chỉ chứa ảnh tổng hợp bằng Pillow.

---

## 4. Thư viện Runtime chính trong `backend/pyproject.toml`

- `onnxruntime` (**MIT**), `numpy` (**BSD-3-Clause**), `tokenizers` (**Apache-2.0**), `huggingface-hub` (**Apache-2.0**), `pillow` (**HPND**), `opencv-python-headless` (**Apache-2.0 / BSD-3-Clause**; lưu ý binary wheel PyPI có thể kèm thành phần LGPL), `psutil` (**BSD-3-Clause**).
- Các gói `[eval]` (`torch`, `transformers`, `jaconv`, `fugashi`, `unidic-lite`) chỉ phục vụ script/test kiểm định ONNX vs PyTorch; với `unidic-lite` (code MIT/WTFPL, dữ liệu UniDic 2.1.2 theo BSD), **cần bạn tự kiểm tra lại** nếu sau này đóng gói installer phát hành nhị phân kèm `[eval]`.

