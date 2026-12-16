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
2. **Nạp hoặc tạo lịch làm việc:**
   - Bấm **Nhập tệp .ics** (tệp gốc không bao giờ bị ghi đè), **Nạp dữ liệu mẫu**, **`+ Thêm lịch`** để tạo cuộc hẹn thủ công, hoặc mở mục **Kết nối lịch ngoài** (mặc định chỉ đọc).
   - Chuyển linh hoạt giữa 3 chế độ xem **Danh sách · Theo ngày (Agenda) · Tháng (`T2–CN`)**, bấm trực tiếp vào ngày trên lưới tháng để lọc nhanh, hoặc dùng phím `/` để tìm tiếng Việt không dấu.
3. **Đưa hội thoại vào SlotMend (thủ công hoặc Tự theo dõi Auto-Pilot):**
   - **Tự theo dõi cục bộ (Auto-Pilot):** Bật thanh **Theo dõi chat tự động** ở đầu trang (cấu hình tự lưu bền vững trong SQLite `v9`). Mỗi khi bạn sao chép đoạn chat (`Ctrl+C`) hoặc chụp ảnh màn hình đoạn chat (`Win+Shift+S` — tự chạy OCR ngoại tuyến), SlotMend tự lọc bỏ URL/code, phân tích và tự tạo lịch mới hoặc cập nhật lịch cũ khi rõ ràng, đồng thời hiện **Luồng hoạt động trực tiếp** kèm nút **Hoàn tác ngay**.
   - Hoặc dán trực tiếp đoạn chat tiếng Việt / dán ảnh chụp màn hình bằng `Ctrl+V` ngay trong ô chat rồi bấm **Phân tích đề xuất (`Ctrl+Enter`)**.
4. **Duyệt thay đổi, xử lý Hỏi lại & Xung đột 1 chạm:**
   - Kiểm tra từng dòng **ĐỔI / GIỮ / CẦN HỎI**, ngày tuyệt đối cạnh thứ trong tuần (`Thứ Sáu, 18/12/2026 19:00`), câu chat trích dẫn nguyên văn và cảnh báo xung đột lịch.
   - Nếu gặp câu thiếu buổi (`7 giờ`), mới dự kiến hay thiếu ngày mốc, bấm trực tiếp **nút trả lời nhanh 1 chạm** trong hộp Hỏi lại để chốt ngay. Nếu trùng giờ lịch khác, bấm trực tiếp vào **chip Khung giờ trống gần nhất** để chuyển sang khung giờ không trùng lịch.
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
# Đóng gói bản portable khởi động nhanh (~20.06 MB zip kèm AES-256-GCM, khởi động ~1.16s min, 50/50 smoke PASS)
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
