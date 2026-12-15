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
5. **[ĐÃ XONG] Ngoại lệ đơn lẻ `RECURRENCE-ID` tùy chọn trên chuỗi lịch lặp & trình khởi chạy Windows 1-nhấp:**
   - Mặc định vẫn khóa chỉ đọc sự kiện lặp; khi người dùng chủ động chọn **Tách ngoại lệ 1 buổi**, chuỗi `RRULE` gốc giữ nguyên 100% và tạo ngoại lệ `RECURRENCE-ID` hợp chuẩn RFC 5545.

## Còn mở cho giai đoạn tiếp theo

- **Đo thời gian thao tác thực tế từ người dùng thật so với sửa tay:** Cần thử nghiệm có kiểm soát với người dùng tình nguyện trên dữ liệu giả.
- **Đánh giá mô hình tiếng Việt cục bộ cỡ lớn hơn (7B–14B) trên phần cứng đủ VRAM:** So sánh công bằng trên cùng tập `eval` + `v2_hard`.
- **Đóng gói bộ cài đặt độc lập không cần cài Python sẵn (PyInstaller / MSIX Windows):** Sau khi chốt bản UI/UX tiếp theo.
