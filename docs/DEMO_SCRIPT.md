# Kịch bản Demo 60–90 giây — SlotMend v1.0

> Toàn bộ dữ liệu trong demo là dữ liệu giả lập tự soạn (`src/slotmend/demo_data/`), không chứa hội thoại, tên người hay lịch thật.

## Chuẩn bị (0:00 – 0:10)

```powershell
.venv\Scripts\slotmend.exe serve
```

Mở trình duyệt tại `http://127.0.0.1:8000`. Xác nhận nhãn **Cục bộ 100% (localhost)** và **Chế độ Quy tắc (cục bộ)**.

## Bước 1 — Nạp bộ lịch & hội thoại mẫu (0:10 – 0:20)
1. Bấm **Nạp dữ liệu mẫu**.
2. Chỉ ra báo cáo nhập lịch: 4 sự kiện thường + 1 sự kiện lặp (`Điểm tin đầu ngày`) được giữ ở chế độ chỉ đọc (`Lặp lại · Chỉ đọc`), và 1 sự kiện có nhắc cố định (`1 nhắc cố định (giữ nguyên)`).

## Bước 2 — Demo chính: Đề xuất 20:00, chốt giữ 19:00 và đổi quán (0:20 – 0:40)
1. Ô chat đã nạp sẵn hội thoại mẫu #1:
   - *Minh:* đề xuất 20:00? (thăm dò)
   - *Lan:* giữ 19h, đổi sang Quán Bếp Xanh.
   - *Minh:* chốt giữ 19h, sang Quán Bếp Xanh, nhớ rời nhà trước 30 phút.
2. Bấm **Phân tích đề xuất (Ctrl+Enter)**.
3. Chỉ rõ thẻ kết quả:
   - `GIỮ GIỜ`: **Thứ Sáu, 18/12/2026 19:00** (hiện ngày tuyệt đối cạnh thứ Sáu, phân biệt rõ với màu cam của trường đổi).
   - `ĐỔI`: **Địa điểm** `Quán Phố Nhỏ` → `Quán Bếp Xanh`, kèm trích dẫn nguyên văn câu chat làm căn cứ.
   - `ĐỔI`: **Nhắc việc tương đối (riêng biệt)** `Trước 30 phút (không sửa nhắc cố định)`.

## Bước 3 — Sửa song song một trường khác & Xem bản gộp 3 chiều (0:40 – 1:05)
1. Trong lúc thẻ đề xuất vẫn đang mở, bấm **Sửa** trên cuộc hẹn *Ăn tối nhóm sản phẩm*.
2. Đổi trường **Ghi chú** thành `"Đặt thêm ghế góc yên tĩnh"` rồi bấm **Lưu thay đổi**.
3. Quay lại thẻ đề xuất, bấm **Duyệt & Lưu vào bản lịch (Alt+A)**.
4. Hệ thống dừng lại, mở **Bảng xem trước bản gộp 3 chiều** (`Bản lúc phân tích` / `Bản hiện tại` / `Bản gộp đề xuất`), cho thấy ghi chú người dùng vừa sửa được giữ nguyên khi gộp địa điểm & nhắc việc mới.
5. Bấm **Xác nhận gộp & Lưu**. Kiểm tra danh sách lịch: cuộc hẹn có địa điểm `Quán Bếp Xanh`, ghi chú `"Đặt thêm ghế góc yên tĩnh"`, giờ vẫn `19:00`, nhắc cố định giữ nguyên, nhắc tương đối `-30p`.

## Bước 4 — Dán lại cùng hội thoại & An toàn dữ liệu (1:05 – 1:25)
1. Bấm **Phân tích đề xuất** lại lần nữa với nguyên đoạn chat cũ → kết quả trả về **Không đổi** (`NO_CHANGE`), danh sách lịch vẫn chỉ có đúng **1** cuộc hẹn *Ăn tối nhóm sản phẩm*, không mất ghi chú người dùng.
2. Thử nhanh mẫu #2 (*Dời sang 20:30*) → hiện cảnh báo xung đột với *Gọi điện đối tác kỹ thuật* nhưng không tự dời cuộc hẹn kia.
3. Bấm **Hoàn tác (Alt+Z)** hoặc **Xuất bản sao .ics** (hiện rõ cảnh báo đây là bản sao, chưa phải đồng bộ hai chiều).
