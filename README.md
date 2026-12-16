# SlotMend

> **Plans change. Your calendar should keep up.**

![SlotMend demo: Đổi/Giữ/Cần hỏi, Gộp 3 chiều, Cảnh báo xung đột & Hoàn tác (100% dữ liệu giả lập)](docs/assets/slotmend-demo.gif)

SlotMend là tiện ích cá nhân chạy **cục bộ 100% trên localhost** giúp cập nhật lịch đã có từ hội thoại tiếng Việt. Từ đoạn chat tự nhiên dán thủ công (hoặc ảnh chụp màn hình chat đọc bằng OCR cục bộ), SlotMend tìm đúng cuộc hẹn hiện có, phân tách rõ từng trường **Đổi / Giữ / Cần hỏi** kèm ngày tuyệt đối cạnh thứ trong tuần và câu chat làm căn cứ, cảnh báo xung đột lịch và chỉ lưu sau khi người dùng duyệt.

## Nguyên tắc bảo mật & riêng tư

- **Cục bộ hoàn toàn:** Chạy trên `127.0.0.1`, không tài khoản, không telemetry, không gửi nội dung chat hay lịch ra internet. (Chế độ mô hình Ollama tùy chọn cũng bị khóa chỉ kết nối tới `127.0.0.1` / `localhost`.)
- **Không ghi dữ liệu nhạy cảm vào log:** Log hệ thống tuyệt đối không ghi nội dung chat, tên người, địa điểm, hay đường dẫn cá nhân (được kiểm thử tự động trong `tests/test_m1_end_to_end.py`).
- **Không ghi đè tệp nguồn:** Tệp `.ics` nhập vào chỉ được đọc. Mọi chỉnh sửa nằm trong kho làm việc SQLite cục bộ.
- **Xuất bản sao có cảnh báo:** Chỉ xuất tệp `.ics` bản sao khi người dùng bấm xuất, kèm lưu ý rằng nhập lại bản sao vào ứng dụng lịch khác có thể gây trùng lặp (chưa phải đồng bộ hai chiều).
- **Xóa sạch dữ liệu cục bộ:** Người dùng có thể xóa toàn bộ bản lịch làm việc và lịch sử hoàn tác bất cứ lúc nào.

## Phạm vi & năng lực hiện có (v1.0 + các cải tiến hậu-1.0)

- **Được hỗ trợ:**
  - **Tự theo dõi đoạn chat cục bộ & Tự động lên lịch / chỉnh sửa lịch (Auto-Pilot):** Thanh điều khiển **Theo dõi chat tự động** (mặc định tắt, bật 1 chạm, 100% trên `localhost`, lưu bền vững trong SQLite `v9`) tự bắt câu chat mới khi người dùng copy chữ (`Ctrl+C`), chụp ảnh màn hình vào Clipboard (`Win+Shift+S` — tự OCR ngoại tuyến), hoặc từ tệp chat `.txt`/thư mục ảnh chụp cục bộ (tự lọc bỏ URL/code không phải lịch bằng heuristic + SHA-256 chống lặp). Hỗ trợ **Tạo lịch mới (`PROPOSE_CREATE`)** khi chưa có cuộc hẹn cũ, **Cập nhật/Hủy lịch đã có**, chế độ **Auto-Pilot tự động lưu khi rõ ràng** (tự dừng đẩy vào mục chờ duyệt nếu mơ hồ, trùng giờ hay lịch lặp), thông báo Windows Toast tùy chọn (mặc định tắt) và **Hoàn tác 1 chạm** ngay trên Luồng hoạt động trực tiếp.
  - **3 chế độ xem Lịch (Danh sách · Theo ngày Agenda · Lịch tháng `T2–CN`) & Tạo/Sửa lịch thủ công (`+ Thêm lịch`):** Nhóm cuộc hẹn theo ngày hoặc xem tổng quan lưới tháng kèm huy hiệu số sự kiện và lọc nhanh theo ngày; hỗ trợ tạo cuộc hẹn thủ công (`POST /api/events`) và sửa đầy đủ ngày/giờ, nhắc việc tương đối, trạng thái với Hoàn tác LIFO.
  - **Giải quyết xung đột & Hỏi lại 1 chạm:** Khi phát hiện trùng lịch, bấm trực tiếp vào chip **Khung giờ trống gần nhất** để chuyển ngay sang giờ không xung đột; khi tin nhắn thiếu buổi (`Sáng`/`Chiều`/`Tối`), mới ở mức dự kiến, hoặc thiếu ngày mốc/múi giờ, bấm nút trả lời nhanh 1 chạm để chốt đề xuất ngay mà không cần gõ lại.
  - Nhập tệp `.ics` cục bộ (giữ nguyên `UID`, tăng `SEQUENCE`, phân biệt mục chưa hỗ trợ như `RRULE` với mục lỗi định dạng).
  - Dán hội thoại tiếng Việt (hỗ trợ cả viết tắt, không dấu, dịch giờ tương đối như `"lùi lại 30 phút"`, `"sớm hơn 1 tiếng"`) kèm ngày gửi tin làm mốc & múi giờ (`Asia/Ho_Chi_Minh` mặc định cho dữ liệu mẫu; không tự đoán ngầm khi thiếu ngữ cảnh).
  - **Nhập ảnh chụp chat từ điện thoại (OCR cục bộ 3 tầng):** Kéo-thả hoặc chọn ảnh PNG/JPEG/WebP để OCR 100% trên máy qua Ollama Vision (`qwen3-vl:2b`, `127.0.0.1`), Tesseract cục bộ (`vie+eng`), hoặc Windows WinRT OCR sẵn có (kèm bộ lọc nhiễu thanh trạng thái/timestamp di động); văn bản luôn hiện ra để người dùng duyệt trước khi phân tích.
  - **Đa định dạng nhập/xuất & danh bạ:** Hỗ trợ nhập/xuất bản sao lịch `.ics`, `.csv` (Excel UTF-8 BOM, tiêu đề tiếng Việt/Anh), `.json` có phiên bản, và đọc/xuất danh bạ/địa điểm `vCard (.vcf)` RFC 6350.
  - **Độ bền cơ sở dữ liệu & tự phục hồi:** Kiểm tra toàn vẹn SQLite (`GET /api/storage/integrity` với `PRAGMA integrity_check` + `foreign_key_check`), di chuyển lược đồ có phiên bản kèm rollback nguyên tử, và cách ly + khôi phục DB hỏng từ bản sao mã hóa `.smbak` (`POST /api/storage/recover-from-backup`).
  - Đề xuất dời ngày/giờ, đổi địa điểm, hủy cuộc hẹn không lặp, cập nhật nhắc việc tương đối riêng biệt (không đụng nhắc cố định), hoặc trả **Không đổi** / **Cần hỏi**.
  - **Ngoại lệ 1 buổi cho lịch lặp (tùy chọn tường minh):** Mặc định giữ chuỗi `RRULE` ở chế độ chỉ đọc; khi người dùng chủ động chọn tách ngoại lệ 1 buổi, tạo `RECURRENCE-ID` hợp chuẩn RFC 5545 mà không đụng chuỗi gốc.
  - **Kết nối lịch ngoài tùy chọn (CalDAV · Google Calendar v3 · Outlook / Microsoft Graph v1.0):** Đọc trước (mặc định chỉ đọc) → xem trước bảng diff từng trường → chỉ đẩy cập nhật khi bật quyền ghi tường minh và khóa lạc quan `If-Match` ETag (dừng an toàn khi HTTP `412`). Không lưu mật khẩu/token lên đĩa hay ghi vào log.
  - **Nhắc việc cục bộ & Windows Toast tùy chọn:** Tự tính nhắc tương đối/cố định (hỗ trợ cả `RRULE`/`EXDATE`/`RECURRENCE-ID`/DST), chống báo trùng qua SQLite, có thể bật chạy nền bằng `--enable-reminders` (0 telemetry).
  - **Sao lưu & khôi phục mã hóa cục bộ (`.smbak`):** Mã hóa có xác thực AES-256-GCM + PBKDF2-HMAC-SHA256 (`600,000` vòng), bảo toàn 100% lịch + lịch sử hoàn tác + liên kết lịch ngoài, khôi phục nguyên tử (sai mật khẩu hoặc hỏng tệp sẽ giữ nguyên dữ liệu cũ).
  - Duyệt từng trường, gộp 3 chiều khi có chỉnh sửa song song ở trường khác, dừng an toàn khi xung đột cùng trường, hoàn tác có kiểm tra bản sửa mới, chống trùng khi dán lại cùng hội thoại.
- **Giới hạn & nguyên tắc giữ nguyên:**
  - Không tự đọc Zalo/email, không tự gửi tin, không telemetry, không gửi dữ liệu ra ngoài khi chưa có thao tác tường minh của người dùng.
  - Chế độ tạo lịch mới (`PROPOSE_CREATE`) và tự lưu `Auto-Pilot` đều có công tắc bật/tắt rõ ràng, tự dừng khi gặp câu mơ hồ/trùng lịch/lịch lặp và luôn giữ nút Hoàn tác 1 chạm.
  - Chế độ mặc định là **bộ quy tắc (`rules`)** vì đo trên tập `eval` độc lập (`19/19`, `0/28` chọn sai) thắng mô hình cục bộ nhỏ `qwen3:1.7b` (`7/19`). Chi tiết trong [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md).
  - Chưa có số liệu thời gian thao tác thực tế từ người dùng thật so với sửa tay.

## Cài đặt & chạy từ checkout sạch (Windows / Linux / macOS)

Yêu cầu: Python 3.11+.

Khởi chạy nhanh 1 lệnh trên Windows:

```powershell
.\scripts\start-slotmend.ps1
```

Hoặc cài thủ công:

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
- `Alt+C`: Sao chép tóm tắt tiếng Việt của đề xuất vào clipboard cục bộ (không tự gửi tin)
- `Alt+Z`: Hoàn tác thay đổi gần nhất
- `Alt+D`: Chuyển giao diện Tối / Sáng chuẩn WCAG 2.1 AA (lưu cục bộ)
- `←` / `→` / `Home` / `End` trên thanh tab nhiều cuộc hẹn: Chuyển nhanh giữa từng đề xuất
- `/`: Nhảy nhanh tới ô tìm kiếm cuộc hẹn
- `?`: Mở bảng hướng dẫn phím tắt
- `Esc`: Đóng hộp thoại hoặc bảng xem trước bản gộp

## Đóng gói & cài đặt độc lập trên Windows (không cần Python, không cần quyền Admin)

```powershell
# Đóng gói bản portable khởi động nhanh (20.11 MB zip kèm AES-256-GCM, khởi động lạnh ~1.18s min, 54/54 smoke PASS, 0 giải nén ổ C:)
.\scripts\build-windows-exe.ps1 -Mode onedir

# Cài vào %LOCALAPPDATA%\SlotMend + Start Menu + Add/Remove Programs (không cần Admin)
.\scripts\install-windows-portable.ps1

# Tùy chọn bật tự khởi động nền localhost + nhắc việc cục bộ khi đăng nhập Windows (mặc định TẮT) & tạo lối tắt Desktop:
.\scripts\install-windows-portable.ps1 -AutoStart -DesktopShortcut

# Gỡ cài đặt an toàn (mặc định GIỮ NGUYÊN dữ liệu lịch tại %LOCALAPPDATA%\SlotMendData):
.\scripts\uninstall-windows-portable.ps1
```

## Bộ lệnh CLI ngoại tuyến (không cần bật web server, hỗ trợ `--json`)

```powershell
slotmend doctor --json                                         # Kiểm tra toàn vẹn SQLite, schema, OCR offline
slotmend import lich.ics --source-calendar work                # Nhập .ics / .csv / .json gắn nhãn nguồn lịch
slotmend search "an toi" --conflicts-only                      # Tìm tiếng Việt không dấu, lọc xung đột
slotmend stats --json                                          # Thống kê lịch cục bộ & xung đột liên lịch
slotmend analyze --text "Minh: Đổi sang 15h30 nhé" --batch     # Xem trước đề xuất (mặc định chỉ đọc; lưu cần --apply --yes)
slotmend export ban-sao.csv --format csv                       # Xuất bản sao .ics / .csv (UTF-8 BOM) / .json
slotmend export-itip --uid demo-dinner-fri@slotmend.local      # Xuất gói cập nhật chuẩn RFC 5546 iTIP (.ics)
slotmend inspect-itip invite-update.ics                        # Xem diff gói iTIP gửi tới (lưu cần --apply --yes)
slotmend reminders --within-minutes 1440 --json                # Xem, tạm hoãn (--snooze) hoặc đánh dấu xong (--dismiss) nhắc việc
slotmend sync-audit --limit 20 --json                          # Xem nhật ký kiểm toán đẩy/hoàn tác lịch ngoài (chỉ đọc)
slotmend backup export backup.smbak                            # Sao lưu mã hóa AES-256-GCM (mật khẩu qua env/prompt)
```

![Giao diện duyệt Đổi/Giữ/Cần hỏi của SlotMend (dữ liệu giả lập)](docs/assets/01-review-keep-vs-change.png)

## Lệnh kiểm thử, chất lượng & benchmark

```powershell
# Lint & kiểm tra kiểu tĩnh
ruff check src tests benchmarks
mypy src

# Toàn bộ bộ test (unit, core safety, API, RRULE, fuzz, benchmark integrity & Playwright E2E nếu đã cài .[e2e])
pytest

# Chạy riêng bộ E2E trình duyệt thật (Playwright + Chrome/Edge cục bộ, không tải thêm trình duyệt)
pip install -e ".[dev,e2e]"
pytest -m e2e -v

# Benchmark khai triển RRULE/EXDATE/DST (16 kịch bản) và kiểm định fuzz (32 ca + 100 chuỗi ngẫu nhiên)
python -m benchmarks.run_rrule_benchmark
python -m benchmarks.run_fuzz_audit

# Đóng gói kiểm tra build wheel/sdist
python -m build

# Chạy benchmark trên tập eval độc lập (30 hội thoại tách họ kịch bản)
python -m benchmarks.run_benchmark --split eval

# Chạy benchmark kèm mô hình Ollama cục bộ (khi ollama serve đang chạy)
python -m benchmarks.run_benchmark --split eval --include-ollama
```

## Tài liệu dự án

- [CHANGELOG.md](CHANGELOG.md) — Ghi chú phát hành đầy đủ từ v1.0.0 tới v1.1.0
- [docs/HANDOFF.md](docs/HANDOFF.md) — Bản giao việc và tiêu chí nghiệm thu v1.0
- [docs/DECISIONS.md](docs/DECISIONS.md) — Các quyết định kiến trúc (ADR)
- [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) — Báo cáo đo 574 hội thoại (23 tập), 24 ca tách đa cuộc hẹn, 120 ca đồng bộ lịch ngoài (kèm nhắc việc 3 nhà cung cấp), 32 ca nhắc việc đa tầng & khứ hồi VALARM, 24 ca iTIP, 112 ảnh OCR (avg_cer 0.1286), 24 ca bảo mật/riêng tư, 12 ca quy mô 500 sự kiện & SQLite WAL, 7,000 ca fuzz, 58/58 WCAG, 29/29 Chrome E2E, 50/50 smoke `slotmend.exe` & toàn bộ phép đo hậu-1.0
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) — Kịch bản demo 60–90 giây
- [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) — Sơ đồ kiến trúc và hướng dẫn sử dụng hằng ngày
- [docs/LICENSES.md](docs/LICENSES.md) — Danh sách giấy phép và phụ thuộc đã kiểm tra
- [docs/BACKLOG.md](docs/BACKLOG.md) — Hạng mục hậu-1.0 đã hoàn thành và hướng mở tiếp theo

### Chuẩn bị gói phát hành có kiểm chứng SHA-256

```powershell
# Đóng gói wheel + sdist + Windows portable zip vào D:\temp\slotmend-release kèm SHA256SUMS.txt & release-manifest.json
.\scripts\prepare-release.ps1
```
