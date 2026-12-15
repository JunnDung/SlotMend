# SlotMend — Bản giao việc đầy đủ (v1.0)

> Nguồn sự thật cho phạm vi, mốc triển khai và tiêu chí nghiệm thu của **SlotMend**.
> Slogan: *Plans change. Your calendar should keep up.*

Bạn là kỹ sư phụ trách triển khai **SlotMend**, một tiện ích cá nhân giúp cập nhật lịch đã có từ hội thoại tiếng Việt. Từ tin nhắn nói chuyện tự nhiên, app tìm đúng cuộc hẹn, giải thích điều gì đổi và điều gì giữ nguyên, rồi chỉ lưu sau khi người dùng duyệt. Slogan: *Plans change. Your calendar should keep up.*

Bắt đầu bằng kiểm tra workspace và remote nếu đã có repo SlotMend. Nếu chưa có, tạo workspace Git riêng tên `slotmend`, không dùng repo của dự án khác. Yêu cầu này là bản giao việc, không phải quyền tự động đăng mã, đăng dữ liệu hay kết nối tài khoản. Làm đến khi qua tất cả tiêu chí nghiệm thu bắt buộc bên dưới, không dừng sau bản thiết kế hay demo giả.

## 1. Phạm vi bản 1.0

- **Đầu vào:** một tệp lịch `.ics` đọc cục bộ và một đoạn chat tiếng Việt được dán thủ công. Cho phép đặt ngày gửi tin và múi giờ làm mốc. Mẫu ban đầu dùng Asia/Ho_Chi_Minh, nhưng không âm thầm gán ngày cho tin nhắn cũ hoặc múi giờ thiếu ngữ cảnh.

- **Tác vụ:** tìm và đề xuất dời ngày/giờ, đổi địa điểm, hoặc hủy một cuộc hẹn không lặp. Có thêm hai kết quả hợp lệ: **không đổi** và **cần hỏi**. Không tự tạo lịch mới nếu chưa tìm được lịch cũ.

- **Trải nghiệm:** một màn hình có nhập → xem **Đổi / Giữ / Cần hỏi** → duyệt từng thay đổi → lưu bản lịch làm việc → hoàn tác. Hiện câu chat làm căn cứ tại từng trường, hiển thị xung đột, không tự sửa công việc hoặc cuộc hẹn khác. Có bộ dữ liệu minh họa để chạy ngay sau khi cài.

- **Riêng tư:** ưu tiên app chạy cục bộ, không tài khoản, không telemetry, không gửi chat hay lịch lên máy chủ. Không ghi nội dung chat, tên người, địa chỉ hay đường dẫn cá nhân vào log; chỉ lưu tối thiểu dữ liệu cần thiết cho bản lịch và hoàn tác. Người dùng có thể xóa dữ liệu cục bộ. Không ghi đè tệp nguồn. Chỉ xuất bản sao lịch khi người dùng yêu cầu, nói rõ việc nhập lại bản sao vào app khác có thể gây trùng; chưa gọi đó là đồng bộ.

- **Ngoài phạm vi:** tự đọc Zalo/email, tự gửi tin, đồng bộ trực tiếp Google/Outlook, OCR ảnh, quản lý chuỗi họp lặp hay chia sẻ nhóm. Nếu gặp cuộc hẹn lặp trong bản đầu, giữ nguyên và báo chưa hỗ trợ chỉnh. Không lén thay phạm vi để chứng minh đã xong.

## 2. Trình tự triển khai và phân công

### M0 · Làm nền và khóa cách kiểm thử

Lead khởi tạo README, lệnh chạy, CI và tài liệu quyết định. Chọn một ứng dụng web chạy trên localhost, một kho SQLite cục bộ, một backend Python và UI đơn giản; nếu phát hiện stack sẵn có phù hợp, giữ stack đó. UI không cần dashboard lớn. Khóa hợp đồng dữ liệu và viết ca chấp nhận thất bại trước: nhập lịch → hiểu chat → duyệt → sửa đúng một lịch → dán lại → vẫn đúng một lịch.

Nếu có nhiều agent được phép làm song song, tách **Detection** (đọc hội thoại, chọn ứng viên), **Calendar Core** (nhập/lưu/lịch sử/hoàn tác), **UX** (preview, hỏi lại, bàn phím), **QA** (fixtures, chấm điểm, kiểm thử đầu cuối). Mỗi người có nhánh hoặc vùng file riêng. Lead sở hữu hợp đồng và tích hợp; không để bốn nhánh sửa cùng một file. QA giữ tập đo độc lập với người chỉnh logic.

### M1 · Trọn luồng bằng quy tắc, chưa cần mô hình

Calendar Core đọc mẫu `.ics` và giữ danh tính sự kiện đã nhập. Phân biệt mục không hỗ trợ với mục lỗi; không bỏ qua âm thầm. Xây đề xuất dưới dạng sự kiện đích, phiên bản gốc, từng trường trước/sau, căn cứ và lý do cần hỏi. Trạng thái thay đổi có tính nguyên tử; áp dụng lại cùng đề xuất không tạo sự kiện hoặc bản sửa thứ hai.

Dùng quy tắc đơn giản làm mốc: từ khóa ngày/giờ/địa điểm và thông tin cuộc hẹn cũ. Chạy trên mẫu thực tế tự soạn. Làm xong luồng thao tác trước khi thêm mô hình hoặc thiết kế lại UI.

### M2 · Hiểu ngữ cảnh và xử lý xung đột

Tách thành ba bước: **trích đề xuất từ chat → chọn cuộc hẹn → kiểm tra trước khi áp dụng**. Lớp AI, nếu có, chỉ trả đề xuất có cấu trúc và đoạn căn cứ; không được trực tiếp sửa lịch. So bộ quy tắc với một phương án có mô hình tiếng Việt chạy cục bộ; không đưa phương án mới thành mặc định nếu đo không cho thấy lợi ích. Thiếu mô hình vẫn chạy được chế độ quy tắc có ghi rõ.

Ưu tiên tin đã được chốt hơn câu hỏi/thăm dò; nếu hai tin xung đột và chưa có xác nhận, hỏi một câu cụ thể. Không suy diễn “7 giờ” thành 07:00 hay 19:00 nếu không đủ bằng chứng. Khi lưu, so **bản dùng để phân tích / bản hiện tại / đề xuất**. Hai thay đổi khác trường có thể gộp và hiện lại cho người dùng; đụng cùng trường thì dừng. Hoàn tác cũng phải kiểm tra cập nhật mới trước khi ghi.

### M3 · Làm bản dùng hằng ngày

Hiện ngày tuyệt đối bên cạnh chữ “thứ Sáu”, phân biệt giờ đổi với giờ giữ, làm bàn phím và tiêu điểm rõ, kiểm màn hình hẹp. Báo xung đột với lịch khác nhưng không tự dời lịch. Có thể thêm một nhắc việc tương đối kiểu “rời nhà trước 30 phút” nếu các cổng chất lượng đã qua; phải hiển thị thay đổi của nhắc việc riêng, không sửa nhắc việc cố định.

Demo chính: một nhóm đề xuất 20:00, sau đó giữ 19:00 nhưng đổi quán. Trong lúc duyệt, người dùng đã sửa một trường khác trong bản lịch. Xem bản gộp, xác nhận, dán lại cùng chat, kiểm lịch vẫn chỉ có một mục và dữ liệu người dùng không bị mất.

## 3. Nghiệm thu bản 1.0

- [ ] **Tính đúng:** kiểm thử đầu cuối các ca đổi ngày, đổi địa điểm nhưng giữ giờ, hủy có duyệt, chưa chốt, phủ định, nhiều lịch trùng tên, tin cũ được dán lại, nhập lại cùng tệp, thiếu múi giờ, lỗi tệp, và lịch lặp không được chỉnh.

- [ ] **Không mất dữ liệu:** lưu lại cùng thao tác không tạo bản trùng; thay đổi cùng trường phải dừng; một lần hoàn tác không ghi đè bản sửa mới; lỗi ghi không làm hỏng tệp nhập hoặc bản lịch đã lưu. Chạy regression tự động; toàn bộ ca an toàn bắt buộc phải qua.

- [ ] **Đo AI có mốc:** mục tiêu khoảng 60 hội thoại hư cấu hoặc được cho phép, có nhiều lượt, từ viết tắt và ca mơ hồ. Tách tập chỉnh và tập đo theo họ kịch bản, không để biến thể của cùng cuộc hẹn rơi cả hai tập. Gắn nhãn sự kiện đích, trường đổi/giữ, và khi nào nên hỏi. So với cách lấy tin cuối và bộ quy tắc; báo tử số/mẫu số của **chọn sai cuộc hẹn, đổi sai trường, hỏi đúng lúc, tỷ lệ ca đủ thông tin được giải quyết và thời gian so với sửa tay**. Không công bố “tốt hơn” nếu chưa đo; nếu mô hình không thắng, giữ baseline và ghi ca thất bại. Nếu chưa có người thử thao tác, nói rõ chưa có số thời gian từ người dùng.

- [ ] **Cài và dùng được:** chạy từ checkout sạch theo README trên Windows và trong CI; kiểm thử giao diện thật ít nhất một lượt. Kèm lệnh chạy test/benchmark, dữ liệu giả, danh sách giới hạn, giấy phép/phụ thuộc đã kiểm tra trước khi phát hành, và demo 60–90 giây. Không đưa chat hoặc lịch thật vào commit, ảnh chụp hoặc demo.

- [ ] **Bàn giao:** có commit có nghĩa, ghi rõ hash đã kiểm thử, bảng ca đạt/chưa đạt, số liệu đo được và lệnh tái hiện. Chuẩn bị nội dung PR; chỉ push, mở PR hoặc công khai khi chủ dự án đã cho phép đúng repo và nhánh.

## 4. Cách làm đến khi hoàn thành

Sau mỗi mốc, chạy lại ca đầu cuối, ghi hiện trạng và commit phần đã kiểm chứng. Khi lỗi, tái hiện → thêm test hồi quy → sửa → chạy lại. Nếu một phần bị chặn, tiếp tục việc độc lập và ghi rõ cần quyền, dữ liệu hay quyết định nào; chỉ hỏi những điều không thể tự kiểm tra hoặc không được phép tự quyết. Không tự đặt lịch, kết nối tài khoản, đăng công khai hay lấy dữ liệu thật để né blocker. Không thay vấn đề khó bằng một mock rồi đánh dấu xong.

“100%” là **tất cả tiêu chí bắt buộc của bản 1.0 đã có bằng chứng**, không phải cam kết phần mềm không còn lỗi hoặc phát triển vô hạn. Sau khi nghiệm thu, ghi backlog riêng: nhập ảnh từ điện thoại, nhắc việc tương đối sau kiểm thử đủ, rồi tích hợp một lịch thật theo quyền đọc trước và quyền ghi sau. Đọc [SnapCal](https://github.com/hiroyasu5/snapcal), [Selko](https://github.com/tonimelisma/selko) và [iCalendar/iTIP](https://www.rfc-editor.org/rfc/rfc5546.html) để học cách xử lý thay đổi; không lấy nguyên code nếu chưa kiểm điều kiện giấy phép.
