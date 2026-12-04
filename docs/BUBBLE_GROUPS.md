# Quy tắc phân nhóm vùng, bộ đếm `needs_review_count`, huy hiệu `!N` và lọc "Bỏ qua"

Tài liệu này mô tả nguồn sự thật duy nhất (`resolve_bubble_review_state`) cho trạng thái kiểm tra vùng chữ, cách tính số đếm trên API / huy hiệu thumbnail, và cách phân nhóm trên các tab lọc trong danh sách vùng.

---

## 1. Huy hiệu `!N` trên thumbnail trang và các trường `needs_review_count`

### 1.1 `PageResponse.needs_review_count` & huy hiệu `!N` trên thumbnail
- **Nguồn API**: `GET /api/v1/chapters/{chapter_id}/pages`, `GET /api/v1/pages/{page_id}`, và `GET /api/v1/pages/{page_id}/bubbles` (`PageBubblesResponse.needs_review_count`).
- **Huy hiệu UI**: Huy hiệu màu hổ phách **`! N`** trên `PageThumbnailCard` và dải ảnh trong `PagePreviewModal` (tooltip: `"{N} vùng cần xem lại chữ"`).
- **Công thức đếm**: Đếm tổng số vùng **chưa bị bỏ qua** (`is_ignored == False`) trên trang thỏa điều kiện:
  ```text
  not is_ignored  AND  (needs_review == True  OR  ocr_invalidated == True)
  ```
  trong đó `needs_review` được tính từ `resolve_bubble_review_state(...)` (không chỉ đọc thô cột `bubbles.status`).
- **Lưu ý quan trọng**:
  - Vùng đã đánh dấu **`is_ignored = True` được loại hoàn toàn** khỏi `needs_review_count` và huy hiệu **`!N`** — tránh làm trang trông như vẫn cần người dùng xem lại (M4 cũng sẽ bỏ qua không dịch vùng này).
  - Các vùng chỉ có dấu câu (`is_punctuation_only = True`) mà **không** còn lý do giữ lại (`detection_low`, `text_free`) sẽ có `needs_review = False`, nên **không** bị tính vào `needs_review_count` / `!N`.
  - Bộ đếm `PageResponse.needs_review_count` / `PageBubblesResponse.needs_review_count` không trừ các vùng sẽ được ưu tiên xếp sang nhóm `Chưa xóa xong` sau khi chạy xóa chữ (vì `PageResponse` ở màn danh sách trang là tóm tắt trước/ngoài kết quả inpainting).

### 1.2 `PageInpaintInfo.needs_review_count` (trong kết quả Xóa chữ)
- **Nguồn API**: `GET /api/v1/pages/{page_id}/inpaint/info` (`PageInpaintInfo.needs_review_count`).
- **Công thức đếm**: Đếm số vùng **chưa bị bỏ qua** (`is_ignored == False`) thuộc nhóm **`Chưa xóa xong`** trên trang đã chạy inpainting: gồm vùng `skipped_for_risk == True`, `reverted_due_to_risk == True`, `quality_flag == "needs_review"`, hoặc `quality_flag == "failed"`.
- Con số này cũng hiển thị trên chip thanh công cụ ảnh (`Đã xóa X vùng · Y cần xem lại`) và trên tab **`Chưa xóa xong`**.

---

## 2. Thứ tự phân nhóm & nguyên tắc khớp số tab (`BubbleList`)

Mỗi vùng trên trang được xếp vào **ĐÚNG MỘT nhóm** theo thứ tự ưu tiên từ trên xuống (`getPrimaryGroup` trong `frontend/src/components/bubbles/BubbleList.tsx`):

| Thứ tự | Nhóm | Tab UI | Điều kiện xếp nhóm |
|---|---|---|---|
| 0 | `ignored` | **Bị bỏ qua** | `is_ignored == true` *(loại trừ khỏi tất cả nhóm 1–4 và tab `Chữ ngoài bóng thoại`)* |
| 1 | `inpaint_needs_review` | **Chưa xóa xong** *(chỉ hiện khi trang đã inpaint)* | Chưa bỏ qua, `has_inpainted == true` và (`skipped_for_risk` \| `reverted_due_to_risk` \| `quality_flag` là `'needs_review'` hoặc `'failed'`) |
| 2 | `needs_review` | **Cần xem lại chữ** | Chưa bỏ qua, không thuộc nhóm 1, và (`needs_review == true` \| `ocr_invalidated == true`) |
| 3 | `punctuation_only` | **Chỉ có dấu câu** | Chưa bỏ qua, không thuộc nhóm 1–2, và `is_punctuation_only == true` |
| 4 | `ok` | *(Không hiện tab lỗi riêng; nằm trong **Tất cả**)* | Chưa bỏ qua, mọi vùng còn lại |

**Các bất biến được đảm bảo & kiểm thử tự động:**
- **Loại trừ lẫn nhau (Mutual Exclusion)**: Không vùng nào xuất hiện đồng thời ở hai tab trong `{Chưa xóa xong, Cần xem lại chữ, Chỉ có dấu câu, Bị bỏ qua}`; tổng số vùng thuộc `{Chưa xóa xong, Cần xem lại chữ, Chỉ có dấu câu, Bị bỏ qua, Ổn}` luôn bằng `total_count`.
- **Số trên tab = số dòng hiển thị**: Khi ô tìm kiếm rỗng, số đếm trên mọi tab luôn bằng đúng `filteredBubbles.length` khi nhấn chọn tab đó (`count(tab) == len(rows(tab))`).
- **Khác biệt giữa tab `Cần xem lại chữ` và `PageBubblesResponse.needs_review_count`**: Khi trang chưa chạy xóa chữ (hoặc không có vùng nào vừa lỗi xóa chữ vừa `needs_review`), hai số này **bằng nhau** (đều đã loại `is_ignored`). Nếu một vùng chưa bỏ qua đồng thời vừa lỗi xóa chữ (`Chưa xóa xong`) vừa `needs_review`, ưu tiên 1 đưa vùng đó sang tab `Chưa xóa xong` nên tab `Cần xem lại chữ` sẽ không đếm trùng vùng đó nữa.
- **Hiển thị chip lý do**: Dù vùng đang nằm ở nhóm nào (kể cả `Chỉ có dấu câu` hay `Chưa xóa xong`), mỗi dòng vẫn hiển thị **tất cả** các chip lý do có trong `review_reasons`.

---

## 3. Vùng "Bỏ qua" (`is_ignored`) nằm ở nhóm nào và tab "Bị bỏ qua" lọc ra sao?

- **Ở tầng bản ghi vùng (`Bubble`)**: Cờ `is_ignored` vẫn giữ nguyên `Bubble.status`, `needs_review` và `review_reasons` vốn có của vùng để khi người dùng hủy "Bỏ qua" (`is_ignored = false`), trạng thái cũ được khôi phục nguyên vẹn không mất dấu vết.
- **Ở tầng phân nhóm hiển thị, tab lọc & bộ đếm trang**:
  - Vùng có `is_ignored = true` **chỉ xuất hiện ở tab `Bị bỏ qua` và tab `Tất cả`** — **không** xuất hiện trong `Chưa xóa xong`, `Cần xem lại chữ`, `Chỉ có dấu câu`, hay `Chữ ngoài bóng thoại`, và **không** được đếm vào `needs_review_count` / huy hiệu **`!N`** / `punctuation_only_count` / `PageInpaintInfo.needs_review_count`.
  - Ở các bước xử lý hàng loạt (`batch-type`, `batch-review`, xóa chữ/inpainting và dịch M4), vùng `is_ignored = true` sẽ bị bỏ qua không tác động.
- **Các tab lọc còn lại**:
  - **`Tất cả` (`all`)**: Toàn bộ vùng trên trang (`total_count`), gồm cả vùng `is_ignored = true`.
  - **`Bị bỏ qua` (`ignored`)**: Lọc `getPrimaryGroup(b) === 'ignored'` (`b.is_ignored === true`, số đếm = `ignored_count`).
  - **`Chữ ngoài bóng thoại` (`text_free`)**: Lọc vùng chưa bị bỏ qua có `!b.is_ignored && (b.bubble_type === 'unknown' || b.geometry.source_class === 'text_free')`.

---

## 4. Đồng bộ `Bubble.status` (GET không ghi DB)

- Toàn bộ endpoint `GET` (`GET /pages/{id}/bubbles`, `GET /pages/{id}`, `GET /chapters/{id}/pages`) **chỉ đọc và tính trong bộ nhớ**, tuyệt đối **không** ghi/commit vào SQLite.
- Mọi đường **ghi** (`detection`, `ocr`, `rerun OCR`, sửa text OCR thủ công, sửa khung/loại vùng, `batch-review`, `detach/attach bubble`) đều gọi chung helper `sync_bubble_review_state` (dựa trên `resolve_bubble_review_state`) để giữ `bubbles.status` và `geometry.review_reasons` đồng nhất.
- Để dọn dữ liệu lịch sử bị lệch một lần (an toàn khi chạy lại nhiều lần):
  ```powershell
  .\backend\.venv\Scripts\python.exe .\scripts\sync_bubble_status.py
  ```
