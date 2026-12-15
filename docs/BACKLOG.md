# Trạng thái Backlog sau bản 1.0 — SlotMend

## Đã hoàn thành & kiểm chứng (Hậu-1.0)

1. **[ĐÃ XONG] Nâng độ chính xác bộ khớp sự kiện + dịch giờ tương đối + tiếng Việt không dấu (`23c0554`):**
   - Khắc phục hoàn toàn `eval_27`: đạt `0/28` chọn sai cuộc hẹn, `0/16` đổi sai trường, `11/11` hỏi đúng lúc, `19/19` giải quyết trên `eval`, và `12/12` giải quyết trên tập nâng cao `v2_hard` (18 hội thoại).
2. **[ĐÃ XONG] Nhập ảnh chụp hội thoại từ điện thoại bằng OCR cục bộ (`ed715d5`):**
   - Tích hợp OCR ảnh cục bộ qua Ollama Vision (`qwen3-vl:2b`, chỉ chạy trên `127.0.0.1`), đổ văn bản vào ô chat để người dùng kiểm tra trước khi phân tích.
3. **[ĐÃ XONG] Tích hợp lịch thật CalDAV (RFC 4791) theo quyền đọc trước, ghi sau (`c7247cf`):**
   - Tải lịch đọc trước kèm `ETag`; chỉ đẩy ngược khi người dùng bật quyền ghi tường minh và khóa lạc quan bằng HTTP `If-Match` (gặp `412 Precondition Failed` sẽ dừng an toàn).
4. **[ĐÃ XONG — ĐO & GIỮ BASELINE] Thử nghiệm prompt few-shot JSON phẳng trên `qwen3:1.7b` (`d8d6d19`):**
   - Cải thiện chế độ Ollama tùy chọn từ `4/19` → `7/19` trên `eval`, nhưng vẫn thua bộ quy tắc (`19/19`) nên giữ bộ quy tắc làm mặc định.
5. **[ĐÃ XONG] Ngoại lệ đơn lẻ `RECURRENCE-ID` tùy chọn trên chuỗi lịch lặp & trình khởi chạy Windows 1-nhấp (`c3a7202`):**
   - Mặc định vẫn khóa chỉ đọc sự kiện lặp; khi người dùng chủ động chọn **Tách ngoại lệ 1 buổi**, chuỗi `RRULE` gốc giữ nguyên 100% và tạo ngoại lệ `RECURRENCE-ID` hợp chuẩn RFC 5545.
6. **[ĐÃ XONG] Đa múi giờ, khoảng giờ tường minh, thời lượng, nền tảng online & tập đo `v3_hard` 24 ca (`ce66ab9`):**
   - Quy đổi `giờ Nhật/JST`, `giờ Hàn/KST`, `giờ Singapore/SGT`, hỏi lại `giờ Mỹ`; hỗ trợ `19h–20h30`, `kéo dài thành 2 tiếng`, `Google Meet/Zoom/Teams`; đạt **102/102** ca trên `dev` + `eval` + `v2_hard` + `v3_hard`.
7. **[ĐÃ XONG] Tối ưu tái sử dụng kết nối SQLite WAL theo thread & chỉ mục (`8ceb5b6`):**
   - Tăng tốc `analyze` **4.11×** (`20.35ms → 4.95ms` p50) và `apply+undo` **4.26×** (`33.96ms → 7.98ms` p50).
8. **[ĐÃ XONG] Kiểm định Accessibility WCAG AA trên trình duyệt thật + tìm kiếm lịch (`/`) + bảng phím tắt (`?`) (`fa47c6f`):**
   - 0/58 lỗi tương phản WCAG AA, 0/29 thiếu tên truy cập, giảm nút `< 36px` từ `6 → 0`, hỗ trợ `prefers-reduced-motion`.
9. **[ĐÃ XONG] Đóng gói file chạy độc lập Windows 1-file (`slotmend.exe`, PyInstaller) & hướng dẫn trực quan (`ad1f811`):**
   - File `slotmend.exe` dung lượng **18.67 MB**, khởi động lạnh **2.9 giây**, vượt qua smoke test đầy đủ không cần cài Python; kèm [docs/WALKTHROUGH.md](WALKTHROUGH.md).
10. **[ĐÃ XONG] Dataset tiếng Việt khó `v4_slang` (teencode, lóng, lỗi chính tả, timestamp header, hội thoại 4 lượt) (`1d7f7fd`):**
    - Đạt **19/19** giải quyết trên `v4_slang` (từ `7/19`), tổng toàn bộ **126/126** ca trên 5 tập đo (`dev` + `eval` + `v2_hard` + `v3_hard` + `v4_slang`) đạt 0 lỗi.
11. **[ĐÃ XONG] OCR cục bộ 2 tầng (Ollama Vision smart-retry + Windows WinRT OCR 0 MB tải thêm) (`667bd76`):**
    - Đo trên 8 ảnh chụp giả lập: **8/8 (100%)** trích xuất được văn bản (0 lỗi trắng), Windows WinRT chạy **505 ms/ảnh** hoàn toàn offline.
12. **[ĐÃ XONG] Lớp adapter lịch thật mở rộng (CalDAV + Google Calendar v3 REST) kèm xem trước diff trước khi đẩy (`a6d96a9`):**
    - Kiểm thử đầy đủ trên server mock cục bộ (0 kết nối tài khoản thật): đọc trước → xem diff trường sắp đẩy → bật quyền ghi tường minh + khóa lạc quan `If-Match` ETag (`412` dừng an toàn).
13. **[ĐÃ XONG] Tối ưu khởi động bản Windows portable (`onedir` 1.81s, nhanh hơn 1.61×, 0 giải nén ổ C:), workflow GitHub Release kèm SHA-256 & 4 ảnh chụp UI giả lập (`aff77ff`):**
    - Thêm `slotmend_onedir.spec`, `install-windows-portable.ps1`, `.github/workflows/release-windows.yml`, và 4 ảnh chụp UI thật (dữ liệu giả) trong [docs/WALKTHROUGH.md](WALKTHROUGH.md).
14. **[ĐÃ XONG] Khai triển `RRULE` / `EXDATE` / `RECURRENCE-ID` chuẩn RFC 5545 & phát hiện xung đột từng buổi lặp (có DST) (`a149ea9`):**
    - Hỗ trợ đầy đủ `DAILY`/`WEEKLY`/`MONTHLY`/`YEARLY`, `INTERVAL`, `COUNT`, `UNTIL`, `BYDAY`, `BYMONTHDAY`, bảo toàn `EXDATE` & `RECURRENCE-ID` qua SQLite/export `.ics`, đo trên 16 kịch bản lặp tăng từ **`9/16 → 16/16 (100%)`** (phát hiện buổi lặp tương lai `0/7 → 7/7`, p50 `0.155 ms`).
15. **[ĐÃ XONG] Kiểm định Fuzz & Adversarial cho `.ics` parser, DST/Timezone và NLP tiếng Việt (`182a9cc`):**
    - Phát hiện và sửa **11 lỗi thực tế** (2 crash `ValueError` ngày `29/02`, 2 lỗi rơi sự kiện do `VALARM`/`TZID=UTC+07:00`, 2 lỗi giờ DST không tồn tại/trùng lặp, NFD macOS/iOS, zero-width/BiDi, fullwidth digits, NUL byte): tăng từ **`21/32 → 32/32 (100%)`**, `0` crash trên 100 chuỗi fuzz + ReDoS 10k ký tự, `126/126` NLP không tụt lùi.
16. **[ĐÃ XONG] Bộ kiểm thử E2E trình duyệt thật tự động bằng Playwright (6 ca toàn luồng, chạy cả cục bộ và CI `ubuntu-latest` + `windows-latest`) (`1f3c671`):**
    - Kiểm thử tự động trên Chrome/Edge thật (`11.2s`, `0` JS pageerror): Đổi/Giữ/Căn cứ/Hoàn tác, Cần hỏi chặn lưu, Gộp 3 chiều & dừng khi đụng cùng trường, Hủy có duyệt & tách `RECURRENCE-ID`, Cảnh báo xung đột không dời lịch khác, 100% bàn phím & màn hình hẹp `375px` (`0px` overflow).
17. **[ĐÃ XONG] Kiểm định Accessibility WCAG 2.1 AA sâu, khôi phục tiêu điểm bàn phím & trạng thái điều khiển (`0387b80`):**
    - Nâng kết quả kiểm định trình duyệt thật từ **`8/12 → 13/13 (100%)`**: 0 lỗi tương phản trên 206 node (Đề xuất + Gộp 3 chiều), 0 nút `< 36px`, `0px` tràn ngang ở `360px` & `375px`, `skip-link` nhảy tiêu điểm vào `<main>`, khôi phục tiêu điểm tường minh cho `<dialog>` và `#merge-panel`, trạng thái `disabled`/`aria-disabled` đồng bộ cho nút Hoàn tác và Duyệt & Lưu.
18. **[ĐÃ XONG] Bộ lập lịch nhắc việc cục bộ (nhắc tương đối, nhắc cố định chỉ đọc, chống báo trùng SQLite & Windows Toast tùy chọn) (`5b22b40`):**
    - Đạt **`14/14`** kịch bản (đổi giờ tự dời giờ nhắc, hủy tự tắt nhắc, `RRULE`/`EXDATE`/`RECURRENCE-ID`/DST), sai lệch thời điểm thực **`6.6 ms`**, thêm API `GET /api/reminders/upcoming` & `POST /api/reminders/check-due`, 0 telemetry.
19. **[ĐÃ XONG] Sao lưu & khôi phục mã hóa cục bộ AES-256-GCM + PBKDF2-HMAC-SHA256 (`.smbak`, `POST /api/backup/export` & `/restore`) (`3879021`):**
    - Bảo toàn 100% sự kiện, lịch sử hoàn tác, dấu vân tay chống trùng và liên kết lịch ngoài; đạt **`10/10`** bài kiểm tra kháng sửa đổi/cắt cụt/rollback nguyên tử, nén `0.405×`, mã hóa/giải mã `~250 ms`, 0 lộ mật khẩu/tiêu đề trong log.
20. **[ĐÃ XONG] Adapter lịch thật Outlook / Microsoft Graph v1.0 & ma trận kiểm định 3 nhà cung cấp (`caldav` + `google_calendar` + `microsoft_graph`, 100% mock-tested) (`fe46b73`):**
    - Hỗ trợ đọc trước với quy đổi Windows TZID (`SE Asia Standard Time`, `Tokyo Standard Time`...), lọc HTML body an toàn, cô lập sự kiện cả ngày/lặp, xem trước diff, ghi ngược có duyệt (`PATCH` + `POST /cancel`) với khóa lạc quan `If-Match` (`412` dừng an toàn); đạt **`15/15`** ca trên 3 nhà cung cấp (từ `10/15`), 0 kết nối tài khoản thật, 0 lộ token trong log.
21. **[ĐÃ XONG] Giao diện web cho Nhắc việc cục bộ, Sao lưu/Khôi phục mã hóa `.smbak` & Xem diff đẩy 3 nhà cung cấp lịch + 8 ca Playwright E2E + 14/14 WCAG 2.1 AA (`78c2fb0`):**
    - Đưa toàn bộ #18/#19/#20 lên giao diện một màn hình (ngăn thu gọn sạch sẽ), bổ sung 2 ca Playwright E2E trên Chrome thật (`6 → 8` ca), mở rộng kiểm định WCAG 2.1 AA lên **`14/14`** (`0` lỗi tương phản, `0` nút `< 36px`, `0px` tràn ngang ở `360px`), và bổ sung 2 ảnh chụp giao diện thật (dữ liệu giả) vào [docs/WALKTHROUGH.md](WALKTHROUGH.md).
22. **[ĐÃ XONG] Trình cài đặt/gỡ cài đặt Windows user-level (`HKCU`), `-AutoStart` tùy chọn (`--enable-reminders`), loại trừ gói dev khỏi PyInstaller & kiểm chứng đóng băng `.exe` (`0d1a7e9`):**
    - Nâng cấp `install-windows-portable.ps1` (Add/Remove Programs `HKCU`, `-AutoStart` tùy chọn chạy nền không mở tab trình duyệt, `-DesktopShortcut`), thêm `uninstall-windows-portable.ps1` (mặc định giữ nguyên dữ liệu tại `%LOCALAPPDATA%\SlotMendData`), tách lưu DB của bản frozen ra `%LOCALAPPDATA%\SlotMendData\slotmend.db`; đo thực tế gói `onedir` (**`21.61 MB` zip**, khởi động lạnh trung vị **`1,626.3 ms`**, **8/8** smoke test PASS gồm cả AES-256-GCM `.smbak` trong `.exe`).
23. **[ĐÃ XONG] OCR cục bộ 3 tầng (`Ollama Vision` → `Tesseract vie+eng` → `Windows WinRT`) + bộ lọc nhiễu ảnh chụp di động & benchmark 8 ảnh giả lập (`93274e8`):**
    - Bổ sung tầng 2 `Tesseract (vie+eng)` đa nền tảng (có thông báo fallback tiếng Việt rõ ràng khi thiếu `tesseract` hoặc gói `vie`), bộ lọc nhiễu thanh trạng thái/timestamp `Đã xem` và chuẩn hóa lỗi OCR Latin; nâng độ chính xác đề xuất đầu cuối từ **`3/8 → 8/8 (100%)`** và giảm CER trung bình **`4.55×`** (`0.6870 → 0.1509`) trên 8 ảnh giả lập (0 dữ liệu thật).
24. **[ĐÃ XONG] Bộ đo tiếng Việt nâng cao `v5_multistep` (24 hội thoại đổi nhiều bước, phủ định cục bộ, câu điều kiện `nếu...thì`, quay lại lịch cũ & phản đề xuất) + báo cáo Accuracy/Macro-F1 (`b6051ff`):**
    - Nâng `v5_multistep` từ `resolved 11/17, timely_ask 1/7, wrong_field 11/19` lên **`resolved 17/17, timely_ask 7/7, wrong_field 0/13, Accuracy 1.000, Macro-F1 1.000`** (`0.58 ms`/ca); tổng toàn bộ **6 bộ benchmark tiếng Việt: `150/150` (0 hồi quy)**.
25. **[ĐÃ XONG] Nhập/xuất đa định dạng lịch & danh bạ (`CSV` Excel UTF-8 BOM, `JSON` có phiên bản, `vCard .vcf` RFC 6350) + bộ chọn định dạng xuất trên UI (`265f649`):**
    - Đạt **`14/14 (100%, 83.7 ms)`** kiểm định khứ hồi, cô lập dòng lỗi (`ImportIssue`), bảo toàn dấu tiếng Việt, `RRULE`/`EXDATE`/nhắc việc, idempotent khi nhập lại CSV và 0 lộ PII trong log.
26. **[ĐÃ XONG] Độ bền cơ sở dữ liệu SQLite (`PRAGMA integrity_check` + `foreign_key_check`, `schema_migrations` rollback nguyên tử, cách ly & khôi phục DB hỏng từ `.smbak`) (`42d8a6d`):**
    - Đạt **`12/12 (100%)`** ca tiêm lỗi giả lập (nâng cấp v0→v3, rollback migration lỗi không rò bảng tạm, phát hiện hỏng header/cắt cụt 50%/lật bit B-tree/lỗi khóa ngoại, chặn sai mật khẩu trước khi chạm DB, cách ly `.corrupt.<ts>` và thay thế nguyên tử với Hoàn tác chạy bình thường sau khôi phục).
27. **[ĐÃ XONG] Phát hiện xung đột ngay khi nhập (`RRULE`/`EXDATE`/`RECURRENCE-ID`/DST), tìm kiếm tiếng Việt không dấu đa bộ lọc (`GET /api/events/search`) & thống kê lịch cục bộ (`GET /api/calendar/stats`) (`c80f6cf`):**
    - Đạt **`12/12 (100%)`** kịch bản (quét 50 sự kiện chỉ **`1.21 ms`**, `EXDATE`/`RECURRENCE-ID`/DST chính xác, 0 báo nhầm lịch đã hủy), thêm 5 nút lọc nhanh & ngăn thống kê trên UI giữ vững WCAG AA `14/14` và `0` lộ PII trong log.
28. **[ĐÃ XONG] Nhật ký đẩy lịch ngoài & hoàn tác lịch ngoài khóa lạc quan `If-Match` ETag (`POST /api/integrations/push/rollback`, schema `v4_remote_push_audit`, 100% mock-tested) (`9e247a5`):**
    - Khép kín vòng an toàn Đọc trước → Xem diff → Duyệt đẩy → Hoàn tác lịch ngoài trên cả 3 nhà cung cấp (`CalDAV`/`Google`/`Outlook`), đạt **`18/18 (100%)`** (từ `15/15`), chặn hoàn tác lặp & dừng an toàn `CONFLICT_STOPPED` khi HTTP `412`.
29. **[ĐÃ XONG — ĐO & GIỮ BASELINE] Đối đầu thực tế mô hình cục bộ `qwen3:1.7b` (Ollama) vs `rules_engine` trên 78 hội thoại khó (`eval` + `v4_slang` + `v5_multistep`) (`73dc1f3`):**
    - `qwen3:1.7b` chỉ đạt **`17/55 (30.9%)`** resolved, `14/23` timely_ask, `45/56` wrong_field (`~1,166 ms`/ca) so với `rules_engine` **`55/55 (100%)`**, `23/23` timely_ask, `0/47` wrong_field (`0.48 ms`/ca). Đúng nguyên tắc khoa học: **bỏ ý định đưa mô hình nhỏ lên mặc định**, giữ `rules_engine` làm mặc định và ghi đủ số liệu + 3 nhóm lỗi trong [docs/BENCHMARK_REPORT.md](BENCHMARK_REPORT.md).
30. **[ĐÃ XONG] Đồng bộ phát hành `v1.1.0`, `CHANGELOG.md` & quy trình tự động đóng gói kiểm chứng `SHA256SUMS.txt` (`scripts/prepare_release.py` + `scripts/prepare-release.ps1`) (`5101c40`):**
    - Đồng bộ phiên bản `1.1.0` trên `pyproject.toml`, `slotmend.__version__`, trình cài Windows và `CHANGELOG.md`; đóng gói kiểm chứng thực tế `wheel` (`0.12 MB`) + `sdist` (`1.14 MB`) + `slotmend-windows-portable.zip` (`21.61 MB`) kèm phát hiện lật 1 byte trong `tests/test_release_pipeline.py`.
31. **[ĐÃ XONG] Duyệt đẩy lịch ngoài theo từng trường (`approved_fields`), chế độ `Dry-Run` (0 ghi) & nút Hoàn tác lịch ngoài trực tiếp trên giao diện (100% mock-tested) (`98156c3`):**
    - Nâng ma trận 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook`) từ `18/18` lên **`21/21 (100%)`**, chỉ đẩy đúng trường được chọn (giữ nguyên trường chưa chọn trên lịch gốc), thêm nút `Chạy thử (Dry-Run)` & `Hoàn tác lần đẩy gần nhất (If-Match)` được kiểm chứng E2E trên Chrome thật.
32. **[ĐÃ XONG] Gắn nhãn đa lịch (`source_calendar`, schema `v5`) & ma trận xung đột `RRULE` phức tạp / DST Bắc–Nam bán cầu (`14/14`) (`4076636`):**
    - Hỗ trợ gắn nhãn nguồn lịch khi nhập (`?source_calendar=work`), lọc & thống kê xung đột liên lịch (`is_cross_calendar`), kiểm chứng `BYDAY=-1FR`, `BYDAY=2TU`, `BYSETPOS=-1`, `INTERVAL=2`, DST `Australia/Sydney` + `Europe/London` + `America/New_York` + `EXDATE`/`RECURRENCE-ID` và bảo toàn 100% qua `.smbak`.
33. **[ĐÃ XONG] Bộ kiểm thử tính chất & fuzz đột biến 1,500 ca (seed `20261216`) + vá lỗi thực tế thứ tự LIFO cùng microsecond trên Windows (`ff70da6`):**
    - Quét 1,500 ca trong `1.36s` trên NLP (400), `.ics` (300), CSV/JSON/vCard (300), `RRULE`/DST (200) và SQLite 3-way merge/Undo (300); phát hiện & vá lỗi thật khi 2 bản ghi trùng `created_at` trên Windows bằng `ORDER BY created_at DESC, rowid DESC`, đạt **`1,500/1,500 (100%)`**.
34. **[ĐÃ XONG] Kiểm định sâu WCAG 2.1 AA + Screen-Reader (`18/18`) & tái đóng gói kiểm chứng thực bản Windows portable `v1.1.0` (`11/11` smoke `.exe`) (`e423f35`):**
    - Mở rộng kiểm định trình duyệt thật từ `14/14 → 18/18` (`aria-pressed` bàn phím, ngăn thống kê `360px` `0px` overflow, không nhảy cấp tiêu đề/trùng ID/thiếu nhãn); tái build gói Windows portable `v1.1.0` (`21.65 MB`, khởi động lạnh trung vị **`1,610.8 ms`**, **`11/11`** smoke test trên `slotmend.exe` gồm `schema v5` + `.smbak` + CSV BOM PASS) & xác minh `SHA256SUMS.txt`.
35. **[ĐÃ XONG] Tiền xử lý OCR Dark-Mode / chữ nhỏ 0 MB & ghép nhiều ảnh chụp hội thoại chống trùng lặp (`POST /api/ocr/extract-batch`) (`65245bd`):**
    - Tự chuẩn hóa nền tối + phóng đại ảnh chữ nhỏ bằng `System.Drawing` cục bộ, ghép nhiều ảnh chụp khử dòng chồng lặp ở biên ảnh (`stitch_ocr_transcripts`), sửa cờ `ocr_available` offline; nâng tập 14 ảnh giả lập từ `12/14` lên **`14/14 (100%)`** (tập 6 ảnh khó từ `4/6 → 6/6`, giảm CER tập khó **`1.75×`** từ `0.3176 → 0.1810`, ghép 3 ảnh Dark Mode giảm CER **`3.5×`**).
36. **[ĐÃ XONG] Bộ đo hội thoại dài 6–10 lượt `v6_long_threads` (24 ca) & nhắc việc tương đối nâng cao (`d349ed9`):**
    - Hỗ trợ nhắc việc tự nhiên (`nửa tiếng`, `1 tiếng rưỡi`, `1h15`), xóa/tắt nhắc tương đối giữ nguyên nhắc cố định, chặn nhắc thăm dò chưa chốt, đổi giờ tuyệt đối nối tiếp dịch giờ tương đối & cộng dồn nhiều bước không đếm lặp echo; nâng `v6_long_threads` từ `acc 0.625 / F1 0.343 / resolved 9/20` lên **`acc 1.000 / F1 1.000 / resolved 20/20 / timely_ask 4/4`**, tổng **6 tập đo: `174/174 (100%)`**.
37. **[ĐÃ XONG] Hàng đợi đồng bộ lịch ngoài nhiều sự kiện (`queue/preview`, `queue/push`, `queue/rollback`), schema `v6`, nạp `token_file` & bảo vệ HTTPS (`4d6611e`):**
    - Mở rộng ma trận kiểm định 3 nhà cung cấp mock cục bộ từ `21/21` lên **`28/28 (100%)`**, hỗ trợ xem diff đa sự kiện, Batch Dry-Run (`0` ghi), duyệt chọn lọc, cô lập `412` / `stop_on_conflict`, hoàn tác cả đợt bằng `batch_id`, chặn HTTP không mã hóa ngoài `localhost` và nạp token cục bộ `0` lộ log/SQLite.
38. **[ĐÃ XONG] Tối ưu khởi động lạnh & dung lượng gói Windows (`19.95 MB`, `1.17s`, nhanh hơn `1.38×`) + Demo động GIF cục bộ (`docs/assets/slotmend-demo.gif`) (`87a2bcb`):**
    - Lazy-import `cryptography` & `httpx`, dò loopback TCP nhanh, `uvicorn(http="h11", ws="none")`, PyInstaller `optimize=1` & loại trừ module thừa giảm thời gian khởi động lạnh `slotmend.exe` từ **`1,610.8 ms → 1,166.3 ms`** và dung lượng zip từ **`21.65 MB → 19.95 MB`** với **`11/11` smoke PASS**; tạo ảnh động `docs/assets/slotmend-demo.gif` (6 khung hình, `615.7 KB`, 100% dữ liệu giả) nhúng trực tiếp vào `README.md` & `docs/WALKTHROUGH.md`.
39. **[ĐÃ XONG] Đề xuất khung giờ trống thay thế khi xung đột (`RRULE`/`EXDATE`/`RECURRENCE-ID`/DST) & mẫu tin nhắn trả lời tiếng Việt (`7e997ae`):**
    - Tự động gợi ý tới 3 khung giờ trống gần nhất không trùng lịch khác (`Proposal.alternative_slots`, `suggested_reply_vi`, `POST /api/calendar/free-slots`), đạt **`14/14 (100%, 0 chồng lấn)`**, `p50 = 2.47 ms` trên 50 sự kiện.
40. **[ĐÃ XONG] Tách đa cuộc hẹn trong cùng 1 đoạn chat (`POST /api/proposals/analyze-batch`, bộ đo `v7_multi_event` `16/16`) & vá lỗi trích xuất địa điểm `20h tại Quán...` (`b2d0ed4`):**
    - Nâng từ **`4/16 (0/12 đa sự kiện)`** lên **`16/16 (12/12 đa sự kiện + 4/4 chống tách nhầm đơn sự kiện, 2.28 ms/ca)`**, đưa tổng toàn bộ 7 tập đo tiếng Việt lên **`190/190 (100%)`**.
41. **[ĐÃ XONG] Bộ 8 lệnh CLI ngoại tuyến đầy đủ (`import`, `list`, `search`, `stats`, `analyze`, `export`, `backup`, `doctor`) có `--json` & khóa an toàn `--yes` (`01ab201`):**
    - Tải lười FastAPI/Uvicorn (`slotmend doctor --json` chạy lạnh `613.7 ms`, không nạp web stack), khóa `--apply` bắt buộc `--yes`, bảo mật mật khẩu `.smbak` qua biến môi trường/prompt, 0 telemetry.
42. **[ĐÃ XONG] Giao diện Web cho Đề xuất giờ trống + Hàng đợi đồng bộ đa lịch, WCAG 2.1 AA `20/20`, Chrome E2E `9/9` & Kiểm định `.exe` `13/13`:**
    - Hiện chip khung giờ trống + nút 1-nhấp sao chép tin nhắn trả lời dưới cảnh báo xung đột, nút xem/chạy thử Dry-Run hàng đợi nhiều lịch ngay trên giao diện; đạt **`20/20` WCAG AA**, **`9/9` Playwright E2E**, và **`13/13` smoke test trực tiếp trên `slotmend.exe`** (`19.98 MB`, gồm `slotmend.exe doctor --json`).

## Còn mở cho giai đoạn tiếp theo

- **Đo thời gian thao tác thực tế từ người dùng thật so với sửa tay:** Cần thử nghiệm có kiểm soát với người dùng tình nguyện trên dữ liệu giả.
- **Đánh giá mô hình tiếng Việt cục bộ cỡ lớn hơn (7B–14B) trên phần cứng đủ VRAM:** So sánh công bằng trên cùng tập 126 hội thoại.
- **Tạo tag phát hành chính thức (`v1.1.0`) khi chủ dự án sẵn sàng công bố bản phát hành Windows.**
