# Changelog — SlotMend

> **Plans change. Your calendar should keep up.**

Tất cả các bản phát hành tuân thủ nguyên tắc **cục bộ 100% trên localhost (`127.0.0.1`)**, không tài khoản bắt buộc, không telemetry, không ghi nội dung chat/tên riêng/mật khẩu vào log, và không tự ghi ra ngoài khi chưa có thao tác duyệt tường minh của người dùng.

---

## [1.1.0] — 2026-12-16

### Hiểu hội thoại tiếng Việt & Benchmark (310/310 ca trên 12 tập đo)
- **Tách điểm khớp ngữ nghĩa & thời gian + tiếng Việt không dấu + dịch giờ tương đối** (`v2_hard` 18 ca).
- **Đa múi giờ tường minh** (`giờ Nhật/JST`, `giờ Hàn/KST`, `giờ Singapore/SGT`, `UTC`, hỏi lại khu vực đa múi giờ mơ hồ như `giờ Mỹ`), khoảng giờ tường minh (`19h–20h30`), thời lượng (`kéo dài 2 tiếng`) & nền tảng họp trực tuyến (`Google Meet`, `Zoom`, `Microsoft Teams`) (`v3_hard` 24 ca).
- **Teencode, tiếng lóng, lỗi chính tả & tiêu đề timestamp** (`v4_slang` 24 ca).
- **Đổi lịch nhiều bước, phủ định cục bộ, câu điều kiện (`nếu...thì`), quay lại lịch cũ & phản đề xuất chưa chốt** (`v5_multistep` 24 ca) kèm báo cáo **Accuracy / Macro-F1** (`1.000 / 1.000`, `0.58 ms`/ca).
- **Đánh giá đối đầu mô hình cục bộ Ollama (`qwen3:1.7b`) vs `rules_engine` trên 126 hội thoại khó (`eval` + `v4` + `v5` + `v8` + `v10`):** `rules_engine` thắng áp đảo (`94/94` vs `19/94`, nhanh hơn `~1,884–2,888×`) → tiếp tục giữ `rules_engine` làm mặc định và giữ Ollama ở chế độ tùy chọn có ghi rõ.
- **Hội thoại dài 6–10 lượt (`v6` 24 ca), tách đa cuộc hẹn trong 1 đoạn chat (`v7` 16 ca + duyệt thẻ Web UI), thành ngữ giờ/thời lượng (`v8` 24 ca), hội thoại đời thực không dấu/emoji/trích dẫn/Anh–Việt/dời giờ dây chuyền (`v9` 24 ca) & biên lịch giao năm/múi giờ Anh–Pháp–Úc (`v10` 24 ca).**

### Lõi lịch, Độ bền dữ liệu & Đa định dạng
- **Khai triển sự kiện lặp chuẩn RFC 5545 (`RRULE` / `EXDATE` / `RECURRENCE-ID` + DST)** và tùy chọn tường minh **Tách ngoại lệ 1 buổi** (mặc định giữ chuỗi `RRULE` ở chế độ chỉ đọc).
- **Phát hiện xung đột lịch ngay khi nhập**, tìm kiếm tiếng Việt không dấu đa bộ lọc (`GET /api/events/search`) và **Thống kê lịch cục bộ** (`GET /api/calendar/stats`).
- **Bộ lập lịch nhắc việc cục bộ đa tầng (`26/26`):** Hỗ trợ nhắc tương đối đa tầng (`[-60, -20]`) & gộp bổ sung tầng nhắc mới giữ nguyên tầng cũ, tự dời theo giờ hẹn, giữ nguyên nhắc cố định (`VALARM`), **tạm hoãn (`Snooze`) & đánh dấu xong (`Dismiss`) độc lập từng tầng** lưu bền trong `schema v8` (bảo toàn qua `.smbak` & Hoàn tác nguyên tử, tự bật lại nếu cuộc hẹn đổi giờ), lệnh CLI `slotmend reminders`, chống báo trùng SQLite, Windows Toast tùy chọn qua `--enable-reminders`, sai lệch thực `5.45 ms`.
- **Sao lưu & khôi phục mã hóa cục bộ AES-256-GCM + PBKDF2-HMAC-SHA256 (`600,000` vòng, `.smbak`)** bảo toàn 100% lịch + lịch sử Hoàn tác + nhắc việc đa tầng & trạng thái hoãn/xong + liên kết lịch ngoài.
- **Độ bền SQLite:** `PRAGMA integrity_check` + `PRAGMA foreign_key_check` (`GET /api/storage/integrity`), di chuyển lược đồ có phiên bản (`schema_migrations` v1 → v8) với rollback nguyên tử, và cách ly + khôi phục DB hỏng từ `.smbak` (`POST /api/storage/recover-from-backup`).
- **Nhập/xuất đa định dạng & Chuẩn RFC 5546 iTIP hai chiều (`24/24`):** `.ics`, `.csv` (Excel UTF-8 BOM), `.json` có phiên bản, `vCard (.vcf)` RFC 6350, và gói cập nhật/hủy/phản đề xuất **iTIP (`METHOD:REQUEST`/`CANCEL`/`COUNTER`/`PUBLISH`)** với khóa `SEQUENCE` đơn điệu, chống tự tạo `UID` lạ, nút xuất & kiểm tra iTIP trên Web UI + **13 lệnh CLI ngoại tuyến** (`sync-audit`, `reminders`, `export-itip`, `inspect-itip`, `doctor`, ...).
- **Tối ưu hiệu năng SQLite WAL** (tái sử dụng kết nối theo thread + chỉ mục): tăng tốc `analyze` `4.11×` (`4.95 ms` p50) và `apply+undo` `4.26×` (`7.98 ms` p50).
- **Kiểm định Fuzz & Adversarial** (`32/32` + 100 chuỗi ngẫu nhiên, sửa 11 lỗi thực tế về ngày `29/02`, DST gap/fold, Outlook TZID, `VALARM`, NFD/BiDi/NUL).

### OCR ảnh chụp cục bộ & Cầu nối lịch ngoài (Đọc trước · Xem diff · Duyệt ghi · Hoàn tác)
- **OCR cục bộ 3 tầng (`48/48` ảnh di động/công sở giả lập) + dán ảnh trực tiếp `Ctrl+V` vào ô chat:** Ollama Vision (`qwen3-vl:2b`, `127.0.0.1`) → **Tesseract (`vie+eng`)** đa nền tảng → **Windows WinRT OCR** 0 MB tải thêm, hỗ trợ Dark-Mode, Slack Dark Aubergine, Microsoft Teams (`Unread messages`), Telegram Dark + `Forwarded from`, bóng đổ vignette, chữ siêu nhỏ `10px`, chữ IN HOA tiếng Việt, crop màn hình desktop rộng, màn hình ánh sáng vàng Night Shift, nén Zalo JPEG `q=24` (`330px`), ánh sáng chói (`light_glare`), lọc thanh nhập chat `Nhập tin nhắn... Gửi` & tin nhắn thu hồi, ảnh cuộn dài 8 lượt, địa chỉ số nhà, ghép tới 5 ảnh khử dòng chồng lặp, bong bóng màu Messenger, ảnh nghiêng tới `±4.2°`, mờ Gaussian `0.9px`, `[Sticker]`/emoji, trích dẫn Zalo `Trả lời`, nền watermark & tách 2 cuộc hẹn trên cùng 1 ảnh (`avg_cer=0.1467`, 100% offline).
- **Kiểm thử tính chất & fuzz đột biến `2,250` ca (`0` lỗi trong `3.06s`):** NLP, song ngữ Việt–Anh & địa chỉ (`250` ca), `.ics`, CSV/JSON/vCard, `RRULE`/DST, SQLite 3-way merge/Undo, RFC 5546 iTIP (`250` ca) & 3-way remote reconcile (`250` ca, gồm khóa chặn ngữ nghĩa khi 1 bên hủy lịch).
- **Gắn nhãn đa lịch (`source_calendar`, schema `v5`) & xung đột liên lịch `RRULE` phức tạp / DST Bắc–Nam bán cầu:** Hỗ trợ `BYDAY=-1FR`, `BYDAY=2TU`, `BYSETPOS=-1`, `INTERVAL=2`, `America/New_York` + `Europe/London` + `Australia/Sydney` vs `Asia/Ho_Chi_Minh`.
- **Adapter lịch ngoài chuẩn mở (`58/58` kịch bản mock cục bộ, không tự kết nối tài khoản thật):** `CalDAV (RFC 4791)`, `Google Calendar v3 REST`, và `Outlook / Microsoft Graph v1.0`, kèm xem trước diff từng trường, **chế độ chạy thử `Dry-Run` (0 ghi)**, **duyệt đẩy từng trường (`approved_fields`)**, **hàng đợi đa lịch & kiểm toán trôi dạt 3 chiều hàng loạt (`POST /api/integrations/queue/reconcile-preview`, 1 lần `GET` cho cả lịch, `0` ghi HTTP)**, **đẩy/gộp cả đợt kèm hoàn tác 1-chạm theo `batch_id` ngay trong Lịch sử kiểm toán Web UI (cô lập `HTTP 412` theo từng sự kiện trên cả 3 giao thức & chống lỗi mạng `HTTP 502`/`503` bảo toàn lịch cục bộ, `0` bản ghi kiểm toán giả)**, **bảng Lịch sử kiểm toán đẩy/hoàn tác lịch ngoài trên Web UI + CLI `slotmend sync-audit`** (lọc theo nguồn/đợt, hoàn tác chọn lọc theo `push_id` hoặc cả đợt `batch_id` có khóa `If-Match`), **giải quyết xung đột trôi dạt 3 chiều trên cả 3 giao thức (`POST /api/integrations/push/reconcile` — gộp khác trường, khóa TOCTOU `expected_live_etag` truyền trực tiếp từ Web UI, chặn ngữ nghĩa khi 1 bên `CANCELLED`, chặn cùng trường, hoặc kéo bản lịch ngoài về `Proposal` phát hiện xung đột `RRULE` + giờ trống có Hoàn tác)**, khóa kép `allow_write` + `confirm_push`, khóa lạc quan `If-Match` ETag (`412` dừng an toàn).

### Giao diện, Accessibility & Đóng gói phát hành Windows
- **Giao diện một màn hình nâng cấp (Sáng / Tối WCAG 2.1 AA):** Chuyển đổi **Giao diện Tối / Sáng (`Alt+D`, lưu cục bộ `localStorage`)**, bộ lọc nhanh, dán ảnh `Ctrl+V` OCR cục bộ, ngăn Thống kê lịch & xung đột, Nhắc việc sắp tới đa tầng có nút **Hoãn 15p / Đã xong**, Sao lưu/Khôi phục `.smbak`, Xem trước diff 3 nhà cung cấp + Dry-Run + Hòa giải 3 chiều + Quét trôi dạt hàng đợi (`0` ghi) + Lịch sử đẩy & hoàn tác từng lần / hoàn tác cả đợt (`batch_id`), bộ chọn định dạng xuất `.ics/.csv/.json`, tìm kiếm nhanh (`/`) và bảng phím tắt (`?`).
- **Kiểm thử trình duyệt thật & WCAG 2.1 AA tự động trong CI (`ubuntu-latest` + `windows-latest`):** **`17` ca Playwright E2E** (gồm Hoàn tác cả đợt `batch_id` trên Web UI, Dark Mode + `localStorage` + `Alt+D`, lịch sử kiểm toán & hoàn tác chọn lọc, chống đua TOCTOU `expected_live_etag`, dán ảnh `Ctrl+V` OCR, Hoãn/Đã xong nhắc việc và giải quyết xung đột đồng bộ 3 chiều) và **`34/34` hạng mục WCAG 2.1 AA + Screen-Reader + Bàn phím trên cả Light & Dark Mode** (`149/149` phần tử Dark Mode `>= 4.5:1`, `7/7` region landmarks có nhãn duy nhất, 0 lỗi tương phản, 0 nút `< 36px`, 0 trùng ID DOM, 0 nhảy cấp tiêu đề, `0px` tràn ngang ở `360px` & `375px`).
- **Đóng gói & cài đặt Windows không cần Python / không cần Admin:** Gói `onedir` portable **v1.1.0** (`20.03 MB` zip, khởi động lạnh trung vị **`1.17s`**, **`24/24` smoke test** trên `slotmend.exe` PASS gồm `schema v8`, nhắc việc đa tầng `60p + 20p`, Dark Mode & hoàn tác đợt UI assets, CLI `sync-audit` & `reminders`, Snooze/Dismiss API, AES-256-GCM `.smbak`, iTIP API/CLI, `v9`/`v10`/`v11`/`v12` & UTF-8 CLI Windows), trình cài đặt/gỡ cài đặt user-level (`install-windows-portable.ps1` / `uninstall-windows-portable.ps1`) hỗ trợ `-AutoStart` tùy chọn (mặc định tắt) và bảo toàn dữ liệu người dùng khi gỡ.
- **Quy trình phát hành có kiểm chứng checksum:** `scripts/prepare-release.ps1` + `SHA256SUMS.txt` + `release-manifest.json`.

---

## [1.0.0] — 2026-12-15

- Hoàn thiện đầy đủ M0 → M3 và toàn bộ tiêu chí nghiệm thu bản 1.0 trong [docs/HANDOFF.md](docs/HANDOFF.md):
  - Nhập `.ics` bảo toàn danh tính `UID`, phân tách mục chưa hỗ trợ (`RRULE`) và lỗi định dạng.
  - Quy trình 3 bước (Trích đề xuất → Chọn cuộc hẹn → Kiểm tra trước khi áp dụng) với màn hình **Đổi / Giữ / Cần hỏi**, trích dẫn câu chat từng trường, cảnh báo xung đột không tự dời lịch khác.
  - Gộp 3 chiều (`Base / Current / Proposed`) khi người dùng sửa trường khác song song, dừng an toàn khi đụng cùng trường, Hoàn tác kiểm tra sửa mới và chống trùng idempotent.
  - Bộ dữ liệu minh họa giả lập, kiểm thử tự động và benchmark 60 hội thoại tách họ kịch bản (`dev` / `eval`).
