# Model, Dataset & Font Licenses (`docs/MODEL_LICENSES.md`)

**Dự án AI Comic Translator phát hành theo giấy phép GNU General Public License v3.0 (`GPL-3.0`).**
Mọi model weights **không** được commit vào repository; người dùng tự tải về máy cục bộ qua `scripts/download_models.py` (kèm kiểm tra SHA-256).

---

## 1. Bảng tổng hợp Model & Trạng thái (M2a + M3a)

| Thành phần | Nguồn | Vai trò | Trạng thái | License Code / Model Card | Tương thích GPL-3.0 | Ghi chú Dataset & Cần người dùng kiểm tra |
|---|---|---|---|---|---|---|
| **`ogkalu/comic-text-and-bubble-detector`** (ONNX) | Hugging Face: `ogkalu/comic-text-and-bubble-detector` | Detection (`bubble`, `text_bubble`, `text_free`) | `IMPLEMENTED` | **Apache-2.0** | **Có** | Model card ghi fine-tune RT-DETR-v2 trên ~11.000 ảnh Manga/Webtoon/Manhua/Comic nhưng không liệt kê danh sách ảnh gốc chi tiết. **Cần bạn tự kiểm tra/chấp nhận mức độ sử dụng weights Apache-2.0 này.** Không có pixel mask. |
| **`mayocream/manga-ocr-onnx`** (ONNX export của `kha-white/manga-ocr-base`) | Hugging Face: `mayocream/manga-ocr-onnx` | OCR tiếng Nhật (dọc/ngang, furigana) | `IMPLEMENTED` | **Apache-2.0** | **Có** | Upstream `kha-white/manga-ocr-base` (Apache-2.0) gắn tag dataset `hal-utokyo/Manga109-s` (cấm phân phối lại dataset) bên cạnh `CC-100` và dữ liệu tổng hợp từ font. **Không bundle weights vào repo**; chỉ để người dùng tải qua `scripts/download_models.py`. |
| **`kha-white/manga-ocr-base`** (PyTorch) | Hugging Face: `kha-white/manga-ocr-base` | Bản gốc dùng riêng cho eval so sánh ONNX vs PyTorch (`[eval]`) | Optional Eval Only | **Apache-2.0** | **Có** | Như trên. Không nạp trong worker runtime mặc định. |
| **RapidOCR English (`rapidocr_en`)** | PyPI `rapidocr-onnxruntime==1.4.4` + Hugging Face `SWHL/RapidOCR` (`ch_PP-OCRv4_det_infer.onnx`, `en_PP-OCRv3_rec_infer.onnx`) | OCR tiếng Anh (chữ Latin ngang, nhiều dòng, in hoa) | `IMPLEMENTED` | Code `RapidOCR` & `PaddleOCR`: **Apache-2.0**; `wordsegment==1.3.1`: **Apache-2.0** | **Có** | Trọng số ONNX convert/host tại `SWHL/RapidOCR` từ upstream PaddleOCR (Apache-2.0); **cần bạn tự kiểm tra** điều khoản repo `SWHL/RapidOCR` nếu phân phối lại nhị phân. **Không bundle weights vào repo**, tải qua `scripts/download_models.py` có SHA-256. |
| **RapidOCR (`zh` / `ko`)** | `RapidAI/RapidOCR` + PaddleOCR PP-OCRv4 | OCR Trung / Hàn | `NOT_IMPLEMENTED` (giữ slot) | **Apache-2.0** (code & weights) | **Có** | Chưa kích hoạt (mở rộng sau trên nền `BaseRapidOcrProvider`). |
| **OpenCV Inpaint Engine (`opencv_inpaint`)** | `opencv-python-headless` (`solid_fill`, `INPAINT_TELEA`, `INPAINT_NS`) | Tạo mặt nạ chữ trong `text_regions`, phân loại nền & vá nền theo crop (M3a) | `IMPLEMENTED` | **Apache-2.0 / BSD-3-Clause** (wheel PyPI có lưu ý thành phần LGPL) | **Có** | 0 MB model weights tải thêm; chỉ dùng thuật toán xử lý ảnh cục bộ trên CPU. |
| **LaMa ONNX (`lama_onnx`)** | `advimman/lama` (`Carve/LaMa-ONNX` hoặc `mayocream/lama-manga-onnx` từ `dreMaz/AnimeMangaInpainting`) | Vá nền phức tạp / screentone (tùy chọn sau M3a) | `NOT_IMPLEMENTED` (giữ slot) | Code **Apache-2.0** / `AnimeMangaInpainting` **MIT** | **Có** (code) | **Cần bạn tự kiểm tra trước khi kích hoạt ở M3a-2**: `advimman/lama` (`big-lama`) train trên **Places2** (giấy phép gốc Places2 hạn chế non-commercial research); `dreMaz/AnimeMangaInpainting` train trên ~300.000 ảnh manga/anime không công bố nguồn chi tiết. |
| **Google Gemini Translation (`gemini`)** | PyPI `google-genai==3.7.0` + Google Gemini Developer API (`gemini-3.5-flash-lite` / `gemini-3.8-flash`) | Dịch thuật theo ngữ cảnh bằng LLM (chỉ gửi văn bản) | `IMPLEMENTED` | SDK `google-genai`: **Apache-2.0**; Dịch vụ API: điều khoản Google | **Có** (SDK) | Theo tài liệu chính thức Google Developer API (`ai.google.dev/gemini-api/docs/pricing`, `docs/terms`): gói **Free Tier** có *"Used to improve our products: Yes"*, gói **Paid Tier** là *"No"*. Ngoài ra tài liệu giá ghi `gemini-2.5-flash` ngừng từ 01/12/2026 và tự định tuyến sang `gemini-3.5-flash-lite` (**cần bạn tự kiểm tra** gói billing & điều khoản trong Google AI Studio). |
| **DeepSeek Translation (`deepseek`)** | Chờ tích hợp ở giai đoạn sau | Dịch thuật LLM (dự phòng) | `NOT_IMPLEMENTED` (giữ slot) | N/A | — | Chỉ giữ slot registry; chưa gọi API ngoài. |

---

## 2. Thành phần đã loại trừ / Hoãn để giữ sạch License & CPU

| Thành phần | License | Quyết định | Lý do |
|---|---|---|---|
| **`ultralytics`** (YOLOv8/YOLO11) | **AGPL-3.0** | **Không sử dụng** | Dù về nguyên tắc ghép được với GPL-3.0, điều khoản mạng (network clause) của AGPL-3.0 áp dụng cho phần dùng `ultralytics`. Dự án chọn RT-DETR-v2 (`Apache-2.0`) qua `onnxruntime` (`MIT`) để tránh hoàn toàn ràng buộc AGPL-3.0. |
| **`dmMaze/comic-text-detector`** (`comictextdetector.pt.onnx`) | Code **GPL-3.0**; thông tin license weights không đồng nhất giữa các nguồn phụ | **Không dùng** (M2a & M3a) | README gốc ghi 1/3 tập train từ `Manga109-s`. M3a chọn phương án (A) thuần OpenCV trong `text_regions` (kẹp `bubble_bbox`) nên không tích hợp model này. |

---

## 3. Font & Ảnh mẫu kiểm thử

- **Font sinh ảnh mẫu Pillow**: **Noto Sans JP** (`assets/fonts/NotoSansJP.ttf`) lấy từ `google/fonts` (`ofl/notosansjp`).
  - **License**: **SIL Open Font License 1.1 (SIL OFL 1.1)** — lưu nguyên văn tại [`assets/fonts/OFL.txt`](../assets/fonts/OFL.txt).
  - **Tương thích GPL-3.0**: Có thể phân phối kèm dự án dưới dạng asset độc lập (aggregation), giữ nguyên copyright notice & file `OFL.txt`, không sửa giấy phép file font sang GPL-3.0.
- **Ảnh truyện thật của người dùng (`test_samples/`)**: Đã thêm vào `.gitignore`, tuyệt đối **không** commit vào repository. Repo chỉ chứa ảnh tổng hợp bằng Pillow.

---

## 4. Thư viện Runtime chính trong `backend/pyproject.toml`

- `onnxruntime` (**MIT**), `numpy` (**BSD-3-Clause**), `tokenizers` (**Apache-2.0**), `huggingface-hub` (**Apache-2.0**), `pillow` (**HPND**), `opencv-python-headless` (**Apache-2.0 / BSD-3-Clause**; lưu ý binary wheel PyPI có thể kèm thành phần LGPL), `psutil` (**BSD-3-Clause**), `rapidocr-onnxruntime==1.4.4` (**Apache-2.0**), `pyclipper==1.4.0` (**MIT**), `shapely==2.2.0` (**BSD-3-Clause**), `six==1.17.0` (**MIT**), `wordsegment==1.3.1` (**Apache-2.0**), `google-genai==3.7.0` (**Apache-2.0**), `keyring==25.7.0` (**MIT**).
- Các gói `[eval]` (`torch`, `transformers`, `jaconv`, `fugashi`, `unidic-lite`) chỉ phục vụ script/test kiểm định ONNX vs PyTorch; với `unidic-lite` (code MIT/WTFPL, dữ liệu UniDic 2.1.2 theo BSD), **cần bạn tự kiểm tra lại** nếu sau này đóng gói installer phát hành nhị phân kèm `[eval]`.

