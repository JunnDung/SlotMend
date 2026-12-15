# SlotMend

> **Plans change. Your calendar should keep up.**

SlotMend là tiện ích cá nhân chạy **cục bộ 100% trên localhost** giúp cập nhật lịch đã có từ hội thoại tiếng Việt. Từ đoạn chat tự nhiên dán thủ công, SlotMend tìm đúng cuộc hẹn hiện có, phân tách rõ từng trường **Đổi / Giữ / Cần hỏi** kèm câu chat làm căn cứ, cảnh báo xung đột lịch và chỉ lưu sau khi người dùng duyệt.

## Nguyên tắc bảo mật & riêng tư

- **Cục bộ hoàn toàn:** Chạy trên `127.0.0.1`, không tài khoản, không telemetry, không gửi nội dung chat hay lịch ra internet.
- **Không ghi dữ liệu nhạy cảm vào log:** Log hệ thống tuyệt đối không ghi nội dung chat, tên người, địa điểm, hay đường dẫn cá nhân.
- **Không ghi đè tệp nguồn:** Tệp `.ics` nhập vào chỉ được đọc. Mọi chỉnh sửa nằm trong kho làm việc SQLite cục bộ.
- **Xuất bản sao có cảnh báo:** Chỉ xuất tệp `.ics` bản sao khi người dùng bấm xuất, kèm lưu ý rằng nhập lại bản sao vào ứng dụng lịch khác có thể gây trùng lặp (chưa phải đồng bộ hai chiều).
- **Xóa sạch dữ liệu cục bộ:** Người dùng có thể xóa toàn bộ bản lịch làm việc và lịch sử hoàn tác bất cứ lúc nào.

## Phạm vi bản 1.0

- **Hỗ trợ:**
  - Nhập tệp `.ics` cục bộ (giữ nguyên `UID`, phân biệt sự kiện lặp chưa hỗ trợ với sự kiện lỗi).
  - Dán hội thoại tiếng Việt kèm mốc ngày gửi tin & múi giờ (`Asia/Ho_Chi_Minh` mặc định cho mẫu, không tự đoán ngầm khi thiếu ngữ cảnh).
  - Đề xuất dời ngày/giờ, đổi địa điểm, hủy cuộc hẹn không lặp, hoặc trả **Không đổi** / **Cần hỏi**.
  - Duyệt từng trường, kiểm tra gộp 3 chiều khi bản lịch bị sửa song song, lưu nguyên tử, hoàn tác an toàn, chống trùng khi dán lại cùng hội thoại.
- **Ngoài phạm vi bản 1.0:**
  - Không tự đọc Zalo/email, không tự gửi tin, không đồng bộ trực tiếp Google/Outlook, không OCR ảnh, không chỉnh chuỗi sự kiện lặp (`RRULE` được giữ nguyên ở chế độ chỉ đọc), không tự tạo lịch mới nếu chưa tìm thấy cuộc hẹn cũ.

## Cài đặt & chạy (Windows / Linux / macOS)

Yêu cầu: Python 3.11+ (khuyến nghị `uv` hoặc `venv` tiêu chuẩn).

```powershell
# Tạo môi trường ảo cục bộ trong thư mục dự án
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Cài đặt gói và công cụ phát triển
pip install -e ".[dev]"

# Chạy ứng dụng trên localhost (mặc định http://127.0.0.1:8000)
slotmend serve
```

Hoặc với `uv`:

```powershell
uv venv .venv
uv pip install -e ".[dev]"
.venv\Scripts\slotmend.exe serve
```

## Lệnh kiểm thử, chất lượng & benchmark

```powershell
# Kiểm tra lint & typecheck
ruff check src tests benchmarks
mypy src

# Chạy toàn bộ test suite
pytest

# Đóng gói kiểm tra build
python -m build

# Chạy benchmark phân tích hội thoại (M2+)
python -m benchmarks.run_benchmark
```

## Cấu trúc dự án

```text
docs/
  HANDOFF.md         # Nguồn sự thật về phạm vi và nghiệm thu v1.0
  DECISIONS.md       # Các quyết định kiến trúc (ADR)
src/slotmend/
  contracts.py       # Hợp đồng dữ liệu Pydantic cho toàn hệ thống
  calendar_core/     # Nhập/xuất .ics, SQLite store, gộp 3 chiều, hoàn tác
  detection/         # Trích xuất chat -> chọn ứng viên -> kiểm tra trước áp dụng
  api/               # FastAPI server & logging ẩn dữ liệu nhạy cảm
  web/               # Giao diện đơn trang xem Đổi / Giữ / Cần hỏi
  demo_data/         # Dữ liệu giả minh họa (tự soạn, không dữ liệu thật)
tests/               # Unit, integration, safety, acceptance tests
benchmarks/          # Tập đo hội thoại tiếng Việt tách dev/eval theo họ kịch bản
```
