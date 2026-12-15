# Backlog sau bản 1.0 — SlotMend

Các hạng mục sau đây được cố ý giữ ngoài phạm vi bản 1.0 để bảo đảm tính đúng, riêng tư cục bộ và độ an toàn dữ liệu của bản phát hành đầu tiên:

1. **Nhập ảnh chụp hội thoại từ điện thoại (OCR cục bộ):**
   - Hỗ trợ đọc ảnh chụp màn hình chat tiếng Việt chạy hoàn toàn cục bộ, giữ nguyên hàng đợi duyệt **Đổi / Giữ / Cần hỏi** và trích dẫn dòng OCR làm căn cứ.
2. **Mở rộng nhắc việc tương đối sau kiểm thử người dùng:**
   - Tinh chỉnh thêm các mẫu diễn đạt thời gian di chuyển/nhắc nhở tự nhiên trong tiếng Việt sau khi có phản hồi sử dụng thực tế, tiếp tục bảo vệ tuyệt đối các nhắc việc cố định (`VALARM` tuyệt đối).
3. **Nâng độ chính xác bộ khớp sự kiện khi không trùng từ khóa:**
   - Khắc phục ca `eval_27` đã ghi nhận trong [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md): yêu cầu dấu hiệu ngữ nghĩa bổ sung ngoài thứ trong tuần khi lịch có nhiều sự kiện.
4. **Đo thời gian thao tác thực tế của người dùng so với sửa tay:**
   - Thực hiện thử nghiệm có kiểm soát với người dùng tình nguyện trên dữ liệu giả để bổ sung cột thời gian thực tế vào báo cáo benchmark.
5. **Tích hợp một lịch thật theo mô hình quyền tối thiểu (đọc trước, ghi sau):**
   - Giai đoạn 1: kết nối chỉ đọc (CalDAV / Google Calendar read-only) để nạp lịch làm việc mà không cần xuất/nhập thủ công.
   - Giai đoạn 2: chỉ mở quyền ghi sau khi kiểm chứng kỹ cơ chế `ETag`/`SEQUENCE` và chống trùng lặp ở phía máy chủ lịch.
6. **Hỗ trợ ngoại lệ đơn lẻ trên chuỗi sự kiện lặp (`RECURRENCE-ID`):**
   - Cho phép dời riêng một buổi trong chuỗi lặp mà không phá vỡ `RRULE` gốc (theo RFC 5545 / RFC 5546).
