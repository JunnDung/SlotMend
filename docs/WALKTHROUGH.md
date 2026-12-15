# Hướng dẫn sử dụng & Kiến trúc tổng quan — SlotMend

> **Plans change. Your calendar should keep up.**

## 1. Luồng xử lý an toàn 3 bước

```mermaid
flowchart LR
    A["Tệp .ics cục bộ / CalDAV (đọc trước)"] --> B["SQLite Working Calendar (giữ UID & version)"]
    C["Chat tiếng Việt / Ảnh chụp OCR cục bộ"] --> D["Bước 1: Trích xuất có cấu trúc + trích dẫn"]
    D --> E["Bước 2: Chọn cuộc hẹn đích (chống khớp nhầm / khóa lịch lặp)"]
    B --> E
    E --> F["Bước 3: Kiểm tra múi giờ, ngày mốc, xung đột & tạo Proposal"]
    F --> G["Màn hình duyệt: Đổi / Giữ / Cần hỏi"]
    G -->|"Người dùng duyệt"| H["Gộp 3 chiều (Base / Current / Proposed) & Lưu nguyên tử"]
    H --> B
    H --> I["Hoàn tác an toàn (kiểm tra sửa mới) / Xuất bản sao .ics / Đẩy CalDAV If-Match ETag"]
```

## 2. Quy trình sử dụng hằng ngày (60 giây)

1. **Khởi chạy cục bộ:**
   - Dùng bộ cài độc lập Windows (`slotmend.exe`, tự mở trình duyệt tại `http://127.0.0.1:8000`) hoặc chạy `.\scripts\start-slotmend.ps1`.
2. **Nạp lịch làm việc:**
   - Bấm **Nhập tệp .ics** (tệp gốc không bao giờ bị ghi đè), **Nạp dữ liệu mẫu**, hoặc mở mục **Kết nối CalDAV** (mặc định chỉ đọc).
   - Dùng phím `/` để tìm nhanh cuộc hẹn theo tên, địa điểm hoặc ghi chú.
3. **Đưa hội thoại vào SlotMend:**
   - Dán trực tiếp đoạn chat tiếng Việt (hỗ trợ viết tắt `t6`, `cn`, `7r`, gõ không dấu, dịch giờ tương đối `lùi lại 30 phút`, đa múi giờ `19h giờ Nhật`, khoảng giờ `19h–20h30`).
   - Hoặc kéo-thả/chọn ảnh chụp màn hình chat điện thoại (**Nhập ảnh chat · OCR cục bộ** qua `qwen3-vl:2b` trên `127.0.0.1`), kiểm tra văn bản rồi bấm **Phân tích đề xuất (`Ctrl+Enter`)**.
4. **Duyệt thay đổi minh bạch:**
   - Kiểm tra từng dòng **ĐỔI / GIỮ / CẦN HỎI**, ngày tuyệt đối cạnh thứ trong tuần (`Thứ Sáu, 18/12/2026 19:00`), câu chat trích dẫn nguyên văn và cảnh báo xung đột lịch.
   - Bấm **Duyệt & Lưu (`Alt+A`)**. Nếu bạn vừa sửa trường khác song song, SlotMend mở **Bảng gộp 3 chiều** để xác nhận trước khi lưu; nếu đụng cùng trường, SlotMend dừng an toàn.
5. **Hoàn tác hoặc xuất bản sao:**
   - Bấm **Hoàn tác (`Alt+Z`)** bất kỳ lúc nào (tự dừng nếu có chỉnh sửa mới hơn trên cùng trường).
   - Bấm **Xuất bản sao .ics** (kèm cảnh báo nhập lại vào app khác có thể tạo trùng) hoặc đẩy có kiểm tra `If-Match` ETag khi bật quyền ghi CalDAV.
   - Bấm `?` để xem nhanh toàn bộ phím tắt.

## 3. Ảnh chụp giao diện thực tế (100% dữ liệu giả lập tự soạn)

### Phân tách ĐỔI / GIỮ / CẦN HỎI kèm căn cứ chat & ngày tuyệt đối
![Màn hình duyệt Đổi/Giữ/Cần hỏi](assets/01-review-keep-vs-change.png)

### Gộp 3 chiều khi người dùng sửa trường khác song song
![Bảng xem trước gộp 3 chiều](assets/02-three-way-merge.png)

### Cảnh báo xung đột lịch khác (không tự dời cuộc hẹn kia)
![Cảnh báo xung đột lịch](assets/03-conflict-warning.png)

### Hiển thị màn hình hẹp di động (`375px`, 0 tràn ngang)
![Giao diện màn hình hẹp 375px](assets/04-mobile-375px.png)

### Nhắc việc cục bộ & Sao lưu/Khôi phục mã hóa AES-256-GCM (`.smbak`)
![Ngăn nhắc việc sắp tới và sao lưu mã hóa .smbak](assets/05-reminders-and-encrypted-backup.png)

### Xem trước diff trường trước khi đẩy lên lịch ngoài (CalDAV · Google · Outlook)
![Xem trước diff trước khi đẩy lên Outlook/Microsoft Graph](assets/06-external-calendar-diff-preview.png)

## 4. Đóng gói & cài đặt độc lập trên Windows (không cần Python, không cần Admin)

```powershell
# Đóng gói bản portable khởi động nhanh (21.61 MB zip kèm AES-256-GCM, khởi động trung vị ~1.63s)
.\scripts\build-windows-exe.ps1 -Mode onedir

# Cài bản portable vào %LOCALAPPDATA%\SlotMend (tùy chọn -AutoStart để bật chạy nền localhost + nhắc việc cục bộ, mặc định TẮT)
.\scripts\install-windows-portable.ps1 [-AutoStart] [-DesktopShortcut]

# Gỡ cài đặt (mặc định giữ nguyên dữ liệu lịch tại %LOCALAPPDATA%\SlotMendData)
.\scripts\uninstall-windows-portable.ps1
```
