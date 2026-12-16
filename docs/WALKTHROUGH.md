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
   - Hoặc **dán trực tiếp ảnh chụp màn hình bằng `Ctrl+V`** ngay trong ô chat (hoặc kéo-thả/chọn tới 4 ảnh liên tiếp để ghép — OCR chạy **cục bộ 100%** qua Windows WinRT / Tesseract / Ollama Vision trên `127.0.0.1`), kiểm tra văn bản rồi bấm **Phân tích đề xuất (`Ctrl+Enter`)**.
4. **Duyệt thay đổi minh bạch:**
   - Kiểm tra từng dòng **ĐỔI / GIỮ / CẦN HỎI**, ngày tuyệt đối cạnh thứ trong tuần (`Thứ Sáu, 18/12/2026 19:00`), câu chat trích dẫn nguyên văn và cảnh báo xung đột lịch.
   - Bấm **Duyệt & Lưu (`Alt+A`)**. Nếu bạn vừa sửa trường khác song song, SlotMend mở **Bảng gộp 3 chiều** để xác nhận trước khi lưu; nếu đụng cùng trường, SlotMend dừng an toàn.
5. **Hoàn tác hoặc xuất bản sao:**
   - Bấm **Hoàn tác (`Alt+Z`)** bất kỳ lúc nào (tự dừng nếu có chỉnh sửa mới hơn trên cùng trường).
   - Bấm **Xuất bản sao .ics** (kèm cảnh báo nhập lại vào app khác có thể tạo trùng) hoặc đẩy có kiểm tra `If-Match` ETag khi bật quyền ghi CalDAV.
   - Bấm `?` để xem nhanh toàn bộ phím tắt.

## 3. Demo động & Ảnh chụp giao diện thực tế (100% dữ liệu giả lập tự soạn)

### Luồng thao tác đầy đủ 6 bước (Đọc lịch → Đổi/Giữ/Căn cứ → Gộp 3 chiều → Xung đột → Hoàn tác)
![SlotMend animated walkthrough (100% synthetic data)](assets/slotmend-demo.gif)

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
# Đóng gói bản portable khởi động nhanh (~20.05 MB zip kèm AES-256-GCM, khởi động trung vị ~1.17s, 40/40 smoke PASS)
.\scripts\build-windows-exe.ps1 -Mode onedir

# Cài bản portable vào %LOCALAPPDATA%\SlotMend (tùy chọn -AutoStart để bật chạy nền localhost + nhắc việc cục bộ, mặc định TẮT)
.\scripts\install-windows-portable.ps1 [-AutoStart] [-DesktopShortcut]

# Gỡ cài đặt (mặc định giữ nguyên dữ liệu lịch tại %LOCALAPPDATA%\SlotMendData)
.\scripts\uninstall-windows-portable.ps1
```

## 5. Hỏi đáp nhanh cho người dùng cuối

- **Tôi chụp 2–3 ảnh màn hình một đoạn chat Zalo dài (kể cả chế độ tối Dark Mode) thì nạp thế nào?**
  Bấm **Nhập ảnh chat (OCR cục bộ)** và chọn cùng lúc nhiều ảnh (hoặc kéo-thả nhiều ảnh vào ô chat). SlotMend tự chuẩn hóa nền tối, đọc OCR 100% cục bộ và tự loại bỏ các dòng trùng lặp ở phần nối ảnh, sau đó hiện văn bản để bạn kiểm tra trước khi phân tích.
- **Tệp `.ics` gốc của tôi có bị sửa đè không?**
  Không bao giờ. SlotMend chỉ đọc tệp `.ics` gốc và lưu bản làm việc trong SQLite cục bộ (`%LOCALAPPDATA%\SlotMendData\slotmend.db`). Khi muốn đưa sang ứng dụng lịch khác, bấm **Xuất bản sao** (`.ics`, `.csv` hoặc `.json`).
- **Kết nối lịch ngoài (CalDAV / Google Calendar / Outlook) có tự động ghi đè lịch thật không?**
  Không. Mọi kết nối lịch ngoài mặc định là **chỉ đọc (Read-First)**. Để đẩy ngược, bạn phải xem trước diff từng trường, có thể chạy thử **Dry-Run (`0` ghi)** trước, sau đó tự bật quyền ghi và chọn từng trường muốn đẩy. Mọi lần đẩy đều khóa lạc quan `If-Match` ETag, chặn HTTP không mã hóa ngoài `localhost`, và có nút **Hoàn tác** ngay trên giao diện.
- **Nếu muốn chuyển máy hoặc sao lưu an toàn?**
  Mở ngăn **Sao lưu / Khôi phục mã hóa (`.smbak`)**, đặt mật khẩu từ 8 ký tự trở lên để xuất tệp sao lưu mã hóa AES-256-GCM (PBKDF2 600.000 vòng). Dữ liệu cục bộ không gửi ra ngoài và có thể xóa sạch bất kỳ lúc nào bằng nút **Xóa toàn bộ dữ liệu cục bộ**.
