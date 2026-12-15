# Changelog — SlotMend

> **Plans change. Your calendar should keep up.**

Tất cả các bản phát hành tuân thủ nguyên tắc **cục bộ 100% trên localhost (`127.0.0.1`)**, không tài khoản bắt buộc, không telemetry, không ghi nội dung chat/tên riêng/mật khẩu vào log, và không tự ghi ra ngoài khi chưa có thao tác duyệt tường minh của người dùng.

---

## [1.1.0] — 2026-12-16

### Hiểu hội thoại tiếng Việt & Benchmark (150/150 ca trên 6 tập đo)
- **Tách điểm khớp ngữ nghĩa & thời gian + tiếng Việt không dấu + dịch giờ tương đối** (`v2_hard` 18 ca).
- **Đa múi giờ tường minh** (`giờ Nhật/JST`, `giờ Hàn/KST`, `giờ Singapore/SGT`, `UTC`, hỏi lại khu vực đa múi giờ mơ hồ như `giờ Mỹ`), khoảng giờ tường minh (`19h–20h30`), thời lượng (`kéo dài 2 tiếng`) & nền tảng họp trực tuyến (`Google Meet`, `Zoom`, `Microsoft Teams`) (`v3_hard` 24 ca).
- **Teencode, tiếng lóng, lỗi chính tả & tiêu đề timestamp** (`v4_slang` 24 ca).
- **Đổi lịch nhiều bước, phủ định cục bộ, câu điều kiện (`nếu...thì`), quay lại lịch cũ & phản đề xuất chưa chốt** (`v5_multistep` 24 ca) kèm báo cáo **Accuracy / Macro-F1** (`1.000 / 1.000`, `0.58 ms`/ca).
- **Đánh giá đối đầu mô hình cục bộ Ollama (`qwen3:1.7b`) vs `rules_engine` trên 78 hội thoại khó:** `rules_engine` thắng áp đảo (`55/55` vs `17/55`, nhanh hơn `~2,400×`) → tiếp tục giữ `rules_engine` làm mặc định và giữ Ollama ở chế độ tùy chọn có ghi rõ.

### Lõi lịch, Độ bền dữ liệu & Đa định dạng
- **Khai triển sự kiện lặp chuẩn RFC 5545 (`RRULE` / `EXDATE` / `RECURRENCE-ID` + DST)** và tùy chọn tường minh **Tách ngoại lệ 1 buổi** (mặc định giữ chuỗi `RRULE` ở chế độ chỉ đọc).
- **Phát hiện xung đột lịch ngay khi nhập**, tìm kiếm tiếng Việt không dấu đa bộ lọc (`GET /api/events/search`) và **Thống kê lịch cục bộ** (`GET /api/calendar/stats`).
- **Bộ lập lịch nhắc việc cục bộ** (nhắc tương đối tự dời theo giờ hẹn, giữ nguyên nhắc cố định, chống báo trùng SQLite, Windows Toast tùy chọn qua `--enable-reminders`, sai lệch thực `6.6 ms`).
- **Sao lưu & khôi phục mã hóa cục bộ AES-256-GCM + PBKDF2-HMAC-SHA256 (`600,000` vòng, `.smbak`)** bảo toàn 100% lịch + lịch sử Hoàn tác + liên kết lịch ngoài.
- **Độ bền SQLite:** `PRAGMA integrity_check` + `PRAGMA foreign_key_check` (`GET /api/storage/integrity`), di chuyển lược đồ có phiên bản (`schema_migrations` v1 → v4) với rollback nguyên tử, và cách ly + khôi phục DB hỏng từ `.smbak` (`POST /api/storage/recover-from-backup`).
- **Nhập/xuất đa định dạng:** `.ics`, `.csv` (Excel UTF-8 BOM, tiêu đề tiếng Việt/Anh), `.json` có phiên bản, và `vCard (.vcf)` RFC 6350.
- **Tối ưu hiệu năng SQLite WAL** (tái sử dụng kết nối theo thread + chỉ mục): tăng tốc `analyze` `4.11×` (`4.95 ms` p50) và `apply+undo` `4.26×` (`7.98 ms` p50).
- **Kiểm định Fuzz & Adversarial** (`32/32` + 100 chuỗi ngẫu nhiên, sửa 11 lỗi thực tế về ngày `29/02`, DST gap/fold, Outlook TZID, `VALARM`, NFD/BiDi/NUL).

### OCR ảnh chụp cục bộ & Cầu nối lịch ngoài (Đọc trước · Xem diff · Duyệt ghi · Hoàn tác)
- **OCR cục bộ 3 tầng:** Ollama Vision (`qwen3-vl:2b`, `127.0.0.1`) → **Tesseract (`vie+eng`)** đa nền tảng → **Windows WinRT OCR** 0 MB tải thêm, kèm bộ lọc nhiễu thanh trạng thái di động giảm CER `4.55×` (`0.687 → 0.151`, khớp đề xuất `8/8`).
- **Gắn nhãn đa lịch (`source_calendar`, schema `v5`) & xung đột liên lịch `RRULE` phức tạp / DST Bắc–Nam bán cầu:** Hỗ trợ `BYDAY=-1FR`, `BYDAY=2TU`, `BYSETPOS=-1`, `INTERVAL=2`, `America/New_York` + `Europe/London` + `Australia/Sydney` vs `Asia/Ho_Chi_Minh`.
- **Kiểm thử tính chất & fuzz đột biến 1,500 ca:** 0 crash trên NLP, `.ics`, CSV/JSON/vCard, `RRULE`/DST & SQLite 3-way merge/Undo; vá lỗi thực tế thứ tự LIFO cùng microsecond trên Windows (`ORDER BY created_at DESC, rowid DESC`).
- **Adapter lịch ngoài chuẩn mở (100% kiểm thử trên máy chủ mock cục bộ, không tự kết nối tài khoản thật):** `CalDAV (RFC 4791)`, `Google Calendar v3 REST`, và `Outlook / Microsoft Graph v1.0`, kèm xem trước diff từng trường, **chế độ chạy thử `Dry-Run` (0 ghi)**, **duyệt đẩy từng trường (`approved_fields`)**, khóa kép `allow_write` + `confirm_push`, khóa lạc quan `If-Match` ETag (`412` dừng an toàn), nhật ký kiểm toán và **Hoàn tác lịch ngoài có khóa ETag** (`POST /api/integrations/push/rollback` + nút trực tiếp trên UI).

### Giao diện, Accessibility & Đóng gói phát hành Windows
- **Giao diện một màn hình nâng cấp:** Bộ lọc nhanh, ngăn Thống kê lịch & xung đột, Nhắc việc sắp tới, Sao lưu/Khôi phục `.smbak`, Xem trước diff 3 nhà cung cấp + Dry-Run + Hoàn tác lịch ngoài, bộ chọn định dạng xuất `.ics/.csv/.json`, tìm kiếm nhanh (`/`) và bảng phím tắt (`?`).
- **Kiểm thử trình duyệt thật & WCAG 2.1 AA tự động trong CI (`ubuntu-latest` + `windows-latest`):** `8` ca Playwright E2E và **`18/18` hạng mục WCAG 2.1 AA + Screen-Reader + Bàn phím** (0 lỗi tương phản, 0 nút `< 36px`, 0 trùng ID DOM, 0 nhảy cấp tiêu đề, `0px` tràn ngang ở `360px` & `375px`).
- **Đóng gói & cài đặt Windows không cần Python / không cần Admin:** Gói `onedir` portable **v1.1.0** (`21.65 MB` zip, khởi động lạnh trung vị **`1.61s`**, `11/11` smoke test trên `slotmend.exe` PASS gồm cả `schema v5` + AES-256-GCM `.smbak` + CSV BOM), trình cài đặt/gỡ cài đặt user-level (`install-windows-portable.ps1` / `uninstall-windows-portable.ps1`) hỗ trợ `-AutoStart` tùy chọn (mặc định tắt) và bảo toàn dữ liệu người dùng khi gỡ.
- **Quy trình phát hành có kiểm chứng checksum:** `scripts/prepare-release.ps1` + `SHA256SUMS.txt` + `release-manifest.json`.

---

## [1.0.0] — 2026-12-15

- Hoàn thiện đầy đủ M0 → M3 và toàn bộ tiêu chí nghiệm thu bản 1.0 trong [docs/HANDOFF.md](docs/HANDOFF.md):
  - Nhập `.ics` bảo toàn danh tính `UID`, phân tách mục chưa hỗ trợ (`RRULE`) và lỗi định dạng.
  - Quy trình 3 bước (Trích đề xuất → Chọn cuộc hẹn → Kiểm tra trước khi áp dụng) với màn hình **Đổi / Giữ / Cần hỏi**, trích dẫn câu chat từng trường, cảnh báo xung đột không tự dời lịch khác.
  - Gộp 3 chiều (`Base / Current / Proposed`) khi người dùng sửa trường khác song song, dừng an toàn khi đụng cùng trường, Hoàn tác kiểm tra sửa mới và chống trùng idempotent.
  - Bộ dữ liệu minh họa giả lập, kiểm thử tự động và benchmark 60 hội thoại tách họ kịch bản (`dev` / `eval`).
