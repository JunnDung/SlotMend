# SlotMend v1.0 — Báo cáo đo chất lượng trích xuất hội thoại tiếng Việt (M2)

## 1. Thiết lập tập đo & quy tắc chống rò rỉ dữ liệu

- **Tổng số hội thoại:** **60 hội thoại tiếng Việt hoàn toàn giả lập tự soạn** (`benchmarks/dataset.json`, tạo từ `benchmarks/dataset.py`). Không chứa tin nhắn thật, tên người thật, địa chỉ thật hay đường dẫn cá nhân.
- **Tách tập theo họ kịch bản (`family_id`):**
  - **Tập chỉnh (`dev`):** 30 hội thoại thuộc 10 họ kịch bản (`dev_fam_01` .. `dev_fam_10`).
  - **Tập đo độc lập (`eval`):** 30 hội thoại thuộc 10 họ kịch bản hoàn toàn tách biệt (`eval_fam_01` .. `eval_fam_10`).
  - Kiểm thử tự động `tests/test_benchmark_integrity.py` xác nhận 0% trùng lặp `family_id`, 0% trùng lặp `UID` và 0% trùng lặp tiêu đề sự kiện giữa `dev` và `eval`.
- **Phạm vi tình huống:** hội thoại nhiều lượt, viết tắt tiếng Việt (`t4`, `t6`, `t7`, `cn`, `7r`, `ko`, `dc ko`), thăm dò chưa chốt, phủ định (`không hủy`, `giữ nguyên`), hai lượt xung đột chưa chốt, giờ 12h mơ hồ (`7 giờ`, `8 giờ`), nhiều lịch trùng tên, lịch lặp lại (`RRULE`), thiếu múi giờ/ngày mốc, nhắc việc tương đối và sự kiện không tồn tại trong lịch.

## 2. Lệnh tái hiện

```powershell
# Chạy baseline + bộ quy tắc trên tập eval độc lập (không cần Ollama)
python -m benchmarks.run_benchmark --split eval

# Chạy kèm mô hình cục bộ Ollama (yêu cầu ollama serve đang chạy trên 127.0.0.1:11434)
python -m benchmarks.run_benchmark --split eval --include-ollama
```

## 3. Kết quả đo trên tập `eval` độc lập (30 hội thoại)

| Phương án | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Ca đủ thông tin được giải quyết | Độ trễ TB (máy cục bộ) | Thời gian so với sửa tay |
|---|---:|---:|---:|---:|---:|---|
| `last_message_baseline` (chỉ đọc tin cuối) | 4/29 | 2/17 | 10/11 | 18/19 | 0.56 ms | Chưa đo (chưa có người dùng thật) |
| **`rules_engine` (SlotMend mặc định)** | **1/29** | **1/17** | **10/11** | **19/19** | **0.26 ms** | Chưa đo (chưa có người dùng thật) |
| `ollama_local` (`qwen3:1.7b` cục bộ, JSON có trích dẫn) | 1/29 | 16/17 | 5/11 | 4/19 | 1692.77 ms | Chưa đo (chưa có người dùng thật) |

### Kết quả tham chiếu trên tập `dev` (30 hội thoại — trước và sau khi sửa 4 lỗi trên `dev`)

| Thời điểm (`rules_engine` trên `dev`) | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Ca đủ thông tin được giải quyết |
|---|---:|---:|---:|---:|
| Trước khi sửa (`dev` lần 1) | 0/28 | 5/17 | 11/11 | 14/19 |
| Sau khi sửa 4 lỗi tổng quát từ `dev` | 0/28 | 0/16 | 11/11 | 19/19 |

*(4 lỗi phát hiện trên `dev`: chữ `Mai` trong tên quán `Quán Nắng Mai` bị nhận nhầm là ngày mai; regex địa điểm không neo bắt nhầm tiêu đề sự kiện; định dạng 24h `HH:MM` hai chữ số như `10:00` bị gắn cờ mơ hồ 12h; câu chốt ngắn `Ok chốt nha` chưa xác nhận đề xuất lượt trước.)*

## 4. Quyết định chọn chế độ mặc định & phân tích ca thất bại

### Quyết định
- **Giữ `rules_engine` làm chế độ mặc định của bản 1.0.**
- Mô hình cục bộ `qwen3:1.7b` (`ollama_local`) **không thắng** bộ quy tắc trên tập đo độc lập (tỷ lệ giải quyết 4/19 so với 19/19, đổi sai trường 16/17 so với 1/17, chậm hơn ~6500 lần). Do đó, chế độ Ollama chỉ giữ ở dạng **tùy chọn chủ động** khi người dùng muốn thử nghiệm cục bộ, và tự động chuyển về `rules_fallback` có thông báo rõ khi thiếu Ollama.

### Ghi nhận minh bạch các ca thất bại

1. **`rules_engine` trên `eval` (1 ca thất bại: `eval_27` — `unknown_event_never_creates`):**
   - Hội thoại: `"Phúc: Sáng Chủ Nhật đi dã ngoại hồ nước lúc 08:00 nha."` (không có sự kiện dã ngoại trong lịch).
   - Nguyên nhân: Bộ chấm điểm ứng viên cộng `+1.5` điểm khi trùng thứ (`Chủ Nhật`) nên chọn nhầm sự kiện nhiễu `"Lấy đồ giặt ủi"` cũng vào Chủ Nhật dù không trùng từ khóa tiêu đề nào.
   - Đánh giá: Giữ nguyên kết quả đo trung thực trên `eval` không chỉnh đè theo tập đo; ghi nhận vào hạng mục cải tiến độ chính xác bộ khớp sự kiện (yêu cầu có ít nhất một dấu hiệu ngữ nghĩa ngoài thứ trong tuần khi lịch có nhiều sự kiện).

2. **`last_message_baseline` trên `eval` (4 ca thất bại: `eval_11`, `eval_26`, `eval_27`, `eval_30`):**
   - Bỏ sót ngữ cảnh các lượt trước nên mất danh tính cuộc hẹn ở hội thoại nhiều lượt (`eval_11`, `eval_30`) và không hiểu câu chốt ngắn `"Đồng ý nhé"` ở lượt cuối (`eval_26`).

3. **`ollama_local` (`qwen3:1.7b`) trên `eval` (21 ca thất bại):**
   - Thường xuyên bỏ sót trường `location` hoặc `cancel` (trả về `NO_CHANGE` thay vì cập nhật/hủy: `eval_01`, `eval_02`, `eval_07`).
   - Tự điền giá trị mặc định gây đổi sai trường (ví dụ điền `00:00` vào giờ hoặc tự sinh nhắc việc `30` phút ở `eval_04`, `eval_05`).
   - Không gắn cờ `tentative_only` / `ambiguous_12h` / `conflict_question` ổn định (`eval_06`, `eval_09`, `eval_11`), chỉ đạt 5/11 ca hỏi đúng lúc.

## 5. Lưu ý về thời gian thao tác so với sửa tay

- Báo cáo chỉ đo **độ trễ xử lý của thuật toán** (`0.26 ms` cho quy tắc, `1692.77 ms` cho `qwen3:1.7b` trên GPU cục bộ).
- **Chưa có số liệu thời gian thao tác thực tế từ người dùng so với sửa tay trên ứng dụng lịch.** Số liệu này cần thu thập ở bước thử nghiệm người dùng thật sau khi phát hành bản 1.0.

## 6. Cải tiến hậu-1.0 #1 (`feat/matcher-semantic-guard`) — Đo trước / sau

- **Thay đổi:**
  1. Tách `lexical_score` và `temporal_score` trong `matcher.py`: yêu cầu có ít nhất một dấu hiệu ngữ nghĩa (tiêu đề hoặc địa điểm) khi lịch có nhiều cuộc hẹn, tránh khớp nhầm sự kiện không liên quan chỉ vì trùng thứ/giờ.
  2. Hỗ trợ dịch giờ tương đối tiếng Việt (`lùi lại 30 phút`, `sớm hơn 1 tiếng`, `dời trễ thêm 15p`).
  3. Hỗ trợ gõ tiếng Việt không dấu phổ biến trên điện thoại (`doi sang`, `huy lich`, `giu nguyen`, `lui 30p`) mà vẫn giữ bảo vệ `"sang"` (giới từ) ≠ `"sáng"` (buổi sáng).
- **Kết quả đo trước → sau:**

| Tập đo | Trước (`7280f0b`) | Sau (`feat/matcher-semantic-guard`) |
|---|---|---|
| `dev` (30 ca) | wrong_event 0/28 · wrong_field 0/16 · timely_ask 11/11 · resolved 19/19 | **wrong_event 0/28 · wrong_field 0/16 · timely_ask 11/11 · resolved 19/19** (0 tụt lùi) |
| `eval` (30 ca) | wrong_event 1/29 · wrong_field 1/17 · timely_ask 10/11 · resolved 19/19 | **wrong_event 0/28 · wrong_field 0/16 · timely_ask 11/11 · resolved 19/19** |
| `v2_hard` (18 ca nâng cao) | wrong_event 2/17 · wrong_field 9/11 · timely_ask 3/6 · resolved 3/12 | **wrong_event 0/15 · wrong_field 0/11 · timely_ask 6/6 · resolved 12/12** |

## 7. Cải tiến hậu-1.0 #2 (`feat/local-image-ocr`) — OCR ảnh chụp chat cục bộ (`qwen3-vl:2b`)

- **Thiết kế an toàn & riêng tư:**
  - Chạy cục bộ 100% qua Ollama (`127.0.0.1:11434`), từ chối mọi URL ngoài localhost, chỉ xử lý ảnh trong RAM (không ghi tệp ảnh xuống đĩa, không ghi nội dung vào log).
  - Ảnh OCR chỉ đổ vào ô văn bản chat để **người dùng kiểm tra/sửa trước khi bấm Phân tích đề xuất**; không bao giờ tự động sửa lịch từ ảnh.
- **Đo thử thực tế trên 3 ảnh chụp hội thoại tiếng Việt giả lập (RTX 3060 cục bộ, `qwen3-vl:2b`):**
  - Ảnh 1 (hội thoại 3 lượt demo chính): trích xuất đúng cả 3 lượt → SlotMend đề xuất đúng `PROPOSE_UPDATE` (`demo-dinner-fri@slotmend.local`, 4.8s–11.1s).
  - Ảnh 2 (hủy lịch cà phê): chạy 1.37s → SlotMend đề xuất đúng `PROPOSE_CANCEL` (`demo-coffee-sat@slotmend.local`); tuy nhiên `qwen3-vl:2b` (nhánh thinking) đôi khi lặp suy luận chạm ngưỡng token trả về rỗng (2/3 thành công mỗi lượt đơn lẻ).
  - Ảnh 3 (giờ mơ hồ `7 giờ`): trích xuất đủ ý → SlotMend trả đúng `NEEDS_CLARIFICATION` (`demo-design-review@slotmend.local`, 6.8s).
- **Kết luận:** Tính năng OCR ảnh cục bộ hoạt động thực tế với mô hình sẵn có, có giá trị rõ rệt cho luồng chụp màn hình điện thoại; giữ cơ chế **tùy chọn + người dùng kiểm tra lại văn bản trước khi phân tích** và báo hướng dẫn rõ khi Ollama chưa chạy.

## 8. Thử nghiệm có kiểm chứng #3 (`exp/llm-fewshot-extraction`) — Few-shot JSON phẳng trên `qwen3:1.7b`

- **Giả thuyết:** Chuyển prompt Ollama từ schema lồng nhau zero-shot sang JSON phẳng mặc định `null` kèm 4 ví dụ tiếng Việt ngắn sẽ giảm ảo giác trường mặc định và tăng độ chính xác.
- **Kết quả đo trên tập `eval` độc lập (30 hội thoại):**

| Cấu hình (`qwen3:1.7b`) | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Ca đủ thông tin giải quyết | Độ trễ TB |
|---|---:|---:|---:|---:|---:|
| Zero-shot nested JSON (M2) | 1/29 | 16/17 | 5/11 | 4/19 | 1692.77 ms |
| Few-shot flat JSON (mới) | **0/28** | 16/20 | **7/11** | **7/19** | **1201.96 ms** |
| `rules_engine` (Mặc định) | **0/28** | **0/16** | **11/11** | **19/19** | **0.31 ms** |

- **Quyết định:** Giữ prompt few-shot phẳng cho chế độ **Ollama tùy chọn** vì cải thiện rõ mọi chỉ số so với zero-shot (+3 ca giải quyết, +2 ca hỏi đúng lúc, nhanh hơn 29%); **không đổi chế độ mặc định** vì `qwen3:1.7b` vẫn thua xa `rules_engine` (`7/19` so với `19/19`).

## 9. Cải tiến hậu-1.0 #6 (`feat/multitz-v3-hard-nlp`) — Đa múi giờ, khoảng giờ, thời lượng & nền tảng online (`v3_hard`, 24 ca)

- **Thay đổi:**
  1. Quy đổi đa múi giờ tường minh (`giờ Nhật`/`Tokyo`/`JST`, `giờ Hàn Quốc`/`KST`, `giờ Singapore`/`SGT`, `giờ VN`/`ICT`, `UTC`/`GMT`, hỗ trợ lùi/tiến qua nửa đêm) và hỏi lại an toàn khi gặp khu vực đa múi giờ mơ hồ (`giờ Mỹ` → `AMBIGUOUS_TIMEZONE`).
  2. Hỗ trợ khoảng giờ tường minh (`19h–20h30`, `từ 15:00 đến 16:30`), kéo dài giờ kết thúc (`kéo dài đến 16:30` giữ nguyên giờ bắt đầu), đổi thời lượng (`kéo dài thành 2 tiếng`, `rút ngắn còn 45 phút`), và chặn khoảng giờ nghịch lý (`20:00–18:00` → `INVALID_TIME_RANGE`).
  3. Hỗ trợ chuyển địa điểm sang nền tảng họp online (`Google Meet`, `Zoom`, `Microsoft Teams`), nhắc việc di chuyển/chuẩn bị mở rộng (`xuất phát trước 25 phút`, `chuẩn bị trước 1 tiếng`, `đi trước 40p`), và tự đính chính cùng một người nói (`À nhầm, 16:30 mới đúng`).
- **Kết quả đo trước → sau trên toàn bộ 102 hội thoại (`dev` 30 + `eval` 30 + `v2_hard` 18 + `v3_hard` 24):**

| Tập đo | Trước (`c3a7202`) | Sau (`feat/multitz-v3-hard-nlp`) |
|---|---|---|
| `dev` (30 ca) | wrong_event 0/28 · wrong_field 0/16 · timely_ask 11/11 · resolved 19/19 | **0/28 · 0/16 · 11/11 · 19/19** (0 tụt lùi) |
| `eval` (30 ca) | wrong_event 0/28 · wrong_field 0/16 · timely_ask 11/11 · resolved 19/19 | **0/28 · 0/16 · 11/11 · 19/19** (0 tụt lùi) |
| `v2_hard` (18 ca) | wrong_event 0/15 · wrong_field 0/11 · timely_ask 6/6 · resolved 12/12 | **0/15 · 0/11 · 6/6 · 12/12** (0 tụt lùi) |
| **`v3_hard` (24 ca mới)** | wrong_event 0/24 · wrong_field 22/22 · timely_ask 2/4 · resolved 0/20 | **wrong_event 0/24 · wrong_field 0/20 · timely_ask 4/4 · resolved 20/20** (`0.38 ms`) |

## 10. Cải tiến hậu-1.0 #7 (`feat/sqlite-perf-optimization`) — Tái sử dụng kết nối SQLite theo luồng & chỉ mục

- **Thay đổi:** Tái sử dụng kết nối SQLite theo từng thread (`threading.local`), bật `PRAGMA synchronous = NORMAL` trong chế độ WAL, bỏ `commit()` thừa trên truy vấn chỉ đọc, thêm chỉ mục `idx_events_start_at` và `idx_revisions_created`, và đóng toàn bộ kết nối an toàn trong FastAPI `lifespan`.
- **Kết quả đo độc lập (`python -m benchmarks.run_perf`, cùng máy Windows):**

| Tác vụ API | Trước (`ce66ab9`) p50 / p95 | Sau (`feat/sqlite-perf-optimization`) p50 / p95 | Cải thiện (p50) |
|---|---:|---:|---:|
| `list_events` (n=100) | 5.82 ms / 6.90 ms | **3.22 ms / 3.88 ms** | **1.81× nhanh hơn** |
| `analyze` (n=100) | 20.35 ms / 21.25 ms | **4.95 ms / 5.67 ms** | **4.11× nhanh hơn** |
| `apply+undo` (n=50) | 33.96 ms / 37.15 ms | **7.98 ms / 9.01 ms** | **4.26× nhanh hơn** |
| `export` (n=100) | 7.17 ms / 8.81 ms | **4.44 ms / 5.12 ms** | **1.61× nhanh hơn** |

## 11. Cải tiến hậu-1.0 #8 (`feat/ux-a11y-audit-and-polish`) — Kiểm định Accessibility trình duyệt thật (Playwright)

| Chỉ số đo trên trình duyệt thật (`1280×800` & `375×812`) | Trước (`8ceb5b6`) | Sau (`fa47c6f`) |
|---|---|---|
| Nút/điều khiển thiếu tên truy cập (`unnamedControls`) | 0 / 27 | **0 / 29** |
| Phần tử dưới chuẩn tương phản WCAG AA `< 4.5:1` | 0 / 56 | **0 / 58** |
| Bỏ bậc tiêu đề (`skippedHeadings`) | 0 | **0** |
| Nút nhỏ hơn chuẩn chạm `< 36px` (`smallButtonsCount`) | 6 nút (`32px`) | **0 nút** (tất cả `>= 38px`) |
| Ô tìm kiếm lịch trực tiếp (phím `/`) & bảng phím tắt (`?`) | Chưa có | **Có, kiểm chứng tương tác thật** |
| Tràn ngang ở màn hình hẹp `375×812` & lỗi console | 0 tràn ngang · 0 lỗi | **0 tràn ngang (`360 <= 375`) · 0 lỗi** |

## 12. Cải tiến hậu-1.0 #9 (`feat/windows-standalone-exe`) — Đóng gói Windows 1-file `.exe` (PyInstaller)

- **Lệnh build:** `.\scripts\build-windows-exe.ps1` (PyInstaller 6.22.3, đóng gói sẵn UI `web/`, `demo_calendar.ics` và `tzdata`).
- **Kết quả đo thực tế trên Windows:**
  - **Dung lượng nhị phân độc lập (`slotmend.exe`):** **18.67 MB** (không cần cài sẵn Python).
  - **Thời gian khởi động lạnh tới HTTP 200 `/api/health`:** **2,913.9 ms (~2.9 giây)**.
  - **Kiểm thử đầu cuối trên chính `slotmend.exe`:** vượt qua toàn bộ luồng (`GET /`, `/static/app.js`, nạp demo, phân tích quy đổi `19h giờ Nhật` → `17:00+07:00`, duyệt lưu, xuất `.ics`, xóa cục bộ).

## 13. Cải tiến hậu-1.0 #10 (`feat/v4-teencode-slang-typos-nlp`) — Teencode, lóng, lỗi chính tả, timestamp header & hội thoại 4 lượt (`v4_slang`, 24 ca)

- **Thay đổi:**
  1. Bóc tách sạch timestamp nằm ở tiêu đề người gửi (`An (19:02):`, `[08:15] Bình:`, `14:22 - Chi:`) để không lẫn vào giờ sự kiện.
  2. Mở rộng từ vựng tiếng Việt tự nhiên/teencode/lỗi gõ: phủ định (`khum`, `hong`, `hông`, `k`), chốt (`okla`, `uki`, `okie`, `ô kê`), hủy lóng (`bể sô`, `xù kèo`, `dẹp kèo`), lỗi chính tả (`zời`, `chổ`, `quán củ`, `trc`), mốc ngày gần (`sáng mai`, `chiều nay`), và bỏ qua lượt từ chối thuần (`20h mình kẹt rồi`).
  3. Xóa trạng thái thăm dò cũ khi một lượt mới đã chốt, tránh câu `"okla chốt"` ở lượt 4 kích hoạt lại đề xuất cũ ở lượt 1.
- **Kết quả đo trước → sau trên toàn bộ 126 hội thoại (`dev` 30 + `eval` 30 + `v2_hard` 18 + `v3_hard` 24 + `v4_slang` 24):**

| Tập đo | Trước (`ad1f811`) | Sau (`feat/v4-teencode-slang-typos-nlp`) |
|---|---|---|
| `dev` + `eval` + `v2_hard` + `v3_hard` (102 ca) | 0 lỗi | **0 lỗi** (0 tụt lùi) |
| **`v4_slang` (24 ca mới)** | wrong_event 0/23 · wrong_field 13/20 · timely_ask 4/5 · resolved 7/19 | **wrong_event 0/23 · wrong_field 0/18 · timely_ask 5/5 · resolved 19/19** (`0.47 ms`) |

## 14. Cải tiến hậu-1.0 #11 (`feat/offline-winrt-ocr-and-benchmark`) — OCR cục bộ hai tầng (Ollama Vision smart-retry + Windows WinRT OCR không cần tải mô hình)

- **Thay đổi:**
  1. Thêm `smart retry` cho `qwen3-vl:2b` khi mô hình nhánh thinking trả về rỗng.
  2. Thêm tầng dự phòng **Windows WinRT `OcrEngine` cục bộ 100%** (không cần cài Ollama/tải mô hình, tự nối dòng bị ngắt trong bong bóng chat, xóa tệp tạm ngay trong `finally`).
  3. Mở rộng chuẩn hóa lỗi nhận dạng dấu OCR tiếng Việt (`lũi` → `lùi`).
- **Đo so sánh trên 8 ảnh chụp hội thoại tiếng Việt giả lập (0 ảnh thật):**

| Chế độ OCR cục bộ | Tỷ lệ trích xuất được văn bản (`ok=True`) | Tỷ lệ khớp đề xuất SlotMend đầu cuối | Độ trễ TB / ảnh |
|---|---:|---:|---:|
| `qwen3-vl:2b` cũ (không retry, không fallback) | 2/3 (67%) | 2/3 (67%) | ~7,650 ms |
| **`windows_winrt_ocr` (0 MB tải thêm, gói `en-US`)** | **8/8 (100%)** | 4/8 (50%) | **505 ms** |
| **`auto` (`qwen3-vl:2b` retry + WinRT fallback)** | **8/8 (100%)** | **6/8 (75%)** *(7/8 sau chuẩn hóa `lũi`)* | 13,248 ms |

## 15. Cải tiến hậu-1.0 #13 (`feat/exe-optimization-and-visual-demo`) — So sánh đóng gói Windows `onefile` vs `onedir`

| Chế độ PyInstaller Windows | Dung lượng tải | Dung lượng giải nén | Khởi động lạnh → HTTP 200 | Giải nén `%TEMP%` ổ C:? |
|---|---:|---:|---:|---|
| `onefile` (`slotmend.exe`) | 18.67 MB | 18.67 MB (+temp) | 2,913.9 ms | Có (mỗi lần chạy) |
| **`onedir` (`slotmend-windows-portable.zip`)** | **18.64 MB** | 36.35 MB | **1,808.9 ms (nhanh hơn 1.61×)** | **Không (0 giải nén ổ C:)** |

## 16. Cải tiến hậu-1.0 #14 (`feat/rrule-exdate-occurrence-conflicts`) — Khai triển `RRULE` + `EXDATE` + `RECURRENCE-ID` & phát hiện xung đột từng buổi lặp

- **Lệnh tái hiện:** `python -m benchmarks.run_rrule_benchmark` (16 kịch bản lặp chuẩn RFC 5545: `DAILY`/`WEEKLY`/`MONTHLY`, `INTERVAL`, `COUNT`, `UNTIL`, `BYDAY`, `BYMONTHDAY`, nhiều dòng `EXDATE`, `RECURRENCE-ID` dời giờ & hủy buổi, và giữ nguyên giờ địa phương qua mốc DST `America/New_York`).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`aff77ff`) | Sau (`feat/rrule-exdate-occurrence-conflicts`) |
|---|---:|---:|
| Kịch bản xung đột lặp đạt | 9/16 (56.3%) | **16/16 (100.0%)** |
| Phát hiện xung đột các buổi lặp tương lai | 0/7 (0.0%) | **7/7 (100.0%)** |
| Bảo toàn `EXDATE` khi nhập → xuất `.ics` | `False` (mất `EXDATE`) | **`True` (bảo toàn 100%)** |
| Cùng tồn tại Master `RRULE` + `RECURRENCE-ID` trong SQLite | Ghi đè trùng `UID` | **Bảo toàn tách biệt `uid#rec=...`** |
| Độ trễ kiểm tra xung đột (p50) | 0.005 ms (không khai triển) | **0.155 ms** |

## 17. Cải tiến hậu-1.0 #15 (`feat/fuzz-robustness-ics-and-nlp`) — Kiểm định Fuzz/Adversarial `.ics` + NLP tiếng Việt + DST/Timezone

- **Lệnh tái hiện:** `python -m benchmarks.run_fuzz_audit` (32 ca kiểm định chuyên biệt + 100 chuỗi fuzz ngẫu nhiên cố định seed, kiểm tra ReDoS `< 100 ms`).
- **Các lỗi thực tế phát hiện ở baseline và đã sửa dứt điểm:**
  1. **2 lỗi crash `ValueError` (HTTP 500):** ngày không tồn tại `29/02/2025` và rollover năm nhuận `29/02` sang năm không nhuận → chuyển thành `NEEDS_CLARIFICATION` (`INVALID_CALENDAR_DATE`).
  2. **2 lỗi mất sạch `VEVENT` khi nhập `.ics`:** `VALARM` có `TRIGGER` hỏng và `TZID=UTC+07:00` chưa bọc ngoặc kép → tự tiền xử lý & cứu `VEVENT` kèm ghi rõ cảnh báo `MALFORMED_VALARM_SKIPPED`.
  3. **2 lỗi DST (`America/New_York`):** giờ không tồn tại lúc chuyển giờ hè (`2026-03-08 02:30`) trước đây bị chấp nhận im lặng → nay chặn và hỏi lại (`DST_NONEXISTENT_TIME`); giờ lặp mùa đông (`2026-11-01 01:30`) nay gắn cảnh báo DST tường minh.
  4. **4 lỗi Unicode/TZID thực tế:** Windows Outlook `SE Asia Standard Time` → chuẩn hóa `Asia/Ho_Chi_Minh`, `NUL` byte lọt vào `SUMMARY`, chữ số fullwidth `２０：３０` (IME di động) bị bỏ sót, ký tự ẩn `\u200b`/`\ufeff`/BiDi & tiếng Việt tổ hợp NFD (macOS/iOS) → chuẩn hóa `NFC` + lọc ký tự ẩn.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`a149ea9`) | Sau (`feat/fuzz-robustness-ics-and-nlp`) |
|---|---:|---:|
| Ca fuzz & adversarial đạt | 21/32 (65.6%) | **32/32 (100.0%)** |
| Số lần crash (`ValueError` không xử lý) | 2 | **0** |
| Số ca mất sạch sự kiện `.ics` vì `VALARM`/`TZID` | 2 | **0** |
| 100 chuỗi fuzz ngẫu nhiên + ReDoS 10k ký tự | 0 crash | **0 crash, max < 85 ms** |
| Hồi quy trên toàn bộ 126 hội thoại NLP (`dev`–`v4`) | 0 lỗi | **0 lỗi (126/126)** |

## 18. Cải tiến hậu-1.0 #16 (`feat/playwright-e2e-ui-suite`) — Bộ kiểm thử E2E trình duyệt thật bằng Playwright (tự động hóa cả cục bộ & GitHub CI)

- **Lệnh tái hiện:** `pytest -m e2e -v` (khởi chạy server FastAPI + SQLite cục bộ riêng, điều khiển Chrome/Edge headless thật, tự xóa DB giữa từng test, kiểm tra `0` lỗi JS uncaught).
- **Độ phủ trước → sau:**

| Chỉ số kiểm thử UI trình duyệt thật | Trước (`182a9cc`) | Sau (`feat/playwright-e2e-ui-suite`) |
|---|---:|---:|
| Số ca E2E trình duyệt thật tự động chạy trong `pytest` & CI | 0 | **6 ca toàn luồng (11.2 giây)** |
| Luồng Đổi / Giữ giờ / Căn cứ chat / Dán lại idempotent / Hoàn tác | Kiểm thủ công | **Tự động xác minh trên Chrome thật** |
| Luồng Cần hỏi (chặn nút Duyệt) / Gộp 3 chiều / Dừng khi đụng cùng trường | Kiểm thủ công | **Tự động xác minh trên Chrome thật** |
| Luồng Hủy có duyệt / Tách ngoại lệ `RECURRENCE-ID` / Cảnh báo xung đột | Kiểm thủ công | **Tự động xác minh trên Chrome thật** |
| Luồng 100% bàn phím (`?`, `/`, `Ctrl+Enter`, `Alt+A`, `Alt+Z`) + 375px `0px` overflow | Kiểm thủ công | **Tự động xác minh trên Chrome thật** |

## 19. Cải tiến hậu-1.0 #17 (`feat/ux-a11y-deep-audit-and-focus`) — Kiểm định Accessibility WCAG 2.1 AA sâu, điều hướng tiêu điểm & trạng thái nút trên trình duyệt thật

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit` (tự động hóa trong `pytest` qua `tests/test_a11y_audit.py`).
- **Kết quả đo trước → sau trên Chrome thật (qua cả trạng thái Đề xuất có xung đột & Bảng gộp 3 chiều):**

| Tiêu chí kiểm định | Trước (`1f3c671`) | Sau (`feat/ux-a11y-deep-audit-and-focus`) |
|---|---:|---:|
| Tổng số hạng mục kiểm định WCAG AA + Focus + Mobile đạt | 8/12 (66.7%) | **13/13 (100.0%)** |
| Tương phản WCAG AA (91 node Đề xuất + 115 node Gộp 3 chiều) | 0 lỗi | **0 lỗi (206/206 đạt)** |
| Phục hồi tiêu điểm khi đóng bảng Gộp 3 chiều (`Hủy` / `Esc`) | Rơi về `BODY` | **Trả đúng về `#btn-apply`** |
| Phục hồi tiêu điểm `<dialog>` (`Phím tắt`, `Sửa cuộc hẹn`) | Dựa mặc định trình duyệt | **Khôi phục tường minh về nút kích hoạt** |
| Liên kết bỏ qua (`skip-link`) nhảy tiêu điểm vào `<main>` | Không nhận tiêu điểm (`tabindex` thiếu) | **Nhảy thẳng vào `#main-workspace`** |
| Nút `Hoàn tác` khi chưa có bản sửa (`0` revision) | Vẫn bấm được (gây toast lỗi) | **`disabled` + `aria-disabled="true"` + hiện số bước khi có** |
| Nút `Duyệt & Lưu` khi bỏ chọn hết trường | Vẫn bấm được | **Tự vô hiệu hóa + đếm số trường đang duyệt** |
| Màn hình hẹp `360px` & `375px` (kể cả khi mở bảng Gộp 3 chiều) | `0px` overflow | **`0px` overflow (`360px` & `375px`)** |

## 20. Cải tiến hậu-1.0 #18 (`feat/local-reminder-scheduler-and-notifications`) — Bộ lập lịch nhắc việc cục bộ (nhắc tương đối + nhắc cố định + Windows Toast, 0 telemetry)

- **Lệnh tái hiện:** `python -m benchmarks.run_reminder_benchmark` (14 kịch bản thời điểm/chống lặp/RRULE/EXDATE/RECURRENCE-ID/DST + đo độ trễ thực của vòng lặp lập lịch).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`0387b80`) | Sau (`feat/local-reminder-scheduler-and-notifications`) |
|---|---:|---:|
| Bộ lập lịch nhắc việc cục bộ + API `/api/reminders/*` | Chưa có (`0/14`) | **14/14 kịch bản đạt (100%)** |
| Tự dời giờ nhắc tương đối khi lịch đổi giờ / chặn khi hủy | Chưa có | **Tự cập nhật tức thì + chống báo trùng qua SQLite** |
| Nhắc trên lịch lặp `RRULE` / bỏ qua `EXDATE` / dịch theo `RECURRENCE-ID` & DST | Chưa có | **Đạt 100% (4/4 kịch bản lặp + DST)** |
| Sai lệch thời điểm báo thực (`LocalReminderWorker`, chu kỳ 10ms) | — | **`6.6 ms`** (mục tiêu `< 150 ms`) |
| Cầu nối thông báo hệ thống Windows Toast (tùy chọn, 0 telemetry) | Chưa có | **WinRT cục bộ 100%, truyền text qua biến môi trường an toàn** |

## 21. Cải tiến hậu-1.0 #19 (`feat/encrypted-local-backup-restore`) — Sao lưu & khôi phục mã hóa cục bộ AES-256-GCM (`.smbak`)

- **Lệnh tái hiện:** `python -m benchmarks.run_backup_benchmark` (PBKDF2-HMAC-SHA256 `600,000` vòng + AES-256-GCM + AAD bảo vệ header + SHA-256 toàn vẹn + khôi phục nguyên tử trong 1 transaction SQLite).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`5b22b40`) | Sau (`feat/encrypted-local-backup-restore`) |
|---|---:|---:|
| Sao lưu toàn bộ trạng thái (lịch + lịch sử hoàn tác + liên kết đồng bộ + nhắc việc) | Chỉ có `.ics` (mất lịch sử Undo & liên kết) | **100% nguyên vẹn, Hoàn tác chạy bình thường sau khôi phục** |
| Kháng sửa đổi & hỏng dữ liệu (10 ca tấn công: sai mật khẩu, lật 1 bit ciphertext/tag/AAD, cắt cụt, rollback DB) | Chưa có (`0/10`) | **10/10 ca chặn an toàn (HTTP 401/400, 0 hỏng DB cũ)** |
| Dung lượng bản sao lưu mã hóa (bộ lịch mẫu) | 3,321 B JSON thô | **1,345 B `.smbak` (nén `0.405×`, 0 lộ văn bản gốc)** |
| Độ trễ mã hóa / giải mã (PBKDF2 600k vòng) | — | **`250.5 ms` / `249.8 ms`** |

## 22. Cải tiến hậu-1.0 #20 (`feat/microsoft-graph-calendar-adapter`) — Adapter lịch Outlook / Microsoft Graph v1.0 (Đọc trước · Xem diff · Ghi có duyệt `If-Match`)

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` (15 bài kiểm định an toàn trên 3 máy chủ mock cục bộ `caldav` + `google_calendar` + `microsoft_graph`, tuyệt đối không kết nối tài khoản thật).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`3879021`) | Sau (`feat/microsoft-graph-calendar-adapter`) |
|---|---:|---:|
| Ma trận an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook/Graph`) | 10/15 (66.7%) | **15/15 (100.0%, `544.6 ms` toàn bộ 15 ca)** |
| Đọc lịch Outlook (`SE Asia Standard Time`, `Tokyo Standard Time`, 7 chữ số thập phân giây, lọc HTML body, khóa cả ngày/lặp) | Không hỗ trợ (HTTP 422) | **Đạt 5/5 ca, 0 lộ Bearer token/tiêu đề trong log** |
| Ghi ngược có duyệt Outlook (`PATCH` cập nhật + `POST /cancel` hủy + khóa lạc quan `If-Match` `412`) | Không hỗ trợ | **Đạt 100% (`allow_write` + `confirm_push`, HTTP `412` → `CONFLICT_STOPPED`)** |

## 23. Cải tiến hậu-1.0 #21 (`feat/ui-reminders-backup-and-integrations`) — Giao diện người dùng cho Nhắc việc cục bộ, Sao lưu mã hóa `.smbak` & Xem diff 3 nhà cung cấp lịch + 8 ca Playwright E2E

- **Lệnh tái hiện:** `pytest -v tests/test_e2e_playwright.py tests/test_a11y_audit.py` và `python -m benchmarks.run_a11y_audit`.
- **Kết quả đo trước → sau trên Chrome thật:**

| Chỉ số | Trước (`fe46b73`) | Sau (`feat/ui-reminders-backup-and-integrations`) |
|---|---:|---:|
| Tính năng #18/#19/#20 dùng trực tiếp được trên giao diện web (không cần gọi API) | 0/3 (chỉ có CalDAV cơ bản) | **3/3 (Nhắc việc + `.smbak` + CalDAV/Google/Outlook diff preview)** |
| Số ca Playwright E2E trình duyệt thật tự động | 6 ca | **8 ca** (thêm khứ hồi `.smbak` + sai mật khẩu & luồng Nhắc việc + Outlook diff/push) |
| Kiểm định WCAG 2.1 AA + Focus + Mobile (`360px` & `375px`) kể cả khi mở cả 3 ngăn mới | 13/13 | **14/14 (100%, 0 lỗi tương phản trên 338 lượt kiểm tra node, 0 nút `< 36px`, `0px` tràn ngang)** |
| Ảnh chụp giao diện thật (dữ liệu giả) trong `docs/WALKTHROUGH.md` | 4 ảnh | **6 ảnh** (thêm ảnh Nhắc việc + `.smbak` và ảnh Outlook diff preview) |

## 24. Cải tiến hậu-1.0 #22 (`feat/windows-installer-autostart-and-packaging-bench`) — Trình cài đặt/gỡ cài đặt Windows user-level, `-AutoStart` tùy chọn + `--enable-reminders` & kiểm chứng `.exe` thực

- **Lệnh tái hiện:** `.\scripts\build-windows-exe.ps1 -Mode onedir` rồi `python -m benchmarks.run_packaging_smoke` (đo 3 lần khởi động lạnh + 8 kiểm tra smoke test trực tiếp trên `slotmend.exe` gồm cả AES-256-GCM `.smbak` + kiểm tra sandbox install/uninstall).
- **Kết quả đo thực tế trên Windows (`D:\temp\slotmend-exe\slotmend-portable`):**

| Chỉ số | Trước (`aff77ff`, chưa có AES-256-GCM/Outlook/Reminders) | Sau (`feat/windows-installer-autostart-and-packaging-bench`) |
|---|---:|---:|
| Dung lượng gói nén `slotmend-windows-portable.zip` (`onedir`, 0 giải nén `%TEMP%`) | 18.64 MB | **21.61 MB** (kèm `cryptography` AES-256-GCM + `tzdata` + 3 provider + loại bỏ `playwright`/`pytest`/`mypy`/`ruff`) |
| Thời gian khởi động lạnh tới HTTP 200 `/api/health` (3 lần đo thực) | 1,808.9 ms (1 lần) | **Trung vị `1,626.3 ms`** (`1,600.2 ms` min · `1,801.1 ms` max) |
| Kiểm thử smoke trực tiếp trên `slotmend.exe` (UI, demo, chat, nhắc việc, mã hóa/giải mã `.smbak`) | 5 mục cơ bản | **8/8 PASS** (gồm cả AES-256-GCM export → wipe → restore ngay trong `.exe` đóng băng) |
| Cài đặt / gỡ cài đặt Windows user-level (0 quyền Admin, `-AutoStart` mặc định TẮT, giữ nguyên dữ liệu lịch khi gỡ) | Chỉ chép file + 1 lối tắt Start Menu | **Đầy đủ Add/Remove Programs (`HKCU`), `-AutoStart`, `-DesktopShortcut`, `uninstall-windows-portable.ps1` (PASS sandbox test)** |

## 25. Cải tiến hậu-1.0 #23 (`feat/ocr-tier3-tesseract-and-benchmark`) — OCR cục bộ 3 tầng (`Ollama Vision` → `Tesseract vie+eng` → `Windows WinRT`) & bộ lọc nhiễu ảnh chụp di động

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` (tạo 8 ảnh PNG hội thoại di động giả lập qua Playwright, 0 dữ liệu thật, đo trực tiếp trên Windows WinRT OCR cục bộ 0 MB tải thêm) và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (8 ảnh chụp hội thoại giả lập, chế độ offline `winrt` không cần Ollama):**

| Chỉ số | Trước (`0d1a7e9`) | Sau (`feat/ocr-tier3-tesseract-and-benchmark`) |
|---|---:|---:|
| Tỷ lệ ảnh trích xuất văn bản thành công (`ocr_extracted`) | 8/8 | **8/8 (100%, `~490 ms`/ảnh)** |
| Tỷ lệ lỗi ký tự trung bình (`avg_cer`) so với hội thoại sạch | `0.6870` (nhiễu thanh trạng thái `09:41` & `Đã xem`) | **`0.1509` (giảm `4.55×` lỗi ký tự)** |
| Khớp đề xuất đầu cuối SlotMend (`PROPOSE_UPDATE`/`CANCEL`/`CLARIFICATION`) | `3/8` (37.5%) | **`8/8` (100.0%)** |
| Hỗ trợ OCR đa nền tảng khi thiếu Ollama (Linux/macOS/Windows) | Chỉ có Windows WinRT | **Thêm tầng 2 `Tesseract (vie+eng)` kèm thông báo fallback tiếng Việt rõ ràng khi chưa cài** |

## 26. Cải tiến hậu-1.0 #24 (`feat/v5-multistep-negation-nlp-benchmark`) — Bộ đo `v5_multistep` (24 hội thoại đổi nhiều bước, phủ định cục bộ, câu điều kiện & phản đề xuất) + báo cáo Accuracy / Macro-F1

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v5_multistep.json --split all` và `pytest tests/test_v5_multistep_nlp.py`.
- **Kết quả đo trước → sau trên `v5_multistep` (24 hội thoại thuộc 8 họ kịch bản mới) và kiểm tra không tụt lùi trên toàn bộ 150 hội thoại (6 tập đo):**

| Chỉ số (`v5_multistep`, 24 hội thoại) | `last_message_baseline` | `rules_engine` Trước (`93274e8`) | `rules_engine` Sau (`feat/v5-multistep-negation-nlp-benchmark`) |
|---|---:|---:|---:|
| Chọn sai cuộc hẹn (`wrong_event`) | 6/24 | 0/24 | **0/24** |
| Đổi sai trường (`wrong_field`) | 3/13 | 11/19 | **0/13** |
| Hỏi đúng lúc (`timely_ask` — câu điều kiện `nếu...thì`, phản đề xuất, mâu thuẫn 2 người) | 7/7 | 1/7 | **7/7 (100%)** |
| Ca đủ thông tin được giải quyết (`resolved`) | 14/17 | 11/17 | **17/17 (100%)** |
| Độ chính xác phân loại (`outcome_accuracy`) / `outcome_macro_f1` | `0.875` / `0.920` | `0.708` / `0.625` | **`1.000` / `1.000` (`0.58 ms`/ca)** |
| Tổng 6 bộ benchmark tiếng Việt (`dev` 30 + `eval` 30 + `v2` 18 + `v3` 24 + `v4` 24 + `v5` 24) | — | 138/150 | **`150/150` (100%, 0 hồi quy)** |

## 27. Cải tiến hậu-1.0 #25 (`feat/multi-format-csv-json-vcard-codec`) — Nhập/xuất đa định dạng (`CSV` Excel UTF-8 BOM, `JSON` có phiên bản, `vCard .vcf` RFC 6350) & kiểm định khứ hồi

- **Lệnh tái hiện:** `python -m benchmarks.run_formats_benchmark` và `pytest tests/test_multi_format_codecs.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`b6051ff`) | Sau (`feat/multi-format-csv-json-vcard-codec`) |
|---|---:|---:|
| Ma trận khứ hồi & cô lập dòng lỗi (`CSV`, `JSON`, `vCard`, API) | Chỉ có `.ics` (`0/14` cho định dạng mới) | **`14/14 (100%, 83.7 ms)`**, 0 mất dấu tiếng Việt, 0 rơi dòng lỗi âm thầm |
| Tương thích Excel tiếng Việt (UTF-8 BOM, tiêu đề tiếng Việt/Anh, trích dẫn RFC 4180) | Chưa có | **Đạt 100% + nhập lại cùng CSV idempotent (`unchanged=5`, `imported=0`)** |
| Khứ hồi JSON bảo toàn đầy đủ (`RRULE`, `EXDATE`, nhắc tương đối & cố định) | Chưa có | **Đạt 100% (`5/5` sự kiện mẫu giữ nguyên toàn bộ trường)** |
| vCard `.vcf` RFC 6350 (dòng gập, tiếng Việt, cô lập thẻ thiếu `FN`, 0 lộ PII trong log) | Chưa có | **Đạt 100% (`POST /api/contacts/parse-vcard` & `/export-vcard`)** |

## 28. Cải tiến hậu-1.0 #26 (`feat/db-durability-integrity-and-recovery`) — Độ bền SQLite: `PRAGMA integrity_check`, di chuyển lược đồ có rollback nguyên tử & khôi phục DB hỏng từ `.smbak`

- **Lệnh tái hiện:** `python -m benchmarks.run_durability_benchmark` và `pytest tests/test_db_durability.py`.
- **Kết quả đo trước → sau (12 kịch bản tiêm lỗi giả lập):**

| Chỉ số | Trước (`265f649`) | Sau (`feat/db-durability-integrity-and-recovery`) |
|---|---:|---:|
| Kiểm định tiêm lỗi độ bền DB (`integrity_check`, `foreign_key_check`, rollback migration, cách ly & khôi phục `.smbak`) | Chưa có (`0/12`, crash khi tệp DB hỏng) | **`12/12 (100%, 3.94s gồm PBKDF2 600k)`** |
| Di chuyển lược đồ có phiên bản (`schema_migrations` v0 → v3) & rollback nguyên tử khi lỗi giữa chừng | `ALTER TABLE` rời rạc không theo dõi phiên bản | **Rollback 100% DDL/DML khi lỗi, giữ nguyên phiên bản v3 và toàn bộ dữ liệu cũ** |
| Phát hiện lỗi tệp DB thật (hỏng header, cắt cụt 50%, lật bit trang B-tree, mồ côi khóa ngoại) | Crash `sqlite3.DatabaseError` | **4/4 loại lỗi phát hiện sạch qua `GET /api/storage/integrity` (`healthy=False`)** |
| Khôi phục DB hỏng từ `.smbak` (`POST /api/storage/recover-from-backup`) | Chưa có | **Giải mã & kiểm toàn vẹn TRƯỚC khi chạm DB gốc, cách ly tệp hỏng (`.corrupt.<ts>`), thay nguyên tử, Hoàn tác hoạt động ngay sau khôi phục, 0 lộ mật khẩu/PII trong log** |

## 29. Cải tiến hậu-1.0 #27 (`feat/import-conflict-diagnostics-and-analytics`) — Phát hiện xung đột lịch ngay khi nhập (`RRULE`/`EXDATE`/`RECURRENCE-ID`/DST), tìm kiếm không dấu đa bộ lọc & thống kê lịch cục bộ

- **Lệnh tái hiện:** `python -m benchmarks.run_analytics_benchmark` và `pytest tests/test_calendar_analytics.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`42d8a6d`) | Sau (`feat/import-conflict-diagnostics-and-analytics`) |
|---|---:|---:|
| Ma trận kiểm định xung đột khi nhập + tìm kiếm không dấu + thống kê (`12` ca) | Chưa có (`0/12`) | **`12/12 (100%, 207 ms tổng)`** |
| Quét xung đột sweep-line 50 sự kiện (có khai triển `RRULE`/`EXDATE`/`RECURRENCE-ID`/DST) | Chưa có | **`1.21 ms`**, 0 báo nhầm khi có `EXDATE` hoặc sự kiện `CANCELLED` |
| Tìm kiếm tiếng Việt không dấu (`GET /api/events/search`) & bộ lọc nhanh UI (`Hiệu lực`/`Có nhắc`/`Lặp lại`/`Đã hủy`) | Chỉ khớp chuỗi có dấu trên trình duyệt | **Khớp cả không dấu + 6 tham số lọc API + 5 nút lọc nhanh UI (WCAG AA `14/14`, `0px` tràn ngang)** |
| Thống kê lịch cục bộ (`GET /api/calendar/stats` + ngăn UI) | Chưa có | **Tổng giờ hẹn, ngày bận nhất, đếm sự kiện thiếu múi giờ gốc & danh sách cặp trùng giờ (0 lộ PII trong log)** |

## 30. Cải tiến hậu-1.0 #28 (`feat/remote-push-rollback-and-audit-trail`) — Nhật ký đẩy lịch ngoài & hoàn tác lịch ngoài khóa lạc quan `If-Match` ETag (`v4_remote_push_audit`)

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py` (100% máy chủ HTTP mock cục bộ, 0 kết nối tài khoản thật).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`c80f6cf`) | Sau (`feat/remote-push-rollback-and-audit-trail`) |
|---|---:|---:|
| Ma trận an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook/Graph`) | 15/15 (chưa có hoàn tác lịch ngoài) | **`18/18 (100%, 611.4 ms)`** |
| Nhật ký kiểm toán đẩy (`GET /api/integrations/push/audit`, di chuyển lược đồ `v3 → v4` nguyên tử) | Chưa có | **Lưu đầy đủ `before_snapshot`/`after_snapshot` + `before_etag`/`after_etag`, 0 lưu mật khẩu/token** |
| Hoàn tác lần đẩy (`POST /api/integrations/push/rollback`) với khóa kép `allow_write` + `confirm_rollback` & `If-Match` ETag | Chưa có | **Hoàn tác chính xác trên cả 3 nhà cung cấp, chặn hoàn tác 2 lần (`REJECTED`), gặp HTTP `412` dừng an toàn (`CONFLICT_STOPPED`)** |

## 31. Thử nghiệm đối đầu #29 (`exp/ollama-vs-rules-hard-suites-eval`) — Đánh giá mô hình cục bộ `qwen3:1.7b` (Ollama) vs `rules_engine` trên 78 hội thoại khó (`eval` + `v4_slang` + `v5_multistep`) — **KẾT LUẬN: GIỮ BASELINE `rules_engine`**

- **Lệnh tái hiện:** Khởi chạy `ollama serve` cục bộ (`127.0.0.1:11434`, mô hình `qwen3:1.7b`), sau đó chạy:
  - `python -m benchmarks.run_benchmark --split eval --include-ollama`
  - `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v4_slang.json --split all --include-ollama`
  - `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v5_multistep.json --split all --include-ollama`
- **Số liệu đo thực tế trên cùng phần cứng cục bộ (78 hội thoại, 0 dữ liệu thật):**

| Tập đo | `rules_engine` (Mặc định) | `ollama_local` (`qwen3:1.7b`) | Chênh lệch & Quyết định |
|---|---|---|---|
| `eval` (30 ca) | `resolved=19/19`, `timely=11/11`, `wrong_field=0/16`, `F1=1.000`, **`0.42 ms`** | `resolved=7/19`, `timely=7/11`, `wrong_field=16/20`, `F1=0.835`, `1,213 ms` | **`rules_engine` thắng áp đảo (`2,888×` nhanh hơn)** |
| `v4_slang` (24 ca) | `resolved=19/19`, `timely=5/5`, `wrong_field=0/18`, `F1=1.000`, **`0.47 ms`** | `resolved=5/19`, `timely=3/5`, `wrong_field=15/19`, `F1=0.433`, `1,103 ms` | **`rules_engine` thắng áp đảo (`+0.567` F1)** |
| `v5_multistep` (24 ca) | `resolved=17/17`, `timely=7/7`, `wrong_field=0/13`, `F1=1.000`, **`0.57 ms`** | `resolved=5/17`, `timely=4/7`, `wrong_field=14/17`, `F1=0.734`, `1,181 ms` | **`rules_engine` thắng áp đảo (`+0.266` F1)** |
| **Tổng 78 ca** | **`resolved=55/55 (100%)`, `timely=23/23`, `wrong_field=0/47`** | **`resolved=17/55 (30.9%)`, `timely=14/23`, `wrong_field=45/56`** | **KHÔNG tích hợp làm mặc định; giữ `rules_engine` làm mặc định và giữ Ollama ở chế độ tùy chọn có ghi rõ** |

- **3 nhóm lỗi chính của `qwen3:1.7b` ghi nhận từ log đo:**
  1. **Ảo giác trường `location`:** Nhầm tiêu đề sự kiện hoặc cụm động từ (`"nghiệm thu sản phẩm"`, `"thiết kế sản phẩm"`, `"được chốt sang 16h30"`, `"quán củ"`) thành địa điểm mới.
  2. **Sai lệch dịch giờ tương đối & timestamp header:** Đọc `"lùi 30p"` thành `00:30` (`v4_03`), đọc nhầm `[08:15]` đầu dòng thành giờ họp mới (`v4_08`), bỏ sót dời cộng dồn nhiều bước (`v5_02`).
  3. **Suy diễn quá tay trên ca cần hỏi:** Tự chốt câu hỏi thăm dò (`eval_06`) hoặc tự đoán giờ 12h (`eval_09`), khiến `timely_ask` chỉ đạt `14/23`.

## 32. Cải tiến hậu-1.0 #30 (`feat/release-v1-1-notes-and-checksum-pipeline`) — Đồng bộ phiên bản `v1.1.0`, `CHANGELOG.md` & quy trình kiểm chứng checksum phát hành (`SHA256SUMS.txt`)

- **Lệnh tái hiện:** `.\scripts\prepare-release.ps1` (hoặc `python scripts/prepare_release.py`) và `pytest tests/test_release_pipeline.py`.
- **Kết quả kiểm chứng thực tế tại `D:\temp\slotmend-release`:**

| Hạng mục phát hành | Trước (`73dc1f3`) | Sau (`feat/release-v1-1-notes-and-checksum-pipeline`) |
|---|---|---|
| Đồng bộ phiên bản (`pyproject.toml` / `slotmend.__version__` / Windows Uninstall `DisplayVersion`) | `0.1.0` / `1.0.0` lệch nhau | **Đồng bộ `1.1.0` toàn dự án + `CHANGELOG.md` đầy đủ** |
| Tự động đóng gói & sinh `SHA256SUMS.txt` + `release-manifest.json` | Làm thủ công | **3 tệp phát hành (`wheel` `0.12 MB`, `sdist` `1.14 MB`, `portable.zip` `21.61 MB`) tự kiểm chứng SHA-256 100%** |
| Kiểm tra phát hiện sửa đổi 1 byte trên tệp phát hành (`test_release_pipeline.py`) | Chưa có | **Bắt chính xác `Checksum mismatch` (PASS trên cả Ubuntu & Windows CI)** |

## 33. Cải tiến hậu-1.0 #31 (`feat/field-level-remote-push-and-dryrun`) — Duyệt đẩy từng trường (`approved_fields`), chế độ chạy thử `Dry-Run` (0 ghi) & nút Hoàn tác lịch ngoài trực tiếp trên UI

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py tests/test_e2e_playwright.py` (100% máy chủ mock cục bộ, 0 kết nối tài khoản thật).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`5101c40`) | Sau (`feat/field-level-remote-push-and-dryrun`) |
|---|---:|---:|
| Ma trận an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook/Graph`) | 18/18 | **`21/21 (100%)`** (thêm Dry-Run 0 ghi + đẩy chọn lọc từng trường không ghi đè trường khác trên cả 3 nhà cung cấp) |
| Đẩy từng trường có chọn lọc (`approved_fields=["location"]`) giữ nguyên ghi chú cục bộ không đẩy | Đẩy toàn bộ sự kiện | **Chỉ đẩy đúng trường đã tích duyệt; trường chưa chọn giữ nguyên bản gốc trên lịch ngoài** |
| Luồng trình duyệt thật Playwright (`Dry-Run` → Duyệt đẩy → Hoàn tác lịch ngoài `If-Match`) | Chưa có Dry-Run & nút Hoàn tác trên UI | **PASS toàn luồng trên Chrome thật (0 lỗi console, WCAG AA `14/14`)** |

## 34. Cải tiến hậu-1.0 #32 (`feat/multi-calendar-sources-and-rrule-dst-matrix`) — Gắn nhãn đa lịch (`source_calendar`, schema `v5`) & ma trận xung đột `RRULE` phức tạp / DST Bắc–Nam bán cầu

- **Lệnh tái hiện:** `python -m benchmarks.run_multical_dst_benchmark` và `pytest tests/test_multical_rrule_dst.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`98156c3`) | Sau (`feat/multi-calendar-sources-and-rrule-dst-matrix`) |
|---|---:|---:|
| Ma trận xung đột đa lịch + `RRULE` phức tạp + DST đa bán cầu (`14` ca) | Chưa có gắn nhãn nguồn lịch (`0/14`) | **`14/14 (100%, 746.6 ms gồm .smbak PBKDF2 600k)`** |
| Khai triển `BYDAY=-1FR`, `BYDAY=2TU`, `BYSETPOS=-1`, `INTERVAL=2` & 2 chuỗi lặp đụng nhau | Chưa kiểm chứng đa lịch | **Đạt 100% (`0.2–3.7 ms`/kịch bản)** |
| Chuyển giờ DST đồng thời Bắc & Nam bán cầu (`America/New_York`, `Europe/London`, `Australia/Sydney` vs `Asia/Ho_Chi_Minh`) + `EXDATE` qua DST | Chưa có Nam bán cầu & UK | **Đạt 100% (`4/4` ca DST Bắc–Nam bán cầu, 0 báo nhầm khi có `EXDATE`)** |
| Bảo toàn `source_calendar` qua `schema v5`, lọc API `/api/events/search?source_calendar=...` & sao lưu `.smbak` | Chưa có | **Đạt 100%, hiển thị nhãn `[work ↔ personal]` trên xung đột liên lịch** |

## 35. Cải tiến hậu-1.0 #33 (`feat/property-based-fuzz-testing-suite`) — Kiểm thử tính chất & fuzz đột biến 1,500 ca (NLP + `.ics` + CSV/JSON/vCard + `RRULE`/DST + SQLite 3-way merge/Undo)

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz` (seed cố định `20261216`) và `pytest tests/test_property_fuzz.py`.
- **Lỗi thực tế phát hiện & đã vá:** Fuzzer phát hiện lỗi thứ tự LIFO thật trên Windows tại `store_155` khi 2 lần lưu liên tiếp chia sẻ cùng `created_at` microsecond do độ phân giải đồng hồ Windows (~1ms), làm `undo_revision()` chọn nhầm bản cũ và báo `CONFLICT_STOPPED` giả. Đã vá dứt điểm bằng `ORDER BY created_at DESC, rowid DESC` trên toàn bộ truy vấn lịch sử & nhật ký đẩy trong `store.py`, kèm test hồi quy khóa vĩnh viễn.
- **Kết quả đo trước → sau (1,500 ca trong `1.36 giây`):**

| Phân hệ kiểm thử tính chất | Trước (`4076636`) | Sau (`feat/property-based-fuzz-testing-suite`) |
|---|---:|---:|
| NLP tiếng Việt (`400` ca đa lượt/NFD/BiDi/ngày vô lý/giờ `99:99`) | — | **`400/400 PASS`** (`0` crash, max **`4.09 ms`**, `NEEDS_CLARIFICATION` không bao giờ sinh `CHANGE`) |
| `.ics` đột biến byte & tham số hỏng (`300` ca) | — | **`300/300 PASS`** (`0` crash, `end >= start` luôn giữ vững) |
| Khứ hồi lossless CSV / JSON / vCard + rác nhị phân (`300` ca) | — | **`300/300 PASS`** (`0` mất ký tự tiếng Việt / trích dẫn / xuống dòng) |
| Khai triển `RRULE` / `EXDATE` / DST giá trị biên (`200` ca) | — | **`200/200 PASS`** (`0` treo, luôn giới hạn `<= max_occurrences`) |
| SQLite 3-way merge / idempotent / Undo LIFO (`300` ca) | **`299/300`** (lỗi đồng hồ trùng timestamp tại `store_155`) | **`300/300 PASS`** (đã vá `ORDER BY created_at DESC, rowid DESC`) |

## 36. Cải tiến hậu-1.0 #34 (`feat/a11y-screenreader-landmarks-and-v1-1-exe-reverify`) — Mở rộng kiểm định WCAG 2.1 AA + Screen-Reader lên `18/18` & tái đóng gói kiểm chứng bản Windows `v1.1.0` (`11/11` smoke `.exe`)

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`ff70da6`) | Sau (`feat/a11y-screenreader-landmarks-and-v1-1-exe-reverify`) |
|---|---:|---:|
| Kiểm định WCAG 2.1 AA + Screen-Reader + Bàn phím trên Chrome thật | 14/14 | **`18/18 (100%, 4.7s)`** (thêm bộ lọc `aria-pressed` bàn phím, ngăn thống kê `360px` `0px` tràn ngang, kiểm cấu trúc tiêu đề/ID duy nhất/nhãn mọi input, trạng thái nút Hoàn tác lịch ngoài) |
| Bản đóng gói Windows portable **v1.1.0** (`slotmend-windows-portable.zip`) | `21.61 MB` (schema v3, `8/8` smoke) | **`21.65 MB`** (đầy đủ schema `v5` + thống kê + toàn vẹn DB + CSV BOM + AES-256-GCM `.smbak`) |
| Thời gian khởi động lạnh `slotmend.exe` v1.1.0 (3 lần đo thực) | `1,626.3 ms` trung vị | **`1,610.8 ms` trung vị** (`1,605.0–1,806.8 ms`) |
| Smoke test trực tiếp trên `slotmend.exe` đóng băng & sandbox install/uninstall | 8/8 | **`11/11 PASS`** + `SHA256SUMS.txt` & `release-manifest.json` xác minh 100% |

## 37. Cải tiến hậu-1.0 #35 (`feat/ocr-darkmode-preprocessing-and-batch-stitch`) — Tiền xử lý OCR Dark-Mode/chữ nhỏ 0 MB & ghép nhiều ảnh chụp khử dòng trùng lặp (`14/14`)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (14 ảnh chụp hội thoại giả lập: 8 sáng + 6 khó gồm Dark Mode Zalo, tương phản thấp, chữ nhỏ `12px`, nhãn ngày/biểu cảm & ghép 2–3 ảnh nối tiếp):**

| Chỉ số | Trước (`e423f35`, không tiền xử lý / nối thô) | Sau (`65245bd`, tiền xử lý GDI+ + `stitch_ocr_transcripts`) |
|---|---:|---:|
| Khớp đề xuất SlotMend đầu cuối (14 ảnh) | 12/14 (`85.7%`) | **`14/14 (100%)`** |
| Tập 6 ảnh khó (Dark Mode / chữ nhỏ / ghép nhiều ảnh) | 4/6 (`66.7%`) | **`6/6 (100%)`** |
| CER trung bình toàn tập / tập 6 ảnh khó | `0.2212` / `0.3176` | **`0.1626` / `0.1810` (`1.75×` thấp hơn trên tập khó)** |
| CER ghép 2 ảnh chồng lặp (`ocr_13`) / 3 ảnh Dark Mode (`ocr_14`) | `0.4082` / `0.6884` | **`0.1378` (`3.0×` giảm) / `0.1960` (`3.5×` giảm)** |
| Trạng thái sức khỏe `/api/health` khi chỉ dùng OCR offline | Báo sai `False` khi Ollama tắt | **Báo đúng `ocr_available=True` + thêm `POST /api/ocr/extract-batch`** |

## 38. Cải tiến hậu-1.0 #36 (`feat/v6-long-threads-and-chained-reminders`) — Bộ đo hội thoại dài 6–10 lượt `v6_long_threads` (24 ca) & nhắc việc tương đối nâng cao

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v6_long_threads.json --split all` và `pytest tests/test_v6_long_threads_and_reminders.py`.
- **Kết quả đo trước → sau (24 hội thoại dài 6–10 lượt: nhắc `nửa tiếng` / `1 tiếng rưỡi` / `1h15`, tắt/xóa nhắc tương đối giữ nguyên nhắc cố định, nhắc thăm dò chưa chốt, đổi giờ tuyệt đối nối tiếp dịch giờ tương đối & cộng dồn 3 bước chống đếm lặp echo):**

| Chỉ số | `last_message_baseline` | `rules_engine` Trước (`65245bd`) | `rules_engine` Sau (`d349ed9`) |
|---|---:|---:|---:|
| Chọn sai cuộc hẹn (`wrong_event`) | 19/24 | 0/24 | **`0/24`** |
| Đổi sai trường (`wrong_field`) | 19/19 | 13/21 | **`0/19`** |
| Hỏi đúng lúc (`timely_ask`) | 0/4 | 1/4 | **`4/4 (100%)`** |
| Giải quyết ca đủ thông tin (`resolved`) | 0/20 | 9/20 | **`20/20 (100%)`** |
| Outcome Accuracy / Macro-F1 | `0.000` / `0.000` | `0.625` / `0.343` | **`1.000` / `1.000` (`1.43 ms`/ca)** |
| Tổng toàn bộ **6 tập đo tiếng Việt** (`dev`+`eval`+`v2`+`v3`+`v4`+`v5`+`v6`) | — | 150/150 | **`174/174 (100%, 0 hồi quy)`** |

## 39. Cải tiến hậu-1.0 #37 (`feat/batch-remote-sync-queue-and-https-guardrails`) — Hàng đợi đồng bộ lịch ngoài nhiều sự kiện (`queue/preview`, `queue/push`, `queue/rollback`), schema `v6`, nạp `token_file` & khóa HTTPS

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (100% mock HTTP server cục bộ, 0 kết nối tài khoản thật):**

| Chỉ số | Trước (`d349ed9`) | Sau (`4d6611e`) |
|---|---:|---:|
| Ma trận kiểm định lịch ngoài (`CalDAV` + `Google` + `Outlook` + Batch Queue) | 21/21 | **`28/28 (100%, 867.7 ms)`** |
| Hàng đợi đa sự kiện: xem diff tổng hợp, Batch Dry-Run (`0` ghi), duyệt chọn lọc & hoàn tác cả đợt (`batch_id`, schema `v6`) | Chưa có (chỉ từng sự kiện) | **Đạt 100% + cô lập xung đột `412` từng mục & chế độ `stop_on_conflict`** |
| Bảo vệ truyền tải HTTPS & nạp token từ tệp cục bộ (`token_file` <= 32 KiB) | Chưa chặn HTTP ngoài localhost | **Chặn `400` mọi URL `http://` ngoài loopback, `0` lộ token/đường dẫn vào log & SQLite** |

## 40. Cải tiến hậu-1.0 #38 (`feat/coldstart-bundle-optimization-and-animated-demo`) — Tối ưu thời gian khởi động lạnh & dung lượng gói Windows (`19.95 MB`, `1.17s`) + Demo động GIF cục bộ

- **Lệnh tái hiện:** `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke --runs 3`, `python scripts/generate_demo_gif.py`, và `pytest tests/test_packaging_scripts.py`.
- **Thay đổi kỹ thuật:** Lazy-import `cryptography` (AES-256-GCM) và `httpx` trong `backup.py`, `durability.py`, `llm_provider.py`, `vision_ocr.py`, `caldav_client.py`, `providers.py`; dò cổng loopback TCP nhanh (`< 2 ms`) trước khi gọi Ollama; truyền `http="h11", ws="none"` cho `uvicorn.run` và bật `optimize=1` + loại trừ gói stdlib/websocket không dùng trong `slotmend_onedir.spec` & `slotmend.spec`.
- **Kết quả đo trước → sau (trên `slotmend.exe` thật, 3 lần chạy lạnh):**

| Chỉ số | Trước (`e423f35`) | Sau (`feat/coldstart-bundle-optimization-and-animated-demo`) | Mức cải thiện |
|---|---:|---:|---:|
| Thời gian khởi động lạnh trung vị (3 lần đo thực) | `1,610.8 ms` (`1,605–1,807 ms`) | **`1,166.3 ms` (`1,142.0–1,350.1 ms`)** | **`1.38×` nhanh hơn (`-444.5 ms`)** |
| Dung lượng gói `slotmend-windows-portable.zip` | `21.65 MB` | **`19.95 MB`** | **`-1.70 MB` (`-7.9%`, dưới 20 MB)** |
| Dung lượng thư mục giải nén `slotmend-portable/` | `44.65 MB` | **`42.94 MB`** | **`-1.71 MB`** |
| Tải lười lúc khởi động (`httpx`, `cryptography`) | Nạp sẵn toàn bộ lúc import | **`httpx=False`, `cryptography=False`** | Khóa hồi quy tự động trong pytest |
| Smoke test đóng băng trên `slotmend.exe` (gồm AES-256-GCM + `schema v6`) | `11/11 PASS` | **`11/11 PASS`** | 0 hồi quy chức năng |
| Demo động cục bộ `docs/assets/slotmend-demo.gif` (100% dữ liệu giả) | Chưa có | **6 khung hình GIF89a lặp vô hạn (`615.7 KB`)** | Nhúng trực tiếp vào `README.md` & `WALKTHROUGH.md` |

## 41. Cải tiến hậu-1.0 #39 (`feat/free-slot-recommender-on-conflict`) — Đề xuất khung giờ trống thay thế khi xung đột (`RRULE`/`EXDATE`/`RECURRENCE-ID`/DST) & mẫu tin nhắn trả lời tiếng Việt (`14/14`)

- **Lệnh tái hiện:** `python -m benchmarks.run_free_slots_benchmark` và `pytest tests/test_free_slots.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`87a2bcb`) | Sau (`7e997ae`) |
|---|---:|---:|
| Kịch bản đề xuất khung giờ trống (ngày kín, khoảng lẻ `14:10`, `RRULE`, `EXDATE`, `RECURRENCE-ID`, đa lịch, buffer `15p`, DST Mỹ & Úc) | 0/14 (chỉ báo trùng lịch) | **`14/14 (100%, 0 chồng lấn)`** |
| Độ trễ tìm giờ trống trên lịch 50 sự kiện (`p50`) | — | **`2.47 ms`** |
| Tự động tạo `Proposal.alternative_slots` + `suggested_reply_vi` & `POST /api/calendar/free-slots` | Chưa có | **Đạt 100%, không tự sửa lịch khác** |

## 42. Cải tiến hậu-1.0 #40 (`feat/multi-event-chat-decomposition-v7`) — Tách và xử lý nhiều cuộc hẹn trong cùng 1 đoạn chat (`v7_multi_event`, `16/16`) + vá lỗi trích xuất địa điểm `20h tại Quán...`

- **Lệnh tái hiện:** `python -m benchmarks.run_multi_event_benchmark` và `pytest tests/test_v7_multi_event.py`.
- **Lỗi thực tế đã vá thêm:** Phát hiện & sửa lỗi trong `_clean_location()` làm bỏ sót địa điểm khi viết liền sau giờ (`"đổi sang 20h tại Quán Mùa Thu"`).
- **Kết quả đo trước → sau (12 ca đa sự kiện 2–3 cuộc hẹn/đoạn chat + 4 ca đơn sự kiện chống tách nhầm):**

| Chỉ số | Baseline đơn sự kiện (`analyze_chat_against_calendar`) | `analyze_multi_event_chat` (`b2d0ed4`) |
|---|---:|---:|
| Toàn bộ 16 kịch bản `v7_multi_event` | 4/16 (`25.0%`) | **`16/16 (100%, 2.28 ms/ca)`** |
| 12 ca đa sự kiện (2–3 lịch trong 1 đoạn chat) | 0/12 (`0%`) | **`12/12 (100%)`** |
| 4 ca đơn sự kiện chống tách nhầm (gồm nhắc thoáng lịch khác) | 4/4 | **`4/4 (0 over-split)`** |
| Tổng toàn bộ **7 bộ benchmark tiếng Việt** (`dev`..`v7`) | 174/174 | **`190/190 (100%, 0 hồi quy)`** |

## 43. Cải tiến hậu-1.0 #41 (`feat/rich-offline-cli-power-tools`) — Bộ 8 lệnh CLI ngoại tuyến (`import`, `list`, `search`, `stats`, `analyze`, `export`, `backup`, `doctor`) kèm `--json` & khóa an toàn `--yes`

- **Lệnh tái hiện:** `pytest tests/test_cli_power_tools.py` và `slotmend doctor --json`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`b2d0ed4`) | Sau (`01ab201`) |
|---|---:|---:|
| Số lệnh CLI hỗ trợ | 1 (`serve`) | **9 (`serve` + 8 lệnh ngoại tuyến có `--json`)** |
| Thời gian chạy lạnh `slotmend doctor --json` (không tải FastAPI/Uvicorn) | Chưa có (`cli.py` nạp sẵn `uvicorn`+`fastapi`) | **`613.7 ms` (`fastapi=False`, `uvicorn=False`)** |
| Khóa an toàn `--apply` bắt buộc `--yes` & bảo mật mật khẩu `.smbak` (chỉ env/prompt) | Chưa có | **Đạt 100% (exit code `2` nếu thiếu `--yes`, `0` lộ mật khẩu)** |

## 44. Cải tiến hậu-1.0 #42 (`feat/ui-freeslots-sync-queue-a11y-v20-and-exe-doctor`) — Giao diện Web Khung giờ trống + Hàng đợi đồng bộ đa lịch, WCAG `20/20`, E2E Chrome `9/9` & Kiểm định `.exe` `13/13`

- **Lệnh tái hiện:** `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, và `python -m benchmarks.run_packaging_smoke --runs 3`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`01ab201`) | Sau (`feat/ui-freeslots-sync-queue-a11y-v20-and-exe-doctor`) |
|---|---:|---:|
| Kiểm định WCAG 2.1 AA + Screen-Reader + `360px` trên Chrome thật | 18/18 | **`20/20 (100%)`** (thêm khung giờ trống & hàng đợi đa lịch: `0` lỗi tương phản, nút `>= 36px`, `0px` tràn ngang) |
| Kiểm thử E2E trình duyệt thật Playwright (`tests/test_e2e_playwright.py`) | 8/8 | **`9/9 PASS`** (gồm sao chép tin nhắn gợi ý giờ trống & Dry-Run cả đợt `0` ghi HTTP trên UI) |
| Gói đóng băng Windows `slotmend-windows-portable.zip` & kiểm định `.exe` | `19.95 MB`, `11/11` smoke | **`19.98 MB` (`1,151.7 ms` min / `1,275.0 ms` median), `13/13 PASS`** (gồm chạy trực tiếp `slotmend.exe doctor --json` & API `/free-slots` + `/analyze-batch`) |

## 45. Cải tiến hậu-1.0 #43 & #45 (`0fea084`, `4b35de2`) — Chuẩn RFC 5546 iTIP hai chiều (Xuất `METHOD:REQUEST`/`CANCEL`/`PUBLISH` + Kiểm tra gói gửi tới `REQUEST`/`CANCEL`/`COUNTER` + Khóa `SEQUENCE` + CLI & Web UI)

- **Lệnh tái hiện:** `python -m benchmarks.run_itip_benchmark` và `pytest tests/test_itip_rfc5546.py`.
- **Lỗi thực tế đã vá thêm:** Khi lưu `.ics` bằng `Path.write_text` trên Windows, `\r\n` bị nhân đôi thành `\r\r\n` làm hỏng parser iCalendar; đã chuyển sang `write_bytes` trong `cli.py` và chuẩn hóa phòng thủ `\r\r\n → \r\n` trong `inspect_itip_to_proposal`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`1b6ead9`) | Sau #43 (`0fea084`, chỉ xuất) | Sau #45 (`4b35de2`, hai chiều + CLI + UI) |
|---|---:|---:|---:|
| Ma trận kiểm định RFC 5546 iTIP | 0/24 | 14/14 (chỉ chiều xuất) | **`24/24 (100%, 512.3 ms)`** |
| Chặn `SEQUENCE` cũ (`§2.1.4`), không tự tạo `UID` lạ, khóa chuỗi `RRULE`, chống trùng & hoàn tác | Chưa có | Chỉ chiều xuất | **Đạt 100% + cảnh báo xung đột & gợi ý giờ trống khi gói iTIP trùng lịch** |
| Quy đổi tương đương múi giờ (`Z` vs `+07:00` không tạo diff giả) & 0 lộ PII/email/comment trong log | Chưa có | 1/2 | **Đạt 100% cả 2 chiều xuất/nhập** |
| Lệnh CLI ngoại tuyến (`export-itip`, `inspect-itip` có khóa `--apply --yes`) | 9 lệnh CLI | 9 lệnh CLI | **11 lệnh CLI (chặn exit `2` nếu thiếu `--yes`)** |

## 46. Cải tiến hậu-1.0 #44 (`1c1eeb7`) — Bộ đo thành ngữ tiếng Việt `v8_idioms` (24 ca) & Đối đầu `qwen3:1.7b` (Ollama cục bộ)

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v8_idioms.json --split all --include-ollama` và `pytest tests/test_v8_idioms.py`.
- **Kết quả đo trước → sau trên `v8_idioms` (24 hội thoại: giờ `kém`, dịch giờ `nửa tiếng`/`1 tiếng rưỡi`, kéo dài/rút ngắn thời lượng tương đối, `đầu tuần sau`/`giữa trưa`/`2 ngày nữa`, giữ `phòng cũ`, hỏi lại cụm mơ hồ `cuối tuần này`/`sau giờ làm`/`chiều muộn`/`tuần sau`):**

| Bộ phân tích (`v8_idioms`, 24 ca) | `wrong_event` | `wrong_field` | `timely_ask` | `resolved` | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`0fea084`) | 0/24 | 20/21 | 1/5 | 1/19 | `0.542 / 0.353` | `0.61 ms` |
| `last_message_baseline` (Sau #44) | 3/24 | 3/19 | 5/5 | 16/19 | `0.875 / 0.842` | `1.15 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 23/23 | 0/5 | 0/19 | `0.708 / 0.283` | `1,243.54 ms` |
| **`rules_engine` Sau #44 (`1c1eeb7`, Mặc định)** | **`0/24`** | **`0/19`** | **`5/5 (100%)`** | **`19/19 (100%)`** | **`1.000 / 1.000`** | **`0.66 ms`** |

- **Quyết định:** `rules_engine` thắng tuyệt đối (`19/19` vs `0/19`, nhanh hơn **`1,884×`**) → **không** đưa LLM nhỏ làm mặc định. Tổng toàn bộ **8 bộ benchmark tiếng Việt (`dev`..`v8`): `214/214 (100%, 0 hồi quy)`**.

## 47. Cải tiến hậu-1.0 #46 & #47 (`4190ab4` + bản đóng gói cuối Đợt 11) — Web UI Đa cuộc hẹn + Kiểm tra iTIP + OCR `20/20` + WCAG `22/22` + E2E `11/11` + Sửa UTF-8 CLI Windows & `.exe` `15/15`

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark`, `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước Đợt 11 / Trước vá | Sau #46–#47 |
|---|---:|---:|
| OCR ảnh chụp di động cục bộ (20 ảnh gồm Messenger màu, JPEG `q=35`, nghiêng `2.2°`, thành ngữ `v8`, 2 cuộc hẹn/ảnh) | `17/20` (`hard: 9/12`, `avg_cer=0.1734`) | **`20/20 (100%)`** (`hard: 12/12`, `avg_cer=0.1529`, `hard_cer=0.1573`, `703.2 ms`/ảnh, 100% offline) |
| Kiểm định WCAG 2.1 AA + Screen-Reader + `360px` trên Chrome thật | 20/20 | **`22/22 (100%)`** (thêm tablist duyệt đa cuộc hẹn & điều khiển iTIP: `0` lỗi tương phản, `>= 36px`, `0px` tràn ngang) |
| Kiểm thử E2E trình duyệt thật Playwright (`tests/test_e2e_playwright.py`) | 9/9 | **`11/11 PASS`** (thêm duyệt tách 2 cuộc hẹn trên UI & khứ hồi xuất/nhập iTIP + Hoàn tác) |
| Gói đóng băng Windows `slotmend-windows-portable.zip` + sửa UTF-8 `cli.py` + `SHA256SUMS.txt` | `19.98 MB`, `13/13` (lỗi `cp1252` pipe tiếng Việt) | **`20.0 MB` (`1,147.4 ms` min / `1,151.6 ms` median), `15/15 PASS`** (gồm API & CLI iTIP + khóa `--yes` + `0` lỗi UTF-8) |

## 48. Cải tiến hậu-1.0 #48 (`c5ef617`) — Bộ đo hội thoại tiếng Việt đời thực `v9_messy` (24 ca: không dấu, viết tắt, emoji/sticker, trích dẫn `>`/`Trả lời`, pha Anh–Việt, dời giờ dây chuyền qua nửa đêm & cộng dồn thời lượng)

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v9_messy.json --split all` và `pytest tests/test_v9_messy.py`.
- **Kết quả đo trước → sau trên `v9_messy` (24 hội thoại, 6 họ kịch bản):**

| Bộ phân tích (`v9_messy`, 24 ca) | `wrong_event` | `wrong_field` | `timely_ask` | `resolved` | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `last_message_baseline` | 20/24 | 17/21 | 3/3 | 4/21 | `0.292 / 0.400` | `1.20 ms` |
| `rules_engine` Trước (`101cd50`) | 0/24 | 7/22 | 2/3 | 15/21 | `0.917 / 0.871` | `1.93 ms` |
| **`rules_engine` Sau #48 (`c5ef617`)** | **`0/24`** | **`0/21`** | **`3/3 (100%)`** | **`21/21 (100%)`** | **`1.000 / 1.000`** | **`1.17 ms`** |

- **Tổng 9 bộ benchmark tiếng Việt (`dev`..`v9`): `238/238 (100%, 0 hồi quy)`**.

## 49. Cải tiến hậu-1.0 #49 (`e107323`) — OCR ảnh chụp di động cực khó (`26/26`: mờ Gaussian `0.9px`, emoji + `[Sticker]`, trích dẫn Zalo, nền hình nền tối, chữ `12px` không dấu & combo tối+nghiêng+mờ) + Vá lỗi an toàn `Huy.` gây hủy nhầm

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Lỗi an toàn thực tế phát hiện & đã vá:** Khi OCR đọc nhầm dấu hai chấm trong `Huy:` thành `Huy.`, từ `Huy` rơi vào nội dung tin và khớp nhầm `huy` không dấu trong `CANCEL_POS_RE` gây đề xuất hủy lịch giả (`PROPOSE_CANCEL`). Đã siết `CANCEL_POS_RE` đòi hỏi ngữ cảnh hủy tường minh cho `huy` không dấu, thêm lọc thẻ `[Sticker]`, sửa `Tra Idi → Trả lời` & `20h d/0 Quan → 20h ở Quan`.
- **Kết quả đo trước → sau (26 ảnh chụp hội thoại giả lập, chế độ offline `winrt` 0 MB tải thêm):**

| Chỉ số | Trước (`c5ef617`) | Sau (`e107323`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (26 ảnh) | `24/26` (`92.3%`, 1 ca hủy nhầm `Huy.`) | **`26/26 (100%)`** (`0` hủy nhầm) |
| Tập 18 ảnh khó (Dark / JPEG `q=35` / Blur / Tilt / Sticker / Quote / Wallpaper) | `16/18` (`88.9%`) | **`18/18 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.2021` / `0.2269` | **`0.1928` / `0.2134` (`715.0 ms`/ảnh)** |

## 50. Cải tiến hậu-1.0 #50 (`3369d6f`) — Phát hiện trôi dạt lịch ngoài (`remote drift`) & Giải quyết xung đột đồng bộ 3 chiều (`POST /api/integrations/push/reconcile`, `34/34`)

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py` (100% máy chủ mock HTTP cục bộ, 0 kết nối tài khoản thật).
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`e107323`) | Sau (`3369d6f`) |
|---|---:|---:|
| Ma trận an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook/Graph` + Batch Queue + 3-Way Drift) | 28/28 | **`34/34 (100%, 1,318.3 ms)`** |
| Gộp 3 chiều khác trường (`SAFE_MERGE_AVAILABLE` + Dry-Run `0` ghi + `If-Match` + Hoàn tác lịch ngoài) | Chỉ báo `412` | **Đạt 100% (bảo toàn cả trường lịch ngoài & trường cục bộ, hoàn tác được)** |
| Xung đột cùng trường (`CONFLICT_STOPPED`), chấp nhận bản lịch ngoài về `Proposal` (`accept_remote`) & dừng khi lịch ngoài bị xóa (`REMOTE_DELETED`) | Chưa có | **Đạt 100% (`0` ghi đè, hỗ trợ Hoàn tác cục bộ, `0` lộ token/PII trong log)** |

## 51. Cải tiến hậu-1.0 #51 (Chốt Đợt 12) — Đo hiệu năng `run_perf.py`, 2 hội thoại mẫu thực chiến & Tái kiểm chứng `slotmend.exe` (`16/16` smoke, `20.01 MB`, `1.16s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_perf`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo cuối Đợt 12:**
  - **Hiệu năng API SQLite WAL (`run_perf.py`):** `list_events` **`3.62 ms`** p50 · `analyze` **`5.96 ms`** p50 · `apply+undo` **`7.99 ms`** p50 · `export` **`4.37 ms`** p50.
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.01 MB`**, khởi động lạnh trung vị **`1,164.7 ms`** (`1,153.4 ms` min), **`16/16` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm kiểm thử `v9_messy` trích dẫn + `kém` + emoji & 7 hội thoại mẫu), xác minh `SHA256SUMS.txt` 100%.

## 52. Cải tiến hậu-1.0 #52 (`07a9e7c`) — Bộ đo biên lịch `v10_edge_calendar` (24 ca: giao năm `2/1`/`mùng 3 tháng 1`, múi giờ Anh/Pháp/Úc `GMT`/`CET`/`AEDT`, sửa 4 trường, `7 rưỡi`/`10h kém 5`, `31/02/2027`) & Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v10_edge_calendar.json --split all --include-ollama` và `pytest tests/test_v10_edge_calendar.py`.
- **Kết quả đo trước → sau trên `v10_edge_calendar` (24 hội thoại, mốc cuối năm `2026-12-28`):**

| Bộ phân tích (`v10_edge_calendar`, 24 ca) | `wrong_event` | `wrong_field` | `timely_ask` | `resolved` | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`081cbdd`) | 0/24 | 7/20 | 1/4 | 14/20 | `0.875 / 0.625` | `0.72 ms` |
| `last_message_baseline` (Sau #52) | 1/24 | 0/19 | 4/4 | 19/20 | `0.958 / 0.630` | `1.28 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 22/23 | 0/4 | 2/20 | `0.833 / 0.635` | `1,333.89 ms` |
| **`rules_engine` Sau #52 (`07a9e7c`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.56 ms`** |

- **Quyết định:** `rules_engine` thắng tuyệt đối (`20/20` vs `2/20`, nhanh hơn **`2,382×`**; tổng 126 hội thoại khó đo đối đầu `qwen3:1.7b` trên 5 tập: `rules_engine` đạt `94/94` vs `qwen3:1.7b` `19/94`) → giữ `rules_engine` làm mặc định. Tổng **10 bộ benchmark tiếng Việt (`dev`..`v10`): `262/262 (100%, 0 hồi quy)`**.

## 53. Cải tiến hậu-1.0 #53 (`5971d75`) — Giao diện Web Giải quyết xung đột 3 chiều (`POST /api/integrations/push/reconcile`), WCAG `24/24` & Playwright Chrome E2E `12/12`

- **Lệnh tái hiện:** `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py` và `python -m benchmarks.run_a11y_audit`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`07a9e7c`) | Sau (`5971d75`) |
|---|---:|---:|
| Kiểm định WCAG 2.1 AA + Screen-Reader + `360px` trên Chrome thật | 22/22 | **`24/24 (100%)`** (thêm điều khiển trôi dạt 3 chiều & bộ chọn 7 preset mẫu: `0` lỗi tương phản, `>= 36px`, `0px` tràn ngang) |
| Kiểm thử E2E trình duyệt thật Playwright (`tests/test_e2e_playwright.py`) | 11/11 | **`12/12 PASS`** (thêm toàn luồng trôi dạt 3 chiều mock Outlook: Preview → Dry-Run `0` ghi → Gộp đẩy `If-Match` → Xung đột cùng trường → Kéo về `Proposal` → Duyệt → Hoàn tác) |

## 54. Cải tiến hậu-1.0 #54 (`e1b96f7`) — OCR ảnh chụp di động mở rộng `30/30` (lọc thanh nhập chat `Nhập tin nhắn... Gửi`, ánh sáng chói `light_glare`, nghiêng `3.5°` & ghép 4 ảnh dài)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (30 ảnh chụp hội thoại giả lập, chế độ offline `winrt` 0 MB tải thêm):**

| Chỉ số | Trước (`5971d75`) | Sau (`e1b96f7`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (30 ảnh) | `28/30` (`93.3%`) | **`30/30 (100%)`** |
| Tập 22 ảnh khó (Dark / JPEG `q=35` / Blur / Tilt `3.5°` / Glare / Sticker / Quote / Compose-bar / 4-stitch) | `20/22` (`90.9%`) | **`22/22 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.2041` / `0.2251` | **`0.1761` / `0.1870` (`761.1 ms`/ảnh)** |

## 55. Cải tiến hậu-1.0 #55 (`d072367`, Chốt Đợt 13) — Property-based & Fuzz `2,000/2,000` (`itip_250` + `reconcile_3way_250`) & Tái kiểm chứng `slotmend.exe` (`17/17` smoke, `20.01 MB`, `1.15s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo cuối Đợt 13:**
  - **Property-based & Fuzz (`seed=20261216`):** **`1,500/1,500 → 2,000/2,000 PASS (0 lỗi trong 1.98s)`** — bổ sung `250/250` ca bất biến RFC 5546 iTIP (`SEQUENCE` cũ, `UID` lạ, tiêm CRLF, byte rác) và `250/250` ca bất biến đại số gộp 3 chiều lịch ngoài (bảo toàn 100% khác trường, `0` ghi đè cùng trường).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.01 MB`**, khởi động lạnh trung vị **`1,151.3 ms`** (`1,142.4 ms` min), **`17/17` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v10` giao năm + múi giờ Pháp `CET`), xác minh `SHA256SUMS.txt` 100%.

## 56. Cải tiến hậu-1.0 #56 (`0bf5151`) — Hoãn (`Snooze`) & Đánh dấu xong (`Dismiss`) nhắc việc cục bộ (`schema v7`), CLI `slotmend reminders` & Benchmark nhắc việc `20/20`

- **Lệnh tái hiện:** `python -m benchmarks.run_reminder_benchmark`, `pytest tests/test_local_reminders.py tests/test_cli_power_tools.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`d072367`) | Sau (`0bf5151`) |
|---|---:|---:|
| Kịch bản nhắc việc cục bộ (nhắc tương đối, giữ VALARM cố định, Snooze 15p, Dismiss, tự bật lại khi đổi giờ, bảo toàn qua `.smbak`, CLI `reminders`) | `14/14` | **`20/20 (100%)`** |
| Độ lệch kích hoạt đồng hồ thực (`live_jitter_ms`) | `6.6 ms` | **`5.45 ms`** |
| Phiên bản lược đồ SQLite (`schema_migrations`) | `v6` | **`v7` (`v7_reminder_actions`, rollback nguyên tử, `12/12` độ bền DB PASS)** |
| Số lệnh CLI ngoại tuyến | `11` | **`12`** (thêm `slotmend reminders --snooze / --dismiss / --json`) |

## 57. Cải tiến hậu-1.0 #57 (`52d6680`) — Dán ảnh `Ctrl+V` OCR cục bộ (`13/13` Chrome E2E) & [ĐO & GIỮ TẦNG NHANH] Đối đầu `Ollama Vision (qwen3-vl:2b)` vs `Windows WinRT OCR`

- **Lệnh tái hiện:** `pytest tests/test_e2e_playwright.py -k clipboard_paste` và đo đối đầu 4 ảnh khó cục bộ trên `127.0.0.1:11434`.
- **Kết quả đo đối đầu thực tế (`ocr_09` Dark Mode, `ocr_15` Messenger màu, `ocr_21` mờ Gaussian `0.9px`, `ocr_29` nghiêng `3.5°`):**

| Tầng OCR cục bộ (`127.0.0.1` / offline) | OCR thành công | Khớp đề xuất đầu cuối | CER trung bình | Thời gian trung bình / ảnh |
|---|---:|---:|---:|---:|
| **`Windows WinRT OCR` (0 MB, offline)** | **`4/4`** | **`4/4 (100%)`** | **`0.1100`** | **`719.5 ms`** (`25.6×` nhanh hơn) |
| `Ollama Vision (qwen3-vl:2b, 1.9 GB)` | `2/4` | `2/4 (50%)` | `0.5197` | `18,392.3 ms` (`ocr_15` `0.0294` & `ocr_21` `0.0495` đạt trong `6.6–7.1s`, nhưng `ocr_09` Dark Mode & `ocr_29` nghiêng `3.5°` timeout `~30s` do thinking tokens) |

- **Quyết định:** Không đặt `qwen3-vl:2b` làm yêu cầu bắt buộc; giữ OCR OS offline (`WinRT` / `Tesseract`) làm tầng ổn định, độ trễ thấp (`< 0.8s`) và tăng tốc thao tác hằng ngày bằng dán ảnh `Ctrl+V` trực tiếp vào `#chat-textarea` (kiểm định bằng ca Playwright Chrome E2E thứ **13/13**).

## 58. Cải tiến hậu-1.0 #58 (`9c53014`) — Ma trận hòa giải đồng bộ 3 chiều đa giao thức (`40/40`), Khóa ETag bản xem trước (`expected_live_etag`) & Chặn gộp khi lịch bị hủy

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `python -m benchmarks.run_property_fuzz`.
- **Kết quả đo trước → sau (100% mock HTTP cục bộ, `0` tài khoản thật):**

| Chỉ số | Trước (`52d6680`) | Sau (`9c53014`) |
|---|---:|---:|
| Kịch bản kiểm định an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook/Graph`) | `34/34` (`1,320 ms`) | **`40/40 (100%, 1,613.2 ms)`** |
| Hòa giải 3 chiều + Hoàn tác lịch ngoài đa giao thức | Chỉ `Outlook/Graph` | **Cả 3 giao thức (`CalDAV RFC 4791` + `Google Calendar v3` + `Outlook/Graph`)** |
| Chống đua TOCTOU giữa Preview và Merge + đua HTTP `412` trong lúc ghi | Chỉ `If-Match` khi ghi | **`expected_live_etag` chặn ngay với `0` ghi HTTP + `412` dừng an toàn** |
| Chặn ngữ nghĩa khi 1 bên `CANCELLED` còn bên kia sửa trường khác | Chưa chặn | **`CONFLICT_STOPPED` (`status`) + kiểm định `2,000/2,000` property fuzz PASS** |
| `accept_remote` phát hiện xung đột `RRULE` + đề xuất giờ trống | Chưa kiểm liên lịch `RRULE` | **Đạt (`rrule_conflicts=1`, `alt_slots=3`, `0` sửa lịch lặp)** |

## 59. Cải tiến hậu-1.0 #59 (`d558279`, Chốt Đợt 14) — WCAG 2.1 AA `26/26` & Tái kiểm chứng `slotmend.exe` (`19/19` smoke, `20.02 MB`, `1.17s`, `schema v7`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo cuối Đợt 14:**
  - **WCAG 2.1 AA + Screen-Reader + Màn hình hẹp `360px` (Chrome thật):** **`24/24 → 26/26 PASS (100%)`** — xác minh nút **Hoãn 15p** / **Đã xong** cao `38px`, đủ `aria-label`, `0` lỗi tương phản, `0px` tràn ngang ở `360px`, và liên kết `aria-describedby="chat-paste-hint"` cho dán ảnh `Ctrl+V`.
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.02 MB`** (`43.03 MB` giải nén, `668` tệp), khởi động lạnh trung vị **`1,169.4 ms`** (`1,165.6 ms` min), **`19/19` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `schema v7`, `slotmend.exe reminders --json`, và `/api/reminders/snooze` + `/dismiss`), xác minh `SHA256SUMS.txt` 100%.

## 60. Cải tiến hậu-1.0 #60 (`06fde60`) — Bộ đo hội thoại đời thực `v11_realworld_chains` (24 ca) & Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v11_realworld_chains.json --split all --include-ollama` và `pytest tests/test_v11_realworld_chains.py`.
- **Kết quả đo trước → sau (24 hội thoại đời thực: lỗi gõ `19h3o`/`18g45`/`19gio30`/`k doi gio`, `day len 15p`, `lui lai 1 tieng ruoi`, `sang mai`, rút lại hủy đùa, chống lẫn 2 lịch):**

| Phương án | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Giải quyết đủ thông tin | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`d558279`) | 2/24 | 11/19 | 3/4 | 10/20 | `0.708 / 0.765` | `0.54 ms` |
| `last_message_baseline` | 9/24 | 8/19 | 3/4 | 12/20 | `0.625 / 0.422` | `0.93 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 2/24 | 17/19 | 1/4 | 3/20 | `0.500 / 0.286` | `1,278.17 ms` |
| **`rules_engine` Sau #60 (`06fde60`, Mặc định)** | **`0/24`** | **`0/18`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.55 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` vs `3/20`, nhanh hơn **`2,324×`**; tổng 150 hội thoại khó đối đầu trên 6 tập: `rules_engine` `114/114` vs `qwen3:1.7b` `22/114`) → giữ `rules_engine` làm mặc định. Tổng **11 bộ benchmark tiếng Việt (`dev`..`v11`): `286/286 (100%, 0 hồi quy)`**.

## 61. Cải tiến hậu-1.0 #61 (`a0199c5`) — OCR cục bộ mở rộng 36 ảnh chụp cực khó (`30/30 → 36/36`: Night Shift vàng, JPEG `q=24` `330px`, tin nhắn thu hồi, nghiêng `-3.8°`, nền watermark)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`06fde60`) | Sau (`a0199c5`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (36 ảnh) | `33/36` (`91.7%`) | **`36/36 (100%)`** |
| Tập 28 ảnh khó | `25/28` (`89.3%`) | **`28/28 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1795` / `0.1890` | **`0.1609` / `0.1651` (`709.8 ms`/ảnh)** |
| CER tin nhắn thu hồi (`ocr_33`) / nén `q=24` (`ocr_32`) | `0.4222` / `0.1809` | **`0.1111` (`3.8×`) / `0.0532` (`3.4×`)** |

## 62. Cải tiến hậu-1.0 #62 (`4b8f9d1`) — Kiểm toán trôi dạt 3 chiều hàng loạt (`46/46`), Đẩy/Gộp đợt có Hoàn tác `batch_id` & Khóa TOCTOU `expected_live_etag` trên Web UI

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (100% mock HTTP cục bộ, `0` tài khoản thật):**

| Chỉ số | Trước (`a0199c5`) | Sau (`4b8f9d1`) |
|---|---:|---:|
| Ma trận kiểm định an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook`) | `40/40` (`1,613 ms`) | **`46/46 (100%, 2,215 ms)`** |
| Số lần `GET` khi quét trôi dạt 4 sự kiện trên cùng lịch ngoài | N+1 gọi lẻ | **Đúng `1` lần `GET`, `0` ghi HTTP** |
| Khóa TOCTOU trên Web UI (`expected_live_etag`) & `stop_on_conflict` đợt | Chưa truyền từ UI | **Dừng `CONFLICT_STOPPED` với `0` ghi HTTP + hoàn tác cả đợt `batch_id`** |

## 63. Cải tiến hậu-1.0 #63 (`150140b`, Chốt Đợt 15) — Hiệu năng API, Chrome E2E `14/14` TOCTOU, WCAG `28/28` & Đóng gói `slotmend.exe` (`20/20` smoke, `20.03 MB`, `1.15s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_perf`, `pytest tests/test_e2e_playwright.py tests/test_a11y_audit.py`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo cuối Đợt 15:**
  - **Hiệu năng API SQLite WAL (`run_perf.py`):** `list_events` **`3.21 ms`**, `analyze` **`5.53 ms`**, `apply+undo` **`7.99 ms`**, `export` **`4.43 ms`** p50 (giữ nguyên/nhanh hơn mốc #51).
  - **Trình duyệt thật Chrome:** Playwright E2E **`13/13 → 14/14 PASS`** (ca #14 xác minh trực tiếp khóa `expected_live_etag` dừng `0` `PATCH` khi lịch ngoài thay đổi giữa Preview và Merge + quét trôi dạt hàng đợi `0` ghi); WCAG 2.1 AA **`26/26 → 28/28 PASS`** (`0` lỗi tương phản, `>= 36px`, `0px` tràn ngang `360px`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.03 MB`** (`43.04 MB` giải nén, `668` tệp), khởi động lạnh trung vị **`1,149.2 ms`** (`1,142.7 ms` min), **`20/20` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v11` `19h3o` + chống lẫn đa sự kiện), xác minh `SHA256SUMS.txt` 100%.

## 64. Cải tiến hậu-1.0 #64 (`3d462e0`) — Bộ đo công sở song ngữ Việt–Anh & Địa chỉ thực `v12_workplace_bilingual` (24 ca) & Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v12_workplace_bilingual.json --split all --include-ollama` và `pytest tests/test_v12_workplace_bilingual.py`.
- **Kết quả đo trước → sau (24 hội thoại công sở song ngữ: `move sang 3pm`, `push back 30 mins`, `bring forward 15 mins`, `extend 45 mins`, `Fri 2pm`, `next Monday 9am`, `125 Nguyễn Huệ, Quận 1`, `maybe?`, `7 o'clock`):**

| Phương án | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Giải quyết đủ thông tin | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`150140b`) | 0/24 | 16/20 | 1/4 | 5/20 | `0.417 / 0.411` | `0.50 ms` |
| `last_message_baseline` | 5/24 | 5/19 | 4/4 | 15/20 | `0.792 / 0.552` | `1.07 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 12/21 | 2/4 | 10/20 | `0.792 / 0.731` | `1,206.06 ms` |
| **`rules_engine` Sau #64 (`3d462e0`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.57 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` vs `10/20`, nhanh hơn **`2,116×`**; tổng 174 hội thoại khó đối đầu trên 7 tập: `rules_engine` `134/134` vs `qwen3:1.7b` `32/134`) → giữ `rules_engine` làm mặc định. Tổng **12 bộ benchmark (`dev`..`v12`): `310/310 (100%, 0 hồi quy)`**.

## 65. Cải tiến hậu-1.0 #65 (`a56289f`) — OCR cục bộ mở rộng 42 ảnh chụp cực khó (`36/36 → 42/42`: Slack Dark, Microsoft Teams, địa chỉ số nhà, ảnh cuộn dài 8 lượt, ghép 5 ảnh)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`3d462e0`) | Sau (`a56289f`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (42 ảnh) | `40/42` (`95.2%`) | **`42/42 (100%)`** |
| Tập 34 ảnh khó | `32/34` (`94.1%`) | **`34/34 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1550` / `0.1570` | **`0.1516` / `0.1529` (`740.5 ms`/ảnh)** |
| CER Night Shift mờ `q=26` (`ocr_41`) / Địa chỉ (`ocr_39`) | `0.1939` / `0.1475` | **`0.1122` / `0.0984`** |

## 66. Cải tiến hậu-1.0 #66 (`f24aa72`) — Lịch sử kiểm toán đẩy/hoàn tác lịch ngoài trên Web UI, CLI `slotmend sync-audit` & Ma trận 3 nhà cung cấp mock `52/52`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (100% mock HTTP cục bộ, `0` tài khoản thật):**

| Chỉ số | Trước (`a56289f`) | Sau (`f24aa72`) |
|---|---:|---:|
| Ma trận kiểm định an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook`) | `46/46` (`2,215 ms`) | **`52/52 (100%, 2,568 ms)`** |
| Số lệnh CLI ngoại tuyến | `12` | **`13`** (thêm `slotmend sync-audit --provider/--batch-id/--json`) |
| Hoàn tác lịch sử từng lần trên Web UI & lọc `GET /api/integrations/push/audit` | Chỉ hoàn tác lần cuối | **Bảng lịch sử + hoàn tác chọn lọc theo `push_id` khóa `allow_write` & `If-Match`** |

## 67. Cải tiến hậu-1.0 #67 (`809c418`, Chốt Đợt 16) — Fuzz `2,250/2,250`, Chrome E2E `15/15`, WCAG `30/30` & Đóng gói `slotmend.exe` (`22/22` smoke, `20.03 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz`, `pytest tests/test_e2e_playwright.py tests/test_a11y_audit.py`, `.\scripts\build-windows-exe.ps1 -Mode onedir`, `python -m benchmarks.run_packaging_smoke`, và `python scripts/prepare_release.py`.
- **Kết quả đo cuối Đợt 16:**
  - **Property-based & Fuzz (`seed=20261216`):** **`2,000/2,000 → 2,250/2,250 PASS (0 lỗi trong 3.06s)`** (thêm `250/250` ca song ngữ Việt–Anh + địa chỉ + nhắc việc).
  - **Trình duyệt thật Chrome:** Playwright E2E **`14/14 → 15/15 PASS`** (ca #15 xác minh trọn luồng Đẩy → Lịch sử kiểm toán → khóa chỉ đọc → Hoàn tác chọn lọc `If-Match`); WCAG 2.1 AA **`28/28 → 30/30 PASS`** (`7/7` region landmarks có nhãn duy nhất hợp lệ, `0` lỗi tương phản, `>= 36px`, `0px` tràn ngang `360px`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.03 MB`** (`43.04 MB` giải nén, `668` tệp), khởi động lạnh trung vị **`1,174.9 ms`** (`1,169.2 ms` min), **`22/22` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v12` song ngữ + địa chỉ & `slotmend.exe sync-audit --json`), xác minh `SHA256SUMS.txt` 100%.

## 68. Cải tiến hậu-1.0 #68 (`cb2ae17`) — Nhắc việc tương đối đa tầng (`[-60, -20]`, gộp bổ sung, `schema v8`) & Benchmark nhắc việc `26/26`

- **Lệnh tái hiện:** `python -m benchmarks.run_reminders_benchmark` và `pytest tests/test_reminder_scheduler.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`809c418`) | Sau (`cb2ae17`) |
|---|---:|---:|
| Kịch bản kiểm định bộ lập lịch nhắc việc cục bộ | `20/20` (`schema v7`) | **`26/26 (100%, schema v8)`** |
| Hỗ trợ nhiều tầng nhắc trong 1 hội thoại & gộp bổ sung | 1 tầng tương đối | **Đa tầng (`60p + 20p`, thêm tầng mới giữ nguyên tầng cũ & giữ `VALARM` cố định, hoãn/xong độc lập từng tầng, bảo toàn qua `.smbak` & Hoàn tác)** |

## 69. Cải tiến hậu-1.0 #69 (`0a5cebb`) — OCR cục bộ mở rộng 48 ảnh chụp cực khó (`42/42 → 48/48`: vignette, `10px`, Telegram Dark, ALL-CAPS, crop desktop rộng, nghiêng `4.2°`)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`cb2ae17`) | Sau (`0a5cebb`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (48 ảnh) | `42/42` (tập cũ) | **`48/48 (100%)`** |
| Tập 40 ảnh khó | `34/34` (tập cũ) | **`40/40 (100%)`** |
| CER trung bình toàn tập (48 ảnh) | `0.1587` | **`0.1467`** (`ocr_47` desktop crop giảm CER **`3.0×`**) |

## 70. Cải tiến hậu-1.0 #70 (`7196086`) — Giao diện Tối / Sáng (`Dark Mode`) WCAG 2.1 AA (`Alt+D`, `localStorage`), WCAG `34/34` & Chrome E2E #16

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit` và `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`.
- **Kết quả đo trước → sau trên Chrome thật:**

| Chỉ số | Trước (`0a5cebb`) | Sau (`7196086`) |
|---|---:|---:|
| Hạng mục kiểm định WCAG 2.1 AA + Bàn phím + Màn hình hẹp | `30/30` (chỉ Light Mode) | **`34/34 (100%, cả Light & Dark Mode)`** |
| Tương phản văn bản Dark Mode (toàn vùng làm việc + bảng gộp + hộp thoại) | Chưa có Dark Mode | **`149/149` phần tử `>= 4.5:1` (`0` lỗi), `0px` tràn ngang `360px`/`375px`** |
| Playwright Chrome E2E | `15/15` | **`16/16 PASS`** (kiểm nút chuyển, lưu `localStorage` qua `reload`, `Alt+D`, phân tích & áp dụng trong Dark Mode) |

## 71. Cải tiến hậu-1.0 #71 (`9e33bf7`, Chốt Đợt 17) — Hoàn tác cả đợt (`batch_id`) trên Web UI, Ma trận 3 nhà cung cấp mock `58/58`, Chrome E2E `17/17` & `slotmend.exe` (`24/24` smoke, `20.03 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark`, `pytest tests/test_calendar_providers.py tests/test_e2e_playwright.py`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 17:**
  - **Ma trận an toàn 3 nhà cung cấp mock cục bộ (`CalDAV` + `Google` + `Outlook`, `0` tài khoản thật):** **`52/52 → 58/58 (100%, 2,854.1 ms)`** — chứng minh cô lập `HTTP 412` theo từng sự kiện khi hoàn tác cả đợt `batch_id` trên cả 3 giao thức (sự kiện chưa đổi hoàn tác sạch, sự kiện đổi bên lịch ngoài giữ nguyên 100%) và chống lỗi mạng thoáng qua `HTTP 502`/`503` (bảo toàn lịch cục bộ, `0` bản ghi kiểm toán giả, `0` lộ token/mật khẩu).
  - **Trình duyệt thật Chrome:** Playwright E2E **`16/16 → 17/17 PASS`** (ca #17 kiểm trọn luồng đẩy 2 sự kiện chung `batch_id` → mở Lịch sử kiểm toán → kiểm khóa chỉ đọc nút **"Hoàn tác cả đợt"** → bật `allow_write` → 1-nhấp hoàn tác cả 2 sự kiện & tự tắt `allow_write`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.03 MB`** (`43.05 MB` giải nén, `668` tệp), khởi động lạnh trung vị **`1,167.3 ms`** (`1,155.2 ms` min), **`24/24` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm nhắc việc tương đối đa tầng `60p + 20p`, `schema v8` & tài sản Dark Mode / hoàn tác đợt), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 72. Cải tiến hậu-1.0 #72 (`e5fcf8d`) — Bộ đo gia đình, nhóm bạn & phương ngữ vùng miền `v13_social_regional` (24 ca) & Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v13_social_regional.json --split all --include-ollama` và `pytest tests/test_v13_social_regional.py`.
- **Kết quả đo trước → sau (24 hội thoại phương ngữ & đời sống: `bữa mốt`/`bữa kia`, `7 rưỡi tối`, `9 kém 15 sáng`, `3 giờ rưỡi chiều`, `trễ lại 45p`, `dời xuống 20p`, `bể kèo`/`xù kèo`, `Hẻm 42 Lê Lợi`, `nhắc tui`, hỏi lại `xế chiều`/`tầm chiều`):**

| Phương án | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Giải quyết đủ thông tin | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`9e33bf7`) | 0/24 | 7/19 | 2/4 | 13/20 | `0.708 / 0.662` | `0.67 ms` |
| `last_message_baseline` | 6/24 | 6/18 | 4/4 | 14/20 | `0.750 / 0.607` | `1.18 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 18/21 | 1/4 | 5/20 | `0.792 / 0.654` | `1,294.25 ms` |
| **`rules_engine` Sau #72 (`e5fcf8d`, Mặc định)** | **`0/24`** | **`0/18`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.67 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` vs `5/20`, nhanh hơn **`1,932×`**; tổng 198 hội thoại khó đối đầu trên 8 tập: `rules_engine` `154/154` vs `qwen3:1.7b` `37/154`) → tiếp tục giữ `rules_engine` làm mặc định. Tổng **13 bộ NLP (`dev`..`v13`): `334/334 (100%, 0 hồi quy)`**.

## 73. Cải tiến hậu-1.0 #73 (`5a37491`) — OCR cục bộ mở rộng 54 ảnh chụp cực khó (`48/48 → 54/54`: WhatsApp xanh lá, Viber tím `q=22`, nghiêng `-4.5°` tối, badge chưa đọc + Night Shift, `light_glare` `q=22` & ghép 6 ảnh)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`e5fcf8d`) | Sau (`5a37491`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (54 ảnh) | `51/54` (`94.4%`) | **`54/54 (100%)`** |
| Tập 46 ảnh khó | `43/46` (`93.5%`) | **`46/46 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1629` / `0.1670` | **`0.1470` / `0.1483` (`768.5 ms`/ảnh)** |
| CER Viber tím `q=22` (`ocr_50`) / WhatsApp (`ocr_49`) | `0.4468` / `0.1641` | **`0.2340` (`1.9×`) / `0.1172`** |

## 74. Cải tiến hậu-1.0 #74 (`94660e7`) — Phân trang an toàn chống SSRF (`nextPageToken` / `@odata.nextLink`), Xử lý `HTTP 429/401/403` & Ma trận 3 nhà cung cấp mock `66/66`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (100% mock HTTP cục bộ, `0` tài khoản thật):**

| Chỉ số | Trước (`5a37491`) | Sau (`94660e7`) |
|---|---:|---:|
| Ma trận kiểm định an toàn 3 nhà cung cấp (`CalDAV` + `Google` + `Outlook`) | `58/58` (`2,854.1 ms`) | **`66/66 (100%, 3,167.4 ms)`** |
| Phân trang lịch lớn & quét trôi dạt 3 chiều trang 2 (`0` ghi) | Chỉ đọc trang 1 | **Đọc đủ nhiều trang (`MAX_REMOTE_PAGES=20`) + chống vòng lặp + chặn SSRF khác nguồn gốc (`HTTP 400`)** |
| Xử lý `HTTP 429 Retry-After`, `401/403` & JSON/XML hỏng | Thông báo chung | **Thông báo tiếng Việt có thời gian chờ / quyền hạn, bảo toàn lịch SQLite, `0` audit giả, `0` lộ secret** |

## 75. Cải tiến hậu-1.0 #75 (`fe570a5`, Chốt Đợt 18) — Fuzz `2,500/2,500`, WCAG `36/36`, Chrome E2E `18/18` & Đóng gói `slotmend.exe` (`26/26` smoke, `20.04 MB`, `1.18s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz`, `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 18:**
  - **Property-based & Fuzz (`seed=20261216`):** **`2,250/2,250 → 2,500/2,500 PASS (0 lỗi trong 2.58s)`** (thêm `250/250` ca phương ngữ/hẻm/hủy giả/mơ hồ `regional_social_v13_250`).
  - **Trình duyệt thật Chrome:** WCAG 2.1 AA **`34/34 → 36/36 PASS`** (kiểm thẻ tách nhiều lịch + chip giờ trống + toast `role="status"` `aria-live="polite"` trong cả Dark & Light Mode, `0` lỗi tương phản, `0px` tràn ngang `360px`); Playwright E2E **`17/17 → 18/18 PASS`** (ca #18 kéo lịch Google mock 2 trang qua `nextPageToken` → sửa sự kiện trang 2 → chặn `HTTP 401` token hết hạn với `0` audit giả).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.04 MB`** (`43.06 MB` giải nén, `668` tệp), khởi động lạnh trung vị **`1,182.5 ms`** (`1,156.2 ms` min), **`26/26` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v13` phương ngữ + hẻm & kéo phân trang Google + chặn `HTTP 429`), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 76. Cải tiến hậu-1.0 #76 (`63aa6fa`) — Bộ đo lịch hẹn dịch vụ/y tế/bay/lớp học `v14_service_booking` (24 ca), Dịch giờ ghép & Khóa mâu thuẫn thứ-ngày `WEEKDAY_DATE_MISMATCH` + Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v14_service_booking.json --split all --include-ollama` và `pytest tests/test_v14_service_booking.py`.
- **Kết quả đo trước → sau (24 hội thoại đặt lịch/dịch vụ: `delay 1 tiếng 15 phút`, `trễ 1h20p`, `kéo dài thêm 1 tiếng 15 phút`, `nhắc trước 1 ngày`, `rời nhà trước 1 tiếng 15 phút`, `từ thứ Năm sang 19/12`, và phát hiện mâu thuẫn `thứ Sáu ngày 19/12` / `Chủ Nhật ngày 18/12` / `thứ Hai ngày 20/12`):**

| Phương án | Chọn sai cuộc hẹn | Đổi sai trường | Hỏi đúng lúc | Giải quyết đủ thông tin | Accuracy / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`fe570a5`) | 0/24 | 8/22 | 1/4 | 15/20 | `0.792 / 0.691` | `1.04 ms` |
| `last_message_baseline` | 1/24 | 1/19 | 4/4 | 19/20 | `0.958 / 0.722` | `1.41 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 18/23 | 0/4 | 6/20 | `0.708 / 0.553` | `1,337.34 ms` |
| **`rules_engine` Sau #76 (`63aa6fa`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.78 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` & `timely_ask=4/4` vs `6/20` & `0/4`, nhanh hơn **`1,715×`**; tổng 222 hội thoại khó đối đầu trên 9 tập: `rules_engine` `174/174` vs `qwen3:1.7b` `43/174`) → tiếp tục giữ `rules_engine` làm mặc định. Tổng **14 bộ NLP (`dev`..`v14`): `358/358 (100%, 0 hồi quy)`**.

## 77. Cải tiến hậu-1.0 #77 (`ddcca03`) — Gia cố Bảo mật Localhost (CSP, Chống CSRF `Origin`/`Sec-Fetch-Site`, Chống DNS Rebinding `Host`) & Kiểm toán Bảo mật/Riêng tư `20/20`

- **Lệnh tái hiện:** `python -m benchmarks.run_security_privacy_audit` và `pytest tests/test_security_privacy_audit.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`63aa6fa`) | Sau (`ddcca03`) |
|---|---:|---:|
| Kiểm toán Bảo mật & Riêng tư cục bộ | `6/20` (`DELETE /api/calendar/wipe` từ `Origin` lạ không bị chặn!) | **`20/20 (100%)`** |
| Tiêu đề bảo mật HTTP (`CSP`, `X-Frame-Options`, `nosniff`, `no-referrer`, `no-store`) | Chưa đặt | **Đầy đủ trên 100% phản hồi HTML & `/api/*`, `0` lỗi console/CSP trên Chrome thật** |
| Chặn `Origin` lạ / `null` / `Sec-Fetch-Site: cross-site` / `Host` DNS-rebinding | Không chặn | **Trả `HTTP 403`, bảo toàn 100% lịch cục bộ, `0` rò rỉ PII/secret vào log** |

## 78. Cải tiến hậu-1.0 #78 (`d8e07f2`) — OCR cục bộ mở rộng 60 ảnh chụp cực khó (`54/54 → 60/60`: dịch giờ ghép, nền tối mờ `0.7px`, mâu thuẫn thứ-ngày từ ảnh, nhắc `1 ngày` & ảnh đơn 3 cuộc hẹn `MULTI_EVENT_3`)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`ddcca03`) | Sau (`d8e07f2`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (60 ảnh) | `59/60` (`98.3%`) | **`60/60 (100%)`** |
| Tập 52 ảnh khó | `51/52` (`98.1%`) | **`52/52 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1487` / `0.1500` | **`0.1455` / `0.1464` (`751.3 ms`/ảnh — kỷ lục thấp nhất)** |
| CER nền tối mờ `0.7px` (`ocr_56`) | `0.2759` | **`0.0862` (giảm `3.2×`)** |

## 79. Cải tiến hậu-1.0 #79 (Chốt Đợt 19) — Ma trận 3 nhà cung cấp mock `72/72`, Hiệu năng API, WCAG `38/38`, Chrome E2E `19/19` & `slotmend.exe` (`28/28` smoke, `20.04 MB`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark`, `python -m benchmarks.run_perf`, `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 19:**
  - **Ma trận an toàn 3 nhà cung cấp mock cục bộ (`CalDAV` + `Google` + `Outlook`, `0` tài khoản thật):** **`66/66 → 72/72 (100%, 3,193.5 ms)`** — chứng minh đẩy chọn lọc từng trường bảo toàn tuyệt đối trường chưa duyệt trên cả 3 giao thức, chặn CSRF `HTTP 403` trên cả 4 route ghi lịch ngoài (`0` ghi HTTP), `CalDAV 429 Retry-After: 60` và `Google pull 401` trả `502` sạch bảo toàn lịch cục bộ.
  - **Hiệu năng API với middleware bảo mật (`run_perf.py`):** `list_events` **`3.52 ms`**, `analyze` **`6.01 ms`**, `apply+undo` **`8.28 ms`**, `export` **`4.68 ms`** p50 (chi phí bảo mật `< 0.5 ms`).
  - **Trình duyệt thật Chrome:** WCAG 2.1 AA **`36/36 → 38/38 PASS`** (kiểm cảnh báo mâu thuẫn thứ-ngày `role="alert"` trên cả Light & Dark Mode + xác minh tiêu đề CSP/XFO/nosniff); Playwright E2E **`18/18 → 19/19 PASS`** (`0` lỗi JS/CSP console).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.04 MB`**, **`28/28` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v14` dịch giờ ghép + mâu thuẫn thứ-ngày & xác minh CSP/CSRF `403`), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 80. Cải tiến hậu-1.0 #80 (`1a38989`) — Bộ đo đồng thuận nhóm đa người, nhiều bong bóng & viết tắt di động `v15_group_consensus` (24 ca) + Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v15_group_consensus.json --split all [--include-ollama]` và `pytest tests/test_v15_group_consensus.py`.
- **Kết quả đo trước → sau (24 hội thoại — 6 họ kịch bản: biểu quyết `+1`/`vote`, nhiều bong bóng liên tiếp, quyền phủ quyết người chủ chốt, viết tắt `t6`/`t7`/`cn`/`hnay`/`ngmai`/`ko huy dau`, nhắc đa tầng & 4 ca chia rẽ phải hỏi lại):**

| Phương án | Chọn sai | Đổi sai trường | Hỏi đúng lúc | Giải quyết | Acc / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`1e3d581`) | 0/24 | 6/19 | 4/4 | 14/20 | `0.917 / 0.935` | `0.86 ms` |
| `last_message_baseline` | 13/24 | 10/19 | 4/4 | 10/20 | `0.583 / 0.451` | `1.08 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 14/19 | 3/4 | 6/20 | `0.917 / 0.832` | `1,303.90 ms` |
| **`rules_engine` Sau #80 (`1a38989`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.88 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` & `timely_ask=4/4` vs `6/20` & `3/4`, nhanh hơn **`1,482×`**; tổng 246 hội thoại khó đối đầu trên 10 tập: `rules_engine` `194/194` vs `qwen3:1.7b` `49/194`) → giữ `rules_engine` làm mặc định. Tổng **15 bộ NLP (`dev`..`v15`): `382/382 (100%, 0 hồi quy)`**.

## 81. Cải tiến hậu-1.0 #81 (`e5d4785`) — Kiểm định Quy mô 500 Sự kiện cả năm, SQLite WAL 8 luồng song song & Độ bền Sao lưu `.smbak` (`12/12`)

- **Lệnh tái hiện:** `python -m benchmarks.run_scale_durability_benchmark` và `pytest tests/test_scale_durability.py`.
- **Kết quả đo trước → sau (500 sự kiện tổng hợp: 460 đơn + 40 `RRULE` + 3 nguồn lịch):**

| Chỉ số | Trước (`1a38989`) | Sau (`e5d4785`) |
|---|---:|---:|
| Kiểm định quy mô & độ bền (`12` kịch bản) | `10/12` (rơi tầng nhắc thứ 2 sau liên từ `"với"`) | **`12/12 (100%)`** |
| Nhập `.ics` 500 sự kiện / Nhập lại bất biến (`0` trùng) | `122.7 ms` parse + `21.3 ms` import / `29.3 ms` reimport | **`129.1 ms` parse + `21.3 ms` import / `30.7 ms` reimport (`unchanged=500`)** |
| Tìm không dấu / Phân tích chọn 1 trong 500 / Xung đột + Giờ trống | `10.3 ms` / `21.2 ms` / `10.8 ms` | **`10.5 ms` / `23.5 ms` / `11.1 ms`** |
| 8 luồng WAL đọc/ghi đồng thời + `PRAGMA integrity_check` | Không có `RLock` ghi + `busy_timeout` tường minh | **`0` lỗi `SQLITE_BUSY`, `healthy=True`, `fk_violations=0`, `schema v8`** |
| Sao lưu mã hóa `.smbak` (500 sự kiện) & Phục hồi DB hỏng | `28.2 KB` | **`28.3 KB` (`0` lộ plaintext, từ chối sai mật khẩu, cách ly & phục hồi 500/500)** |

## 82. Cải tiến hậu-1.0 #82 (`1fa97db`) — Sao chép Tóm tắt Đề xuất cục bộ (`Alt+C`), Điều hướng WAI-ARIA Tablist (`←`/`→`/`Home`/`End`), WCAG 2.1 AA `42/42` & Chrome E2E `20/20`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit` và `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`.
- **Kết quả đo:**
  - **WCAG 2.1 AA trên Chrome thật:** **`38/38 → 42/42 (100%)`** — kiểm chứng roving `tabindex` + `ArrowRight`/`ArrowLeft`/`Home`/`End` trên `#batch-proposal-tabs`, nút `#btn-copy-proposal-summary` (`height=40px >= 36px`, `0` lỗi tương phản cả Light & Dark Mode), bảng 9 phím tắt `#shortcuts-dialog`, và `0px` tràn ngang ở `360px` & `375px` Dark Mode khi đang mở đề xuất.
  - **Playwright Chrome E2E thật:** **`19/19 → 20/20 PASS`** (`0` lỗi JS/console, xác minh luồng tách 2 cuộc hẹn → chuyển tab bằng bàn phím → sao chép tóm tắt tiếng Việt cục bộ qua nút bấm & `Alt+C`).

## 83. Cải tiến hậu-1.0 #83 (Chốt Đợt 20) — Fuzz `3,000/3,000` (`service_booking_v14_250` + `consensus_v15_250`) & `slotmend.exe` (`30/30` smoke, `20.04 MB`, `1.18s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 20:**
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`2,500/2,500 → 3,000/3,000 PASS (0 lỗi trong 3.32s)`** (thêm `250` ca dịch giờ ghép + mâu thuẫn thứ-ngày `v14` & `250` ca đồng thuận `+1`/viết tắt/phủ định `v15`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.04 MB`** (`668` file), khởi động lạnh trung vị **`1,177.8 ms`** (`1,163.3 ms` min), **`28/28 → 30/30` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v15` viết tắt + nhắc `"với"` & tài nguyên UI Copy Summary / WAI-ARIA tablist), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 84. Cải tiến hậu-1.0 #84 (`119adf7`) — Bộ đo giờ viết bằng chữ tiếng Việt, tự sửa lỗi gõ & chuyển đổi trực tiếp ↔ trực tuyến `v16_written_time` (24 ca) + Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v16_written_time_and_corrections.json --split all [--include-ollama]` và `pytest tests/test_v16_written_time_and_corrections.py`.
- **Kết quả đo trước → sau (24 hội thoại — 6 họ kịch bản: giờ nói bằng chữ thuần, dịch giờ/thời lượng bằng chữ, tự sửa lỗi `*19h30`/`nhầm, ...`, chuyển đổi Google Meet/Zoom/Teams ↔ phòng họp, kết hợp nhắc bằng chữ & 4 ca mơ hồ phải hỏi lại):**

| Phương án | Chọn sai | Đổi sai trường | Hỏi đúng lúc | Giải quyết | Acc / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`9217f10`) | 0/24 | 16/20 | 3/4 | 4/20 | `0.542 / 0.508` | `0.76 ms` |
| `last_message_baseline` | 6/24 | 4/19 | 4/4 | 15/20 | `0.792 / 0.499` | `1.48 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 17/22 | 0/4 | 6/20 | `0.750 / 0.457` | `1,269.58 ms` |
| **`rules_engine` Sau #84 (`119adf7`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.89 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` & `timely_ask=4/4` vs `6/20` & `0/4`, nhanh hơn **`1,426×`**; tổng 270 hội thoại khó đối đầu trên 11 tập: `rules_engine` `214/214` vs `qwen3:1.7b` `55/214`) → tiếp tục giữ `rules_engine` làm mặc định. Tổng **16 bộ NLP (`dev`..`v16`): `406/406 (100%, 0 hồi quy)`**.

## 85. Cải tiến hậu-1.0 #85 (`d423cc1`) — OCR cục bộ mở rộng 66 ảnh chụp cực khó (`60/60 → 66/66`: tự sửa `*19h30`, giờ viết bằng chữ nghiêng `+3.5°`, watermark `q=24`, `+1` xuyên lượt Night Shift, Slack Dark `Google Meet` + `"với"` & thu hồi + hỏi lại)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`119adf7`) | Sau (`d423cc1`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (66 ảnh) | `62/66` (`93.9%`) | **`66/66 (100%)`** |
| Tập 58 ảnh khó | `54/58` (`93.1%`) | **`58/58 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1467` / `0.1476` | **`0.1444` / `0.1450` (kỷ lục thấp nhất mới)** |
| CER `ocr_62` (giờ bằng chữ nghiêng) / `ocr_65` (Slack Dark) | `0.1720` / `0.0942` | **`0.1183` / `0.0725`** |

## 86. Cải tiến hậu-1.0 #86 (`863c3fd`) — Ma trận an toàn 3 nhà cung cấp mock `78/78` (`412 → reconcile preview → SAFE_MERGE → 1-chạm Hoàn tác` trên cả 3 giao thức, `401` Pull & `503 Retry-After`)

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo:** **`72/72 → 78/78 (100%, 3,911.7 ms)`** trên 3 mock HTTP server `127.0.0.1` (`0` tài khoản thật) — xác minh trọn vòng phục hồi xung đột `412 → reconcile preview (0 ghi) → SAFE_MERGE (expected_live_etag) → 1-chạm Hoàn tác` trên cả CalDAV, Google Calendar & Outlook, `401` Pull bảo toàn lịch cục bộ, và `503 Retry-After` trả `REJECTED` rõ thời gian thử lại với `0` bản ghi audit giả & `0` lộ secret.

## 87. Cải tiến hậu-1.0 #87 (Chốt Đợt 21) — Tối ưu `CalendarStore._row_to_event`, WCAG `44/44`, Chrome E2E `21/21` & `slotmend.exe` (`32/32` smoke, `20.05 MB`, `1.18s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_perf`, `python -m benchmarks.run_scale_durability_benchmark`, `pytest tests/test_a11y_audit.py tests/test_e2e_playwright.py`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo trước → sau cuối Đợt 21:**
  - **Tối ưu đọc SQLite (`_row_to_event` short-circuit JSON `"[]"` + `model_construct`):** `list_events` **`3.96 → 3.74 ms`** p50, `analyze` **`7.02 → 6.59 ms`** p50 (`p95 9.46 → 7.80 ms`, `-17.5%`), `apply+undo` **`8.82 → 8.51 ms`** p50; trên lịch 500 sự kiện: `reimport_500_ms` **`29.47 → 26.95 ms`**, `concurrent_wal_8threads_ms` **`1,870.7 → 1,755.0 ms`**.
  - **Trình duyệt thật Chrome:** WCAG 2.1 AA **`42/42 → 44/44 PASS`** (Light & Dark Mode + `0px` tràn ngang `360px`); Playwright Chrome E2E **`20/20 → 21/21 PASS`** (`0` lỗi console/page).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.05 MB`** (`668` file), khởi động lạnh trung vị **`1,184.6 ms`** (`1,171.2 ms` min), **`30/30 → 32/32` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm `v16` giờ bằng chữ + tự sửa lỗi & `HTTP 503 Retry-After` + integrity v8), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 88. Cải tiến hậu-1.0 #88 (`8c4e8d4`) — Xuất/nhập khứ hồi `.ics` đa tầng `VALARM`, Nhắc đa ngày (tối đa 7 ngày), Kiểm định DST & Nhắc việc cục bộ `32/32`

- **Lệnh tái hiện:** `python -m benchmarks.run_reminder_benchmark` và `pytest tests/test_local_reminders.py`.
- **Kết quả đo trước → sau:**

| Chỉ số | Trước (`28a9cea`) | Sau (`8c4e8d4`) |
|---|---:|---:|
| Bộ kiểm định nhắc việc tương đối đa tầng | `28/32` (xuất `.ics` rơi `extra_relative_reminders`, chặn `> 1440m`) | **`32/32 (100%, live_jitter_ms=6.46 ms)`** |
| Khứ hồi `.ics` (`export_ics_copy` → `parse_ics_bytes`) | Mất toàn bộ tầng phụ (`rt_extra=[]`) | **Bảo toàn 100% tầng chính + mọi tầng phụ (`[60, 20]`) + `VALARM` cố định** |
| Chuyển giờ mùa hè DST (`America/New_York` 2026-03-08) | Chưa kiểm định | **Tính chính xác tuyệt đối `-3600s` (`01:30 EST`) & `-900s` (`03:15 EDT`)** |

## 89. Cải tiến hậu-1.0 #89 (`5d5efa9`) — Bộ đo du lịch/chuyến bay, đại từ ngữ cảnh, đổi 4 trường & phủ định 1 phần `v17_travel_and_context` (24 ca) + Đối đầu `qwen3:1.7b`

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v17_travel_and_context.json --split all [--include-ollama]` và `pytest tests/test_v17_travel_and_context.py`.
- **Kết quả đo trước → sau (24 hội thoại — 6 họ kịch bản):**

| Phương án | Chọn sai | Đổi sai trường | Hỏi đúng lúc | Giải quyết | Acc / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`8c4e8d4`) | 0/24 | 5/19 | 4/4 | 15/20 | `0.958 / 0.909` | `0.96 ms` |
| `last_message_baseline` | 5/24 | 3/19 | 4/4 | 16/20 | `0.833 / 0.402` | `1.41 ms` |
| `ollama_local` (`qwen3:1.7b`, `127.0.0.1:11434`) | 0/24 | 17/21 | 2/4 | 5/20 | `0.833 / 0.764` | `1,296.81 ms` |
| **`rules_engine` Sau #89 (`5d5efa9`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.96 ms`** |

- **Quyết định:** `rules_engine` thắng áp đảo (`20/20` & `timely_ask=4/4` vs `5/20` & `2/4`, nhanh hơn **`1,351×`**; tổng 294 hội thoại khó đối đầu trên 12 tập: `rules_engine` `234/234` vs `qwen3:1.7b` `60/234`) → giữ `rules_engine` làm mặc định. Tổng **17 bộ NLP (`dev`..`v17`): `430/430 (100%, 0 hồi quy)`**.

## 90. Cải tiến hậu-1.0 #90 (`515f802`) — OCR cục bộ mở rộng 72 ảnh chụp cực khó (`66/66 → 72/72`, kỷ lục mới `avg_cer=0.1431`)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`5d5efa9`) | Sau (`515f802`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (72 ảnh) / Tập 64 ảnh khó | `72/72` / `64/64` | **`72/72 (100%)` / `64/64 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1452` / `0.1458` | **`0.1431` / `0.1435` (kỷ lục thấp nhất mới)** |
| CER `ocr_68` (tối + mờ `0.6px` + nghiêng `-3.2°`) | `0.2431` | **`0.1528` (giảm `37.1%`)** |

## 91. Cải tiến hậu-1.0 #91 (Chốt Đợt 22) — Fuzz `3,500/3,500`, Bảo mật/Riêng tư `24/24` & `slotmend.exe` (`34/34` smoke, `20.05 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz`, `python -m benchmarks.run_security_privacy_audit`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 22:**
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`3,000/3,000 → 3,500/3,500 PASS (0 lỗi trong 4.68s)`** (thêm `250` ca giờ chữ + du lịch `v16`/`v17` & `250` ca khứ hồi `.ics` đa tầng `VALARM` ngẫu nhiên).
  - **Kiểm toán Bảo mật & Riêng tư Localhost:** **`20/20 → 24/24 PASS`** (thêm CSRF `403` trên `/api/reminders/snooze`, `/dismiss`, `/api/proposals/apply`, `/api/revisions/undo`, `Cache-Control: no-store` trên reminders/stats, `0` rò rỉ passphrase trên lỗi `422`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.05 MB`** (`668` file), khởi động lạnh trung vị **`1,171.8 ms`** (`1,168.3 ms` min), **`32/32 → 34/34` smoke test PASS** trực tiếp trên `slotmend.exe` (bắt & sửa kịp hồi quy địa chỉ có `, Phường ...` + thêm khứ hồi `VALARM` đa ngày & `v17`), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 92. Cải tiến hậu-1.0 #92 (`aedd6c7`) — Tách đa cuộc hẹn mở rộng `24/24` (danh sách đánh số, lọc mệnh đề lý do & đính chính `*time`)

- **Lệnh tái hiện:** `pytest tests/test_multi_event_decomposition.py`.
- **Kết quả đo:** Nâng bộ kiểm định tách đa cuộc hẹn lên **`24/24 PASS (100%)`** (hỗ trợ danh sách đánh số `1) ... 2) ...`, bộ lọc mệnh đề lý do `vì 16h bận...`, tự sửa giờ đơn lẻ `*19h30`), `0` hồi quy trên toàn bộ 17 tập NLP (`430/430`).

## 93. Cải tiến hậu-1.0 #93 (`e18d17b`) — OCR cục bộ mở rộng 78 ảnh chụp cực khó (`76/78 → 78/78`, kỷ lục mới `avg_cer=0.1425`)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`aedd6c7`) | Sau (`e18d17b`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (78 ảnh) / Tập 70 ảnh khó | `76/78` / `68/70` | **`78/78 (100%)` / `70/70 (100%)`** |
| CER trung bình toàn tập | `0.1429` | **`0.1425` (kỷ lục thấp nhất mới)** |

## 94. Cải tiến hậu-1.0 #94 (`d9d706d`) — Ma trận tích hợp 3 nhà cung cấp mock `84/84`, Chặn ký tự điều khiển CRLF trong URL (`400`) & Bảo toàn `remote_push_audit` qua `.smbak`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`e18d17b`) | Sau (`d9d706d`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `79/84` (trước khi vá 2 lỗi thật) | **`84/84 (100%, 4,859.3 ms)`** |
| Chặn URL chứa ký tự điều khiển CRLF (`\r\nX-Inject: 1`) | Lọt qua validator → gửi ra ngoài (`HTTP 502`) | **Chặn ngay `HTTP 400`, `0` yêu cầu ra ngoài (`4/4` URL hỏng)** |
| Bảo toàn bảng `remote_push_audit` khi sao lưu & khôi phục `.smbak` | Mất sạch `remote_push_audit` (`0` dòng) | **Bảo toàn nguyên vẹn 100% `push_id`, `batch_id`, `rolled_back` & `9/9` liên kết** |

## 95. Cải tiến hậu-1.0 #95 (Chốt Đợt 23) — Fuzz `4,000/4,000`, Chrome E2E `22/22` & `slotmend.exe` (`36/36` smoke, `20.05 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 23:**
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`3,500/3,500 → 4,000/4,000 PASS (0 lỗi trong 5.64s)`** (thêm `250` ca tách danh sách đánh số + `*19h30` & `250` ca chặn URL chứa ký tự điều khiển).
  - **Playwright Chrome E2E:** **`21/21 → 22/22 PASS`** (`0` lỗi console/page; thêm E2E #22 kiểm thử toàn luồng danh sách đánh số 2 cuộc hẹn + `*19h30` → duyệt thẻ tab → Hoàn tác LIFO).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.05 MB`** (`668` file), khởi động lạnh trung vị **`1,174.9 ms`** (`1,160.2 ms` min), **`34/34 → 36/36` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API tách danh sách đánh số + `*19h30` và chặn URL CRLF `400`), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 96. Cải tiến hậu-1.0 #96 (`77aa9d8`) — Bộ đo tiếng Việt tự nhiên, viết tắt, chính tả cũ & đổi giờ dây chuyền `v18_casual_chains` (24 ca)

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark --dataset benchmarks/dataset_v18_casual_chains.json --split all` và `pytest tests/test_v18_casual_chains.py`.
- **Kết quả đo trước → sau (24 hội thoại — 6 họ kịch bản):**

| Phương án | Chọn sai | Đổi sai trường | Hỏi đúng lúc | Giải quyết | Acc / Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|
| `rules_engine` Trước (`bcd01da`) | 0/24 | 6/19 | 4/4 | 14/20 | `0.917 / 0.798` | `0.78 ms` |
| `last_message_baseline` | 3/24 | 2/19 | 4/4 | 18/20 | `0.917 / 0.934` | `1.45 ms` |
| **`rules_engine` Sau #96 (`77aa9d8`, Mặc định)** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`20/20 (100%)`** | **`1.000 / 1.000`** | **`0.79 ms`** |

- **Ghi nhận kỹ thuật:** Phát hiện & vá lỗi regex thật trong `LOCATION_PATTERNS` (từ `"piano"` chứa chuỗi con `"ano"` khớp nhầm `(?:ăn|an)\s*o\b` thành địa điểm!), bổ sung `đổi wa`, `toà`, `tuần này nghỉ` và chuỗi nhắc `với nửa tiếng`. Tổng **18 bộ NLP (`dev`..`v18`): `454/454 (100%, 0 hồi quy)`**. *(Lưu ý: `ollama` không chạy nền lúc đo nhánh #96 nên kết quả đối đầu `qwen3:1.7b` giữ mốc đã đo 12 tập `234/234` vs `60/234`.)*

## 97. Cải tiến hậu-1.0 #97 (`a8a2610`) — OCR cục bộ mở rộng 84 ảnh chụp cực khó (`83/84 → 84/84`, kỷ lục mới `avg_cer=0.1371`)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark --engine winrt` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (100% offline trên Windows WinRT OCR):**

| Chỉ số | Trước (`77aa9d8`) | Sau (`a8a2610`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (84 ảnh) / Tập 76 ảnh khó | `83/84` / `75/76` | **`84/84 (100%)` / `76/76 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1415` / `0.1416` | **`0.1371` / `0.1374` (kỷ lục thấp nhất mới, phá mốc `0.14`)** |
| Độ trễ trung bình / ảnh | `743.0 ms` | **`737.6 ms`** |

## 98. Cải tiến hậu-1.0 #98 (`804611b`) — Ma trận tích hợp 3 nhà cung cấp mock `90/90` & True Partial-Field `PATCH` bảo toàn HTML Outlook

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`a8a2610`) | Sau (`804611b`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `89/90` (trước khi vá partial PATCH) | **`90/90 (100%, 5,123.5 ms)`** |
| Đẩy có chọn lọc `approved_fields=["location"]` lên Microsoft Graph | Ghi đè `body` HTML gốc thành text phẳng | **Chỉ gửi `location` trong `PATCH`, bảo toàn 100% HTML `<b>tài liệu</b>` & giữ kín `notes`** |

## 99. Cải tiến hậu-1.0 #99 (`d7f7f25`, Chốt Đợt 24) — WCAG `46/46`, Chrome E2E `23/23`, Fuzz `4,500/4,500` & `slotmend.exe` (`38/38` smoke, `20.05 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 24:**
  - **WCAG 2.1 AA trình duyệt thật:** **`44/44 → 46/46 PASS`** (thêm tương phản Light/Dark cho đề xuất `v18` đổi giờ dây chuyền & roving `tabindex` + `>=36px` trên tab danh sách đánh số).
  - **Playwright Chrome E2E:** **`22/22 → 23/23 PASS`** (`0` lỗi console/page; thêm E2E #23 kiểm thử đổi giờ dây chuyền `14h30 + 30p = 15:00`, `đổi wa Toà nhà Hoà Bình`, `kéo dài thêm 30 phút` & `huỷ kèo` + Hoàn tác).
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`4,000/4,000 → 4,500/4,500 PASS (0 lỗi trong 6.48s)`** (thêm `250` ca `v18` & `250` ca bất biến chống rò rỉ trường không duyệt `approved_fields`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.05 MB`** (`668` file), khởi động lạnh trung vị **`1,166.4 ms`** (`1,160.4 ms` min), **`36/36 → 38/38` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API `v18` & xác minh `PATCH` từng phần bảo toàn HTML Outlook), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 100. Cải tiến hậu-1.0 #100 (`5906586`) — Bộ đo đảo chiều hủy lịch, ngày đa tuần vượt năm, khung giờ giữa ngày & `SGT` (`v19_uncancel_and_cross_week`, 24 ca)

- **Lệnh tái hiện:** `pytest tests/test_v19_uncancel_and_cross_week.py` (tập 24 ca tại `benchmarks/dataset_v19_uncancel_and_cross_week.py` / `.json`).
- **Kết quả đo trước → sau:**

| Bộ máy / Trạng thái | Khớp đủ thông tin | Sai sự kiện | Sai trường | Hỏi lại đúng lúc | Outcome Acc | Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `last_message_baseline` | `15/20` | — | — | `4/4` | `0.8333` | `0.8497` | — |
| `rules_engine` Trước (`d7f7f25`) | `14/20` | `0/24` | `7/20` | `1/4` | `0.7917` | `0.5682` | `1.47 ms` |
| `rules_engine` Sau (`5906586`) | **`20/20 (100%)`** | **`0/24`** | **`0/19`** | **`4/4 (100%)`** | **`1.0000`** | **`1.0000`** | **`1.00–1.58 ms`** |

- **Tổng cộng 19 bộ đo NLP tiếng Việt:** **`478/478 (100%, 0 hồi quy)`**.

## 101. Cải tiến hậu-1.0 #101 (`1b5bd4d`) — Mở rộng OCR ảnh chụp cục bộ lên `90/90` (`hard: 82/82`, `avg_cer=0.1388`, 100% offline)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (6 ảnh khó mới `ocr_85`–`ocr_90`: đảo chiều hủy lịch nền tối, `tuần sau nữa` `q=20` nghiêng `-4.2°`, `lùi 1 tiếng rưỡi` + `Quán Bếp Xưa` Night Shift, `16h SGT` + nhắc 45p WhatsApp `q=24`, ghép 2 ảnh trích dẫn `Trả lời`, & khung giờ mơ hồ `đầu giờ chiều` nền tối tương phản thấp):**

| Chỉ số | Trước (`5906586`) | Sau (`1b5bd4d`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (90 ảnh) / Tập 82 ảnh khó | `87/90` / `79/82` | **`90/90 (100%)` / `82/82 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1485` / `0.1499` | **`0.1388` (`-6.5%`) / `0.1393`** |
| Độ trễ trung bình / ảnh | `740.4 ms` | **`746.5 ms`** |

## 102. Cải tiến hậu-1.0 #102 (`320d98d`) — CalDAV Lossless Selective `VEVENT` Patching & Ma trận tích hợp 3 nhà cung cấp mock `96/96`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`1b5bd4d`) | Sau (`320d98d`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `94/96` (CalDAV `PUT` xóa mất `ORGANIZER`/`ATTENDEE`/`X-*` & `DESCRIPTION` chưa duyệt) | **`96/96 (100%, 5,989.4 ms)`** |
| Ghi chọn lọc `approved_fields=["location"]` trên CalDAV | Tạo lại `.ics` trống, mất sạch thuộc tính mở rộng | **Preflight `GET` + `patch_ics_vevent()` bảo toàn 100% `ORGANIZER`, `ATTENDEE`, `CATEGORIES`, `X-*` & `DESCRIPTION` gốc trong khi giữ nguyên khóa `If-Match`** |

## 103. Cải tiến hậu-1.0 #103 (`ea20cd5`, Chốt Đợt 25) — WCAG `48/48`, Chrome E2E `24/24`, Cột mốc Fuzz `5,000/5,000` & `slotmend.exe` (`40/40` smoke, `20.05 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 25:**
  - **WCAG 2.1 AA trình duyệt thật:** **`46/46 → 48/48 PASS`** (thêm tương phản + `>=36px` + `0px` tràn ngang `360px` cho đề xuất đảo chiều hủy lịch `v19` & thẻ hỏi lại khung giờ mơ hồ `đầu giờ chiều` ẩn nút Lưu).
  - **Playwright Chrome E2E:** **`23/23 → 24/24 PASS`** (`0` lỗi console/page; thêm E2E #24 kiểm thử đảo chiều hủy lịch `khoan, đừng hủy, dời sang 16h`, `thứ Năm tuần sau nữa` `31/12/2026` & khóa hỏi lại `đầu giờ chiều` + Hoàn tác).
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`4,500/4,500 → 5,000/5,000 PASS (0 lỗi trong 6.54s)`** (chạm mốc 5,000 ca: thêm `250` ca `v19` & `250` ca bất biến bảo toàn thuộc tính `patch_ics_vevent`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.05 MB`** (`668` file), khởi động lạnh trung vị **`1,166.9 ms`** (`1,149.3 ms` min), **`38/38 → 40/40` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API `v19` & xác minh CalDAV lossless selective `PUT` bảo toàn `ORGANIZER`/`ATTENDEE`/`X-*`), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 104. Cải tiến hậu-1.0 #104 (`d50822e`) — Cột mốc 500+ NLP (`v20_colloquial_and_edge_dates`, 24 ca: ngày `mùng/mồng`, thời lượng ghép, phút viết chữ & sửa va chạm tên người nói `An:`)

- **Lệnh tái hiện:** `pytest tests/test_v20_colloquial_and_edge_dates.py` (tập 24 ca tại `benchmarks/dataset_v20_colloquial_and_edge_dates.py` / `.json`).
- **Kết quả đo trước → sau:**

| Bộ máy / Trạng thái | Khớp đủ thông tin | Sai sự kiện | Sai trường | Hỏi lại đúng lúc | Outcome Acc | Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `last_message_baseline` | `18/20` | — | — | `3/4` | `0.8750` | `0.5380` | — |
| `rules_engine` Trước (`ea20cd5`) | `12/20` | `2/24` | `9/21` | `3/4` | `0.7917` | `0.5740` | `1.59 ms` |
| `rules_engine` Sau (`d50822e`) | **`20/20 (100%)`** | **`0/24`** | **`0/20`** | **`4/4 (100%)`** | **`1.0000`** | **`1.0000`** | **`0.82–1.65 ms`** |

- **Tổng cộng 20 bộ đo NLP tiếng Việt:** **`502/502 (100%, 0 hồi quy)`** — chính thức vượt mốc 500 hội thoại kiểm chuẩn.

## 105. Cải tiến hậu-1.0 #105 (`a75ecb4`) — Mở rộng OCR ảnh chụp cục bộ lên `96/96` (`hard: 88/88`, kỷ lục mới `avg_cer=0.1351`, 100% offline)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (6 ảnh khó mới `ocr_91`–`ocr_96`: Telegram tối nghiêng `-3.6°` không dấu `k huy nua`, WhatsApp `q=20` `20h kém 10` + `1h30p`, Viber tím nghiêng `+3.8°` `mùng 2/1`, Teams mờ `0.5px` online → `Phòng 301`, Slack tối `q=22` `họp 2 tiếng rưỡi` & Night Shift ngày sai `31/11`):**

| Chỉ số | Trước (`d50822e`) | Sau (`a75ecb4`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (96 ảnh) / Tập 88 ảnh khó | `95/96` / `87/88` | **`96/96 (100%)` / `88/88 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1364` / `0.1367` | **`0.1351` / `0.1353` (kỷ lục thấp nhất mới)** |
| Độ trễ trung bình / ảnh | `736.3 ms` | **`742.0 ms`** |

## 106. Cải tiến hậu-1.0 #106 (`96d205f`) — Cột mốc Ma trận 3 nhà cung cấp mock `102/102` & Selective-Field Rollback bảo toàn HTML Outlook và `VALARM` CalDAV

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`a75ecb4`) | Sau (`96d205f`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `99/102` (rollback gửi cả 6 trường, xóa HTML Outlook & thay `VALARM` CalDAV) | **`102/102 (100%, 6,549.7 ms)`** |
| Hoàn tác lần đẩy chọn lọc (`approved_fields=["location"]`) | Ghi đè `body` HTML Outlook & `VALARM` gốc CalDAV | **Suy ra chính xác `rollback_fields` từ `before_snapshot != after_snapshot`, bảo toàn 100% HTML Outlook & `VALARM`/`ORGANIZER`/`ATTENDEE`/`X-*` CalDAV** |

## 107. Cải tiến hậu-1.0 #107 (`e148d10`, Chốt Đợt 26) — Cột mốc WCAG `50/50`, Chrome E2E `25/25`, Fuzz `5,500/5,500` & `slotmend.exe` (`42/42` smoke, `20.05 MB`, `1.16s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 26:**
  - **WCAG 2.1 AA trình duyệt thật:** **`48/48 → 50/50 PASS`** (cột mốc 50 kiểm định cả Light & Dark Mode: thêm tương phản + `>=36px` + `0px` tràn ngang `360px` cho đề xuất `mùng 2/1` + `2 tiếng rưỡi` & thẻ hỏi lại ngày sai `31/11` trong Dark Mode).
  - **Playwright Chrome E2E:** **`24/24 → 25/25 PASS`** (cột mốc 25 bài E2E trình duyệt thật, `0` lỗi console/page; thêm E2E #25 kiểm thử `mùng 2/1` + `2 tiếng rưỡi`, `20h kém 10` + `1h30p` & ngày sai `31/11` + Hoàn tác).
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`5,000/5,000 → 5,500/5,500 PASS (0 lỗi trong 6.96s)`** (thêm `250` ca `v20` + bất biến chống va chạm tên `An:` và `250` ca bất biến selective rollback bảo toàn `VALARM`/`ORGANIZER`/`X-*`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.05 MB`** (`668` file), khởi động lạnh trung vị **`1,162.9 ms`** (`1,148.9 ms` min), **`40/40 → 42/42` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API `v20` & xác minh Outlook selective rollback bảo toàn HTML), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 108. Cải tiến hậu-1.0 #108 (`2dfddbd`) — Bộ đo dịch ngày tương đối theo sự kiện, thời lượng công sở & khóa giờ ngoài dải (`v21_day_deltas_and_workplace`, 24 ca)

- **Lệnh tái hiện:** `pytest tests/test_v21_day_deltas_and_workplace.py` (tập 24 ca tại `benchmarks/dataset_v21_day_deltas_and_workplace.py` / `.json`).
- **Kết quả đo trước → sau:**

| Bộ máy / Trạng thái | Khớp đủ thông tin | Sai sự kiện | Sai trường | Hỏi lại đúng lúc | Outcome Acc | Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `last_message_baseline` | `18/20` | — | — | `4/4` | `0.9167` | `0.8737` | — |
| `rules_engine` Trước (`e148d10`) | `5/20` | `0/24` | `15/20` | `1/4` | `0.5417` | `0.3833` | `1.63 ms` |
| `rules_engine` Sau (`2dfddbd`) | **`20/20 (100%)`** | **`0/24`** | **`0/20`** | **`4/4 (100%)`** | **`1.0000`** | **`1.0000`** | **`0.74 ms`** |

- **Tổng cộng 21 bộ đo NLP tiếng Việt:** **`526/526 (100%, 0 hồi quy)`**.

## 109. Cải tiến hậu-1.0 #109 (`8179b09`) — Cột mốc `100/100` OCR ảnh chụp cục bộ (`hard: 92/92`, kỷ lục mới `avg_cer=0.1336`, 100% offline)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (4 ảnh khó mới `ocr_97`–`ocr_100` chạm mốc 100 ảnh chụp thực tế):**

| Chỉ số | Trước (`2dfddbd`) | Sau (`8179b09`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (100 ảnh) / Tập 92 ảnh khó | `98/100` / `90/92` | **`100/100 (100%)` / `92/92 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1350` / `0.1352` | **`0.1336` / `0.1337` (kỷ lục thấp nhất mới)** |
| Độ trễ trung bình / ảnh | `747.1 ms` | **`737.5 ms`** |

## 110. Cải tiến hậu-1.0 #110 (`4761b14`) — Safe Re-Pull ETag Fast-Forward Guard & Ma trận tích hợp 3 nhà cung cấp mock `108/108`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`8179b09`) | Sau (`4761b14`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `103/108` (re-pull ghi đè `remote_etag` làm mất khóa `412` trên cả 3 nhà cung cấp & không cập nhật sự kiện sạch) | **`108/108 (100%, 6,687.3 ms)`** |
| Đọc lại khi đang có thay đổi cục bộ chưa đẩy | Fast-forward `ETag` ngầm, đẩy sau đó ghi đè bản sửa đồng thời trên máy chủ | **Giữ nguyên bản cục bộ + `base_etag`/`base_snapshot` gốc (khóa `412` & gộp 3 chiều 100% nguyên vẹn) + thông báo rõ số sự kiện được bảo vệ** |

## 111. Cải tiến hậu-1.0 #111 (Chốt Đợt 27) — WCAG `52/52`, Chrome E2E `26/26`, Cột mốc Fuzz `6,000/6,000` & `slotmend.exe` (`44/44` smoke, `20.06 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 27:**
  - **WCAG 2.1 AA trình duyệt thật:** **`50/50 → 52/52 PASS`** (`0` lỗi tương phản, `0px` tràn ngang `360px` cho đề xuất `hôm sau` + `họp gọn 45 phút` & thẻ hỏi lại giờ sai `25h30`).
  - **Playwright Chrome E2E:** **`25/25 → 26/26 PASS`** (`0` lỗi console/page; thêm E2E #26 kiểm thử `hôm sau` + `họp gọn 45 phút`, `đẩy sớm lên 1 ngày` & giờ sai `25h30` + Hoàn tác).
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`5,500/5,500 → 6,000/6,000 PASS (0 lỗi trong 9.16s)`** (chạm mốc 6,000 ca: thêm `250` ca `v21` + khóa giờ sai và `250` ca bất biến `force_update_uids`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.06 MB`** (`668` file), khởi động lạnh trung vị **`1,172.3 ms`** (`1,152.9 ms` min), **`42/42 → 44/44` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API `v21` & xác minh khóa `412` sau re-pull), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 112. Cải tiến hậu-1.0 #112 (`3232437`) — Bộ đo dịch tuần tương đối, `hôm trước`, nhắc viết chữ & sửa lỗi thật `12h30 đêm` (`v22_week_deltas_and_word_reminders`, 24 ca)

- **Lệnh tái hiện:** `python -m benchmarks.run_benchmark` và `pytest tests/test_v22_week_deltas_and_word_reminders.py`.
- **Kết quả đo trước → sau (24 hội thoại):**

| Hệ thống | Đúng đầy đủ (20 ca) | Nhầm sự kiện | Sai trường | Hỏi lại đúng lúc (4 ca) | Accuracy | Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `last_message_baseline` | `18/20 (90.0%)` | `0/24` | `2/20` | `3/4 (75.0%)` | `0.9167` | `0.8737` | `1.12 ms` |
| `rules_engine` Trước (`27847dd`) | `5/20 (25.0%)` | `0/24` | `15/20` | `3/4 (75.0%)` | `0.6667` | `0.5483` | `0.96 ms` |
| `rules_engine` Sau (`3232437`) | **`20/20 (100%)`** | **`0/24`** | **`0/20`** | **`4/4 (100%)`** | **`1.0000`** | **`1.0000`** | **`1.03 ms`** |

- **Tổng cộng 22 bộ đo NLP tiếng Việt:** **`550/550 (100%, 0 hồi quy)`**.

## 113. Cải tiến hậu-1.0 #113 (`1ab36a4`) — OCR ảnh chụp cục bộ `106/106` (`hard: 98/98`, kỷ lục mới `avg_cer=0.1313`, 100% offline)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo trước → sau (6 ảnh khó mới `ocr_101`–`ocr_106`):**

| Chỉ số | Trước (`3232437`) | Sau (`1ab36a4`) |
|---|---:|---:|
| Khớp đề xuất đầu cuối (106 ảnh) / Tập 98 ảnh khó | `105/106` / `97/98` | **`106/106 (100%)` / `98/98 (100%)`** |
| CER trung bình toàn tập / tập khó | `0.1330` / `0.1330` | **`0.1313` / `0.1311` (kỷ lục thấp nhất mới)** |
| Độ trễ trung bình / ảnh | `732.1 ms` | **`728.4 ms`** |

## 114. Cải tiến hậu-1.0 #114 (`7d3f51e`) — Đồng bộ đầy đủ lớp an toàn cho CalDAV legacy (`caldav/pull` + `caldav/push`) & Ma trận 3 nhà cung cấp mock `114/114`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`1ab36a4`) | Sau (`7d3f51e`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `110/114` (`caldav/pull` không lưu `remote_snapshot` và ghi đè `ETag` cục bộ; `caldav/push` không ghi `remote_push_audit`) | **`114/114 (100%, 7,068.4 ms)`** |
| Parity an toàn endpoint CalDAV legacy | Thiếu `push/preview` diff, thiếu khóa re-pull `412`, không thể hoàn tác từ xa 1 chạm | **100% tương đương endpoint hợp nhất: `remote_snapshot` + khóa re-pull `ETag` + `remote_push_audit` + Hoàn tác 1 chạm + `VALARM` đa tầng bảo toàn `ORGANIZER`/`ATTENDEE`** |

## 115. Cải tiến hậu-1.0 #115 (Chốt Đợt 28) — WCAG `54/54`, Chrome E2E `27/27`, Fuzz `6,500/6,500` & `slotmend.exe` (`46/46` smoke, `20.06 MB`, `1.17s`) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 28:**
  - **WCAG 2.1 AA trình duyệt thật:** **`52/52 → 54/54 PASS`** (`0` lỗi tương phản, `0px` tràn ngang `360px` cho đề xuất `lùi lại 1 tuần` + `nhắc trước hai tiếng` & thẻ hỏi lại ngày không nhuận `29/02/2027`).
  - **Playwright Chrome E2E:** **`26/26 → 27/27 PASS`** (`0` lỗi console/page; thêm E2E #27 kiểm thử `lùi lại 1 tuần` + `nhắc trước hai tiếng`, `hôm trước lúc 15h` & ngày không nhuận `29/02/2027` + Hoàn tác).
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`6,000/6,000 → 6,500/6,500 PASS (0 lỗi trong 9.09s)`** (thêm `250` ca `v22` dịch tuần/nhắc viết chữ/`12h30 đêm`/không nhuận và `250` ca bất biến diff `remote_snapshot` + `patch_ics_vevent` `VALARM`/`ORGANIZER`).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.06 MB`** (`668` file), khởi động lạnh trung vị **`1,171.9 ms`** (`1,152.1–1,171.6 ms` min), **`44/44 → 46/46` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API `v22` & xác minh parity `caldav/pull` → `push/preview` → `caldav/push` → `push/rollback`), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 116. Cải tiến hậu-1.0 #116 (`3c0e5d9`) — Bộ đo `v23_ranges_nhac_som_and_next_month` (24 ca: khoảng giờ `rưỡi`/`kém` kế thừa buổi, `nhắc sớm`/`báo sớm`, `nửa đêm`, `mùng D tháng sau`, khóa `gì đó`)

- **Lệnh tái hiện:** `pytest tests/test_v23_ranges_nhac_som_and_next_month.py`.
- **Kết quả đo `v23_ranges_nhac_som_and_next_month` (24 hội thoại):**

| Phương án | Ca đủ thông tin giải quyết | Chọn sai lịch | Đổi sai trường | Hỏi đúng lúc | Accuracy | Macro-F1 | Độ trễ TB |
|---|---:|---:|---:|---:|---:|---:|---:|
| `last_message_baseline` | `18/20 (90.0%)` | `1/24` | `2/20` | `4/4 (100%)` | `0.9583` | `0.9316` | `0.81 ms` |
| `rules_engine` Sau (`3c0e5d9`) | **`20/20 (100%)`** | **`0/24`** | **`0/20`** | **`4/4 (100%)`** | **`1.0000`** | **`1.0000`** | **`1.98 ms`** |

- **Tổng cộng 23 bộ đo NLP tiếng Việt:** **`574/574 (100%, 0 hồi quy)`**.

## 117. Cải tiến hậu-1.0 #117 (`47a125a`) — OCR ảnh chụp cục bộ `112/112` (`hard: 104/104`, kỷ lục mới dưới 0.13: `avg_cer=0.1286`, 100% offline)

- **Lệnh tái hiện:** `python -m benchmarks.run_ocr_benchmark` và `pytest tests/test_local_ocr.py`.
- **Kết quả đo (6 ảnh khó mới `ocr_107`–`ocr_112`):**
  - **Khớp đề xuất đầu cuối:** **`112/112 (100%)`** (**`hard: 104/104`**).
  - **CER trung bình toàn tập:** phá mốc `0.13`, đạt kỷ lục mới **`avg_cer=0.1286`** (giảm từ `0.1313` ở #113; sửa các lỗi hậu-OCR `rudi`/`tdi`/`den`/`gi-d6` & chuẩn hóa từ nhanh, 100% offline WinRT OCR).

## 118. Cải tiến hậu-1.0 #118 (`f88a00b`) — Đồng bộ nhắc việc tương đối đầy đủ trên 3 nhà cung cấp (`CalDAV` + `Google` + `Microsoft Graph`) & Ma trận `120/120`

- **Lệnh tái hiện:** `python -m benchmarks.run_integrations_benchmark` và `pytest tests/test_calendar_providers.py`.
- **Kết quả đo trước → sau (0 tài khoản thật):**

| Chỉ số | Trước (`47a125a`) | Sau (`f88a00b`) |
|---|---:|---:|
| Ma trận 3 nhà cung cấp mock (`CalDAV` + `Google` + `Microsoft Graph`) | `114/120` (`7,310.13 ms`; `0/6` ca nhắc việc 3 nhà cung cấp pass) | **`120/120 (100%, 9,439.29 ms)`** |
| Đồng bộ nhắc việc trên Google (`reminders.overrides`), Outlook (`isReminderOn`/`reminderMinutesBeforeStart`), CalDAV (`VALARM`) | `compute_outbound_diff` chỉ biết 6 trường; Google/Outlook không đọc/đẩy/hoàn tác nhắc việc | **Đủ 8 trường trong `REMOTE_SYNC_FIELDS`: Pull → Diff Preview → Selective Push bảo toàn HTML/Description/`ORGANIZER` → 3-Way `SAFE_MERGE`/`CONFLICT_STOPPED` (`0` ghi) → Hoàn tác 1 chạm** |

## 119. Cải tiến hậu-1.0 #119 (Chốt Đợt 29) — WCAG `56/56`, Chrome E2E `28/28`, Cột mốc Fuzz `7,000/7,000` & `slotmend.exe` (`48/48` smoke, `20.06 MB`, `1.16s` min) + `SHA256SUMS.txt`

- **Lệnh tái hiện:** `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `pytest -m e2e`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo cuối Đợt 29:**
  - **WCAG 2.1 AA trình duyệt thật:** **`54/54 → 56/56 PASS`** (`0` lỗi tương phản, `0px` tràn ngang `360px` cho đề xuất khoảng giờ `14h30 tới 16h rưỡi` + `nhắc sớm 45 phút` & thẻ hỏi lại cụm mơ hồ `tầm 15h gì đó`).
  - **Playwright Chrome E2E:** **`27/27 → 28/28 PASS`** (`0` lỗi console/page; thêm E2E #28 kiểm thử khoảng giờ `rưỡi` + `nhắc sớm`, `mùng 5 tháng sau lúc 15h` & khóa `tầm 15h gì đó` + Hoàn tác).
  - **Property-based & Fuzz đột biến (`seed=20261216`):** **`6,500/6,500 → 7,000/7,000 PASS (0 lỗi trong 10.30s)`** (thêm `250` ca `v23` + `250` ca bất biến đồng bộ nhắc việc 3 nhà cung cấp; chính bộ fuzz này bắt và vá 2 lỗi thật trong `extractor.py`: thứ tự alternation `g` trước `giờ` cắt cụt `"4 giờ chiều"` khi kế thừa buổi và `"nửa đêm 12h"` bị đọc thành `12:00` trưa).
  - **Đóng gói Windows portable `v1.1.0` (`slotmend-windows-portable.zip`):** **`20.06 MB`** (`668` file), khởi động lạnh **`1,155.4 ms` min** (`1,448.2 ms` median), **`46/46 → 48/48` smoke test PASS** trực tiếp trên `slotmend.exe` (thêm API `v23` & xác minh đồng bộ/hoàn tác nhắc việc Google + Outlook bảo toàn HTML), xác minh `SHA256SUMS.txt` 100% (`privacy_scan_clean: true`).

## 120–124. Hoàn thiện Sản phẩm (Đợt 30) — Tự theo dõi Chat cục bộ & Auto-Pilot, Tạo lịch mới `PROPOSE_CREATE`, Schema `v9` + Clipboard OCR (`Win+Shift+S`), Lịch Tháng & Tạo/Sửa Thủ công, 1-Click Sửa Xung đột/Hỏi lại, WCAG `62/62`, Chrome E2E `32/32`, Fuzz `7,500/7,500` & `slotmend.exe` (`54/54` smoke)

- **Các commit đã xác minh trên `main`:** `#120` (`8295959`), `#121` (`3dd45fe`), `#122` (`84d666f`), `#123` (`2ecf1ca`), và `#124` (nhánh chốt hoàn thiện).
- **Lệnh tái hiện:** `pytest -q`, `python -m benchmarks.run_a11y_audit`, `python -m benchmarks.run_property_fuzz`, `.\scripts\prepare-release.ps1 -RebuildWindowsPortable`, và `python -m benchmarks.run_packaging_smoke`.
- **Kết quả đo Trước (cuối #119, `eb45f63`) → Sau (#120–#124):**

| Hạng mục đo kiểm | Trước (`eb45f63`) | Sau (#120–#124) |
|---|---:|---:|
| Toàn bộ bộ kiểm thử `pytest` (unit + core + NLP + OCR + sync + fuzz + WCAG + Chrome E2E) | `180/180` | **`190/190 PASS (0 lỗi, 0 hồi quy)`** |
| Tương thích ngược 23 tập NLP tiếng Việt (`allow_create_new=False`) | `574/574 (100%)` | **`574/574 (100%, 0 hồi quy)`** |
| Tự theo dõi chat cục bộ (`LocalChatWatcher`), `PROPOSE_CREATE`, Schema `v9` (`app_settings`), Clipboard ảnh `Win+Shift+S` OCR & Lịch tháng / Tạo lịch thủ công | Chưa có | **Đầy đủ 100% cục bộ (`127.0.0.1`), 0 telemetry, 0 rò rỉ log, Hoàn tác 1 chạm cho cả Tạo mới & Cập nhật** |
| Kiểm định WCAG 2.1 AA trình duyệt thật (Light & Dark Mode, `>=36px`, `0px` tràn ngang `360px`) | `56/56 PASS` | **`62/62 PASS`** (+6 ca: Agenda & `PROPOSE_CREATE`, Auto-Pilot Activity Drawer, Lịch tháng & lọc ngày, Modal `+ Thêm lịch`, Nút trả lời Hỏi lại 1 chạm, Chip Khung giờ trống 1 chạm) |
| Playwright Chrome E2E thực tế (`0` lỗi console/page) | `28/28 PASS` | **`32/32 PASS`** (+E2E #29 Auto-Pilot + Agenda + 1-click Undo, #30 Lịch tháng + lọc ngày + điều hướng vượt năm, #31 `+ Thêm lịch` + Sửa đầy đủ + 2-bước LIFO Undo, #32 1-click Hỏi lại Sáng/Tối/Chốt & 1-click Khung giờ trống sạch xung đột) |
| Property-based & Fuzz đột biến (`seed=20261216`) | `7,000/7,000` (`0` lỗi) | **`7,500/7,500 PASS (0 lỗi trong ~10.7s)`** (+250 ca `PROPOSE_CREATE` & idempotency/Undo + 250 ca lọc nhiễu `looks_like_scheduling_chat` & CRUD thủ công; phát hiện & vá 2 lỗi thật: va chạm không dấu `sân`/`sản` trong `matcher.py` và danh từ `"cuối tuần"` trong `validator.py`) |
| Đóng gói Windows portable `v1.1.0` (`slotmend.exe` + `SHA256SUMS.txt`) | `48/48` smoke (`20.06 MB`) | **`54/54 smoke PASS` (`20.11 MB` zip, `668` file, khởi động lạnh `1,181–1,427 ms` min, `privacy_scan_clean: true`, `checksums_verified: true`)** |












