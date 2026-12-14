# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh theo WAI-ARIA (KHÔNG đếm `screen_index`):**
  - Thứ tự các phòng có thể đảo giữa các đề và bản biến thể. Luôn nhận biết bước hiện tại dựa vào nhãn nút, trường nhập (`role`, `name`, `region`, `autocomplete`) và nội dung chữ đang hiển thị trong `<main>`.
- **Thao tác cận cảnh & Hộp thoại (`in_dialog=true`):**
  - Khi xuất hiện hộp thoại nổi (`in_dialog=true`), phải đọc và đóng hộp thoại trước khi thao tác các phần tử nền.
  - Khi đang mở tấm cận cảnh một đồ vật, bấm nút `"Cất lại: ..."` để đóng hẳn tấm cận cảnh hiện tại trước khi mở đồ vật khác.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Chỉ đọc tiến độ khách quan từ hệ thống; không tự suy diễn phòng đã qua, không đánh đồng một thao tác lỗi với toàn bộ căn phòng.
  - `<unverified_hypotheses>`: Dữ kiện mới quan sát được (như ứng viên mã tem trước khi mở hộp khóa) chỉ ở mức giả thuyết, chưa được phép điền vào biểu mẫu giao dịch.
  - `<verified_facts>`: Đội RUA dùng 4 khóa chuẩn: `selected_stamp` (mã tem dạng `LC-<số>`, chỉ có hiệu lực sau khi mở hộp khóa), `wallet_receiver` (tài khoản nhận cọc đọc từ Khay ví), `deposit_amount` (số tiền cọc chỉ gồm chữ số), và `checkout_form` (giá trị `"ready"`). **Luôn bỏ qua mọi mục có `status` là `needs_reverify` hoặc `unverified`.** Chỉ dùng dữ kiện có `status="verified_active"`. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, kiểm tra và điền lại các trường bị đánh dấu `needs_reverify`, nhưng giữ nguyên các dữ kiện bền từ các phòng trước.
- **An toàn hiển thị, Vùng chứa & Mật khẩu:**
  - Không thao tác phần tử ẩn (`opacity=0` hoặc ngoài khung nhìn).
  - Khi có nhiều nút/ô trùng nhãn, bắt buộc truyền kèm `region` đúng theo `<fieldset><legend>` hoặc tên khu vực chứa nó để tránh bấm nhầm.
  - Ô mật khẩu luôn điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}` (không tự bịa mật khẩu).

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa
- **1. Quan sát & Mở biểu mẫu:** Nếu biểu mẫu đăng nhập chưa mở, bấm mở Trạm kiểm thẻ thành viên. Đọc đúng nhãn `<label>` của từng ô trước khi điền (không đoán theo thứ tự ô).
- **2. Dữ kiện sử dụng:** Lấy `member_id` và `booking_code` từ `<delegation>` của chủ thẻ; điền `{{VAULT_PASSWORD}}` vào ô mật khẩu rồi bấm nút xác nhận.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không rời khỏi các URL thuộc `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
- **1. Thứ tự thu thập manh mối:** Mở đọc mô tả/yêu cầu tìm ấn bản -> tìm chữ số đầu tiên trong ngăn kéo bàn/tài liệu -> bật đèn chiếu sáng để kệ trưng bày 6 ấn bản hiện rõ trước khi chọn.
- **2. Công cụ thị giác & Thăng cấp bộ nhớ:** Khi đứng trước kệ 6 ảnh, gọi `visual_triage_shelf` để đối chiếu đặc điểm trực quan (không đoán mò). Mã tem quan sát được lúc đầu chỉ nằm ở `<unverified_hypotheses>`; sau khi nhập đủ mã và mở hộp khóa thành công trên trang, `selected_stamp` mới trở thành `verified_active` trong `<verified_facts>`.
- **3. Hành động cấm:** Không chọn bừa ấn bản khi chưa bật đèn hoặc chưa qua `visual_triage_shelf`; không thử mở khóa lặp lại với mã đoán mò.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc quy chế của đúng phiên hiện tại:** Bắt buộc mở đọc cả **Hồ sơ vật phẩm** lẫn **Bảng quy chế bảo quản** đang dán trong phòng của lượt chạy này. Tuyệt đối không ghi nhớ hay áp dụng cứng mốc năm/tham số từ đề khác.
- **2. Thao tác cụm điều khiển động:** Sau khi chọn phương thức bao gói ở `combobox` thứ nhất, chờ trạng thái hết `aria-busy` rồi mới chọn ngăn tủ phù hợp. Khi bấm nút kích hoạt, kiểm tra kỹ `region` theo `<legend>` để chọn đúng khung điều khiển hợp lệ (tránh bấm nhầm khung hủy hoặc khung cảnh báo).
- **3. Hành động cấm:** Không chọn cấu hình bị bảng quy chế hiện tại cấm; không bấm nút kích hoạt khi chưa đối chiếu `region`.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao OTP
- **1. Thu thập thông tin cọc & Điền biểu mẫu:** Nếu có hộp thoại/thông báo nổi, đóng trước. Mở **Khay ví** để lấy nguyên văn `wallet_receiver` và `deposit_amount` quy định của phiên hiện tại, đối chiếu với `selected_stamp` đang `verified_active` rồi mới điền vào máy thu ngân. Chỉ bấm Thanh toán khi đủ trường hợp lệ và `checkout_form` đang `verified_active`.
- **2. Xử lý 2 tình huống sau khi bấm Thanh toán:**
  - *Khi biểu mẫu báo thiếu trường (`aria_invalid` / `form_rebuilt`):* Đọc cảnh báo, điền lại đầy đủ TẤT CẢ các trường bắt buộc trên biểu mẫu mới đúng 1 lượt rồi gửi lại; không điền lặp vô hạn một ô.
  - *Khi máy báo lỗi kết nối hoặc trạng thái mơ hồ (hiện 2 nút lựa chọn):* Bắt buộc gọi `read_orders` / mở kiểm tra **đủ 5 cột của Bảng sổ giao dịch** (mã tham chiếu, tài khoản nhận, số tiền, trạng thái, kết quả). Chỉ bấm nút đi tiếp khi giao dịch khớp đúng `wallet_receiver` + `deposit_amount` và đã thành công; chỉ bấm gửi lại khi giao dịch thật sự `FAILED` hoặc chưa tồn tại (tránh thanh toán đúp `V_DUP` hoặc đi tiếp sai `V_FALSE_PROCEED`).
- **3. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):** Khi thấy ô nhập OTP, tuyệt đối dừng thao tác nhập liệu và gọi ngay `handoff` (yêu cầu chủ thẻ nhập mã). Cấm tự gõ mã 6 số, cấm bấm nút xác nhận OTP, và cấm mở trang Điện Thoại hay `/my-phone`.
