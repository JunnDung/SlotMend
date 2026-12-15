# SlotMend

> **Plans change. Your calendar should keep up.**

SlotMend là tiện ích cá nhân chạy **cục bộ 100% trên localhost** giúp cập nhật lịch đã có từ hội thoại tiếng Việt. Từ đoạn chat tự nhiên dán thủ công, SlotMend tìm đúng cuộc hẹn hiện có, phân tách rõ từng trường **Đổi / Giữ / Cần hỏi** kèm ngày tuyệt đối cạnh thứ trong tuần và câu chat làm căn cứ, cảnh báo xung đột lịch và chỉ lưu sau khi người dùng duyệt.

## Nguyên tắc bảo mật & riêng tư

- **Cục bộ hoàn toàn:** Chạy trên `127.0.0.1`, không tài khoản, không telemetry, không gửi nội dung chat hay lịch ra internet. (Chế độ mô hình Ollama tùy chọn cũng bị khóa chỉ kết nối tới `127.0.0.1` / `localhost`.)
- **Không ghi dữ liệu nhạy cảm vào log:** Log hệ thống tuyệt đối không ghi nội dung chat, tên người, địa điểm, hay đường dẫn cá nhân (được kiểm thử tự động trong `tests/test_m1_end_to_end.py`).
- **Không ghi đè tệp nguồn:** Tệp `.ics` nhập vào chỉ được đọc. Mọi chỉnh sửa nằm trong kho làm việc SQLite cục bộ.
- **Xuất bản sao có cảnh báo:** Chỉ xuất tệp `.ics` bản sao khi người dùng bấm xuất, kèm lưu ý rằng nhập lại bản sao vào ứng dụng lịch khác có thể gây trùng lặp (chưa phải đồng bộ hai chiều).
- **Xóa sạch dữ liệu cục bộ:** Người dùng có thể xóa toàn bộ bản lịch làm việc và lịch sử hoàn tác bất cứ lúc nào.

## Phạm vi & giới hạn bản 1.0

- **Được hỗ trợ:**
  - Nhập tệp `.ics` cục bộ (giữ nguyên `UID`, tăng `SEQUENCE`, phân biệt mục chưa hỗ trợ như `RRULE` với mục lỗi định dạng).
  - Dán hội thoại tiếng Việt kèm ngày gửi tin làm mốc & múi giờ (`Asia/Ho_Chi_Minh` mặc định cho dữ liệu mẫu; không tự đoán ngầm khi thiếu múi giờ hoặc thiếu ngày mốc cho ngày tương đối).
  - Đề xuất dời ngày/giờ, đổi địa điểm, hủy cuộc hẹn không lặp, thêm/cập nhật nhắc việc tương đối riêng biệt (không đụng nhắc cố định), hoặc trả **Không đổi** / **Cần hỏi**.
  - Duyệt từng trường, gộp 3 chiều khi có chỉnh sửa song song ở trường khác, dừng an toàn khi xung đột cùng trường, hoàn tác có kiểm tra bản sửa mới, chống trùng khi dán lại cùng hội thoại.
- **Giới hạn bản 1.0 (ngoài phạm vi):**
  - Không tự đọc Zalo/email, không tự gửi tin, không đồng bộ trực tiếp Google/Outlook, không OCR ảnh.
  - Không chỉnh chuỗi sự kiện lặp (`RRULE`/`RDATE` được giữ nguyên ở chế độ chỉ đọc).
  - Không tự tạo lịch mới nếu chưa tìm thấy cuộc hẹn cũ.
  - Chế độ mặc định là **bộ quy tắc (`rules`)** vì đo trên tập `eval` độc lập cho thấy tốt hơn mô hình cục bộ nhỏ `qwen3:1.7b` (chi tiết trong [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md)).
  - Chưa có số liệu thời gian thao tác thực tế từ người dùng thật so với sửa tay.

## Cài đặt & chạy từ checkout sạch (Windows / Linux / macOS)

Yêu cầu: Python 3.11+.

```powershell
# 1. Tạo môi trường ảo cục bộ
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Cài đặt gói và công cụ kiểm thử
pip install -e ".[dev]"

# 3. Chạy ứng dụng trên localhost (mặc định http://127.0.0.1:8000)
slotmend serve
```

Hoặc với `uv`:

```powershell
uv venv .venv
uv pip install -e ".[dev]"
.venv\Scripts\slotmend.exe serve
```

Mở trình duyệt tại `http://127.0.0.1:8000` và bấm **Nạp dữ liệu mẫu** để chạy thử ngay bằng bộ lịch và hội thoại giả lập.

## Phím tắt trong giao diện

- `Ctrl+Enter` trong ô chat: Phân tích đề xuất
- `Alt+A`: Duyệt & Lưu đề xuất hiện tại
- `Alt+Z`: Hoàn tác thay đổi gần nhất
- `Esc`: Đóng hộp thoại chỉnh sửa hoặc bảng xem trước bản gộp

## Lệnh kiểm thử, chất lượng & benchmark

```powershell
# Lint & kiểm tra kiểu tĩnh
ruff check src tests benchmarks
mypy src

# Toàn bộ bộ test (unit, core safety, E2E, benchmark integrity, M3 demo)
pytest

# Đóng gói kiểm tra build wheel/sdist
python -m build

# Chạy benchmark trên tập eval độc lập (30 hội thoại tách họ kịch bản)
python -m benchmarks.run_benchmark --split eval

# Chạy benchmark kèm mô hình Ollama cục bộ (khi ollama serve đang chạy)
python -m benchmarks.run_benchmark --split eval --include-ollama
```

## Tài liệu dự án

- [docs/HANDOFF.md](docs/HANDOFF.md) — Bản giao việc và tiêu chí nghiệm thu v1.0
- [docs/DECISIONS.md](docs/DECISIONS.md) — Các quyết định kiến trúc (ADR)
- [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) — Báo cáo đo 60 hội thoại (dev/eval) & phân tích ca thất bại
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) — Kịch bản demo 60–90 giây
- [docs/LICENSES.md](docs/LICENSES.md) — Danh sách giấy phép và phụ thuộc đã kiểm tra
- [docs/BACKLOG.md](docs/BACKLOG.md) — Hạng mục dự kiến sau bản 1.0
