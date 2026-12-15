# Trạng thái Backlog sau bản 1.0 — SlotMend

## Đã hoàn thành & kiểm chứng (Hậu-1.0)

1. **[ĐÃ XONG] Nâng độ chính xác bộ khớp sự kiện + dịch giờ tương đối + tiếng Việt không dấu (`23c0554`):**
   - Khắc phục hoàn toàn `eval_27`: đạt `0/28` chọn sai cuộc hẹn, `0/16` đổi sai trường, `11/11` hỏi đúng lúc, `19/19` giải quyết trên `eval`, và `12/12` giải quyết trên tập nâng cao `v2_hard` (18 hội thoại).
2. **[ĐÃ XONG] Nhập ảnh chụp hội thoại từ điện thoại bằng OCR cục bộ (`ed715d5`):**
   - Tích hợp OCR ảnh cục bộ qua Ollama Vision (`qwen3-vl:2b`, chỉ chạy trên `127.0.0.1`), đổ văn bản vào ô chat để người dùng kiểm tra trước khi phân tích.
3. **[ĐÃ XONG] Tích hợp lịch thật CalDAV (RFC 4791) theo quyền đọc trước, ghi sau (`c7247cf`):**
   - Tải lịch đọc trước kèm `ETag`; chỉ đẩy ngược khi người dùng bật quyền ghi tường minh và khóa lạc quan bằng HTTP `If-Match` (gặp `412 Precondition Failed` sẽ dừng an toàn).
4. **[ĐÃ XONG — ĐO & GIỮ BASELINE] Thử nghiệm prompt few-shot JSON phẳng trên `qwen3:1.7b` (`d8d6d19`):**
   - Cải thiện chế độ Ollama tùy chọn từ `4/19` → `7/19` trên `eval`, nhưng vẫn thua bộ quy tắc (`19/19`) nên giữ bộ quy tắc làm mặc định.
5. **[ĐÃ XONG] Ngoại lệ đơn lẻ `RECURRENCE-ID` tùy chọn trên chuỗi lịch lặp & trình khởi chạy Windows 1-nhấp (`c3a7202`):**
   - Mặc định vẫn khóa chỉ đọc sự kiện lặp; khi người dùng chủ động chọn **Tách ngoại lệ 1 buổi**, chuỗi `RRULE` gốc giữ nguyên 100% và tạo ngoại lệ `RECURRENCE-ID` hợp chuẩn RFC 5545.
6. **[ĐÃ XONG] Đa múi giờ, khoảng giờ tường minh, thời lượng, nền tảng online & tập đo `v3_hard` 24 ca (`ce66ab9`):**
   - Quy đổi `giờ Nhật/JST`, `giờ Hàn/KST`, `giờ Singapore/SGT`, hỏi lại `giờ Mỹ`; hỗ trợ `19h–20h30`, `kéo dài thành 2 tiếng`, `Google Meet/Zoom/Teams`; đạt **102/102** ca trên `dev` + `eval` + `v2_hard` + `v3_hard`.
7. **[ĐÃ XONG] Tối ưu tái sử dụng kết nối SQLite WAL theo thread & chỉ mục (`8ceb5b6`):**
   - Tăng tốc `analyze` **4.11×** (`20.35ms → 4.95ms` p50) và `apply+undo` **4.26×** (`33.96ms → 7.98ms` p50).
8. **[ĐÃ XONG] Kiểm định Accessibility WCAG AA trên trình duyệt thật + tìm kiếm lịch (`/`) + bảng phím tắt (`?`) (`fa47c6f`):**
   - 0/58 lỗi tương phản WCAG AA, 0/29 thiếu tên truy cập, giảm nút `< 36px` từ `6 → 0`, hỗ trợ `prefers-reduced-motion`.
9. **[ĐÃ XONG] Đóng gói file chạy độc lập Windows 1-file (`slotmend.exe`, PyInstaller) & hướng dẫn trực quan:**
   - File `slotmend.exe` dung lượng **18.67 MB**, khởi động lạnh **2.9 giây**, vượt qua smoke test đầy đủ không cần cài Python; kèm [docs/WALKTHROUGH.md](WALKTHROUGH.md).

## Còn mở cho giai đoạn tiếp theo

- **Đo thời gian thao tác thực tế từ người dùng thật so với sửa tay:** Cần thử nghiệm có kiểm soát với người dùng tình nguyện trên dữ liệu giả.
- **Đánh giá mô hình tiếng Việt cục bộ cỡ lớn hơn (7B–14B) trên phần cứng đủ VRAM:** So sánh công bằng trên cùng tập 102 hội thoại (`dev` + `eval` + `v2_hard` + `v3_hard`).
- **Phát hành GitHub Release đính kèm `slotmend.exe` có ký số/SHA-256 checksum (tự động qua GitHub Actions tag release).**
