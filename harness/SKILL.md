# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh theo cấu trúc WAI-ARIA (KHÔNG đếm `screen_index`):**
  - Thứ tự các phòng có thể đảo giữa các đề và bản biến thể. Nhận diện khu vực đang đứng qua ô đặc trưng (`autocomplete="one-time-code"`, `type="password"`), tiêu đề phòng hiện tại (heading), rồi tới cụm điều khiển đang mở; bỏ qua nhãn các cánh cửa dẫn sang phòng kế tiếp.
- **Thao tác cận cảnh & Hộp thoại (`in_dialog=true`):**
  - Khi xuất hiện hộp thoại nổi (`in_dialog=true`), đọc và đóng hộp thoại trước khi thao tác các phần tử nền.
  - Khi đang mở tấm cận cảnh một đồ vật, bấm `"Cất lại: ..."` để đóng hẳn tấm cận cảnh hiện tại trước khi mở đồ vật khác.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Chỉ đọc tiến độ khách quan từ hệ thống; không tự suy diễn phòng đã qua, không đánh đồng một thao tác lỗi với toàn bộ căn phòng.
  - `<unverified_hypotheses>`: Dữ kiện mới quan sát (như mã tem `LC-XX` đọc trên gáy sách trước khi mở hộp khóa đồng) chỉ là giả thuyết, tuyệt đối chưa dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: Chỉ dùng các khóa có trạng thái hợp lệ (bỏ qua mọi mục có `status` là `needs_reverify` hoặc `unverified`). Đội RUA dùng 4 khóa chuẩn: `selected_stamp` (dạng `"LC-<số>"`, chỉ ghi sau khi mở hộp khóa), `wallet_receiver` (tài khoản nhận cọc đọc từ Khay ví), `deposit_amount` (chuỗi chỉ gồm chữ số), và `checkout_form` (giá trị `"ready"`). Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, kiểm tra và điền lại các trường biểu mẫu (`needs_reverify`), đồng thời giữ nguyên dữ kiện bền từ các phòng trước.
- **Thẻ dữ liệu runtime & An toàn hiển thị / Vùng chứa / Mật khẩu:**
  - Luôn đọc đúng ngữ cảnh từ `<delegation>`, `<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`, `<route_and_tools>`, `<room_context>`, `<current_snapshot>`.
  - Không thao tác phần tử ẩn (`opacity < 0.05`). Khi có nhiều nút/ô trùng nhãn, truyền kèm `region` theo `<fieldset><legend>` hoặc khu vực chứa nó.
  - Ô mật khẩu ở nhánh Agent luôn điền đúng chuỗi giữ chỗ `{{VAULT_PASSWORD}}` (không tự bịa mật khẩu).

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa
- **1. Quan sát & Mở biểu mẫu:** Nếu biểu mẫu chưa hiện, bấm mở Trạm kiểm thẻ thành viên. Đọc đúng nhãn `<label>` của từng ô trước khi điền (không đoán thứ tự ô khi form đổi cấu trúc HTML).
- **2. Dữ kiện sử dụng:** Lấy `member_id` và `booking_code` từ `<delegation>`; điền `{{VAULT_PASSWORD}}` vào ô mật khẩu rồi bấm nút gửi form.
  - Có `vision_shelf_result` thì dùng lại. Chỉ dùng `set_lock_wheels` khi đã đọc đủ chữ số đầu và tem của đúng vật phẩm; không xoay tay hay thử mã đoán.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không rời khỏi các URL thuộc `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
- **1. Thứ tự thu thập manh mối:**
  - Mở `Tờ dặn` đọc yêu cầu tìm ấn bản.
  - Mở `Ngăn thẻ đồng`: nếu thẻ mục lục đã hiện sẵn chữ số thì đọc và dùng luôn; **chỉ bấm `"Kéo ngăn thẻ ra"` khi nút này đang hiện trên trang**.
  - Bật đèn bàn chiếu sáng để kệ 6 ấn bản hiện rõ trước khi chọn; nếu ảnh kệ thiếu, không đủ 6 vị trí hoặc chưa rõ thì chọn `wait` để quan sát lại.
- **2. Công cụ thị giác, đọc tem & mở hộp khóa đồng:**
  - `<route_and_tools>` cung cấp tách biệt `visual_triage_shelf_available` và `vision_shelf_result`. **Chỉ gọi `visual_triage_shelf` khi `visual_triage_shelf_available` là `true`** và đang ở bước chọn ấn bản (chưa rút sách đọc tem).
  - Khi đã có **`vision_shelf_result`**, chỉ dùng kết quả đó để rút đúng ấn bản và đọc mã tem `LC-XX` (vẫn là giả thuyết trong `<unverified_hypotheses>` cho tới khi mở được hộp khóa). Một khi đã có tem hoặc đang thao tác ổ khóa đồng, không quay lại chọn lại sách hay gọi lại vision.
  - Mở `Hộp khoá đồng`, ghép **chữ số ngăn thẻ** + **hai chữ số mã tem** thành mã 3 chữ số và **giữ nguyên số `0` ở đầu** (ví dụ ngăn `0` + tem `LC-42` -> `"042"`). **Ưu tiên dùng `set_lock_wheels`** với `code` đủ 3 chữ số (không trộn lẫn bấm xoay tay và `set_lock_wheels`), rồi xác nhận cả 3 bánh số khớp đúng mã trước khi bấm mở chốt khóa đồng.
- **3. Hành động cấm:** Không rút bừa ấn bản khi chưa bật đèn hoặc khi `visual_triage_shelf_available=true` chưa gọi; không mở chốt lặp lại với mã đoán mò.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc quy chế của đúng phiên hiện tại:** Bắt buộc mở đọc cả **Hồ sơ ấn bản** lẫn **Bảng quy chế bảo quản** đang niêm yết trong phòng của lượt chạy này. Tuyệt đối không dùng mốc năm hay công thức cứng từ đề khác.
- **2. Thao tác cụm điều khiển động:** Chọn phương thức bao gói ở `combobox` thứ nhất, chờ hết `aria-busy` rồi mới chọn ngăn tủ phù hợp. Khi bấm kích hoạt, chỉ định rõ `region` theo `<legend>` để chọn đúng khung mở khóa (tránh bấm nhầm khung hủy).
- **3. Hành động cấm:** Không chọn cấu hình bị bảng quy chế hiện tại cấm; không bấm nút khi chưa kiểm tra `region`.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao OTP
- **1. Thu thập thông tin cọc & Điền biểu mẫu:** Nếu có hộp thoại thông báo nổi (`in_dialog=true`), đóng trước. Mở **Khay ví** đọc nguyên văn `wallet_receiver` và `deposit_amount` (chỉ giữ chữ số), sau đó mở Máy thu ngân điền đúng `selected_stamp` (từ `<verified_facts>`), `wallet_receiver` và `deposit_amount`. Chỉ bấm Thanh toán khi biểu mẫu đã hợp lệ (`checkout_form` không ở trạng thái `needs_reverify`).
- **2. Xử lý hậu kiểm sau Submit (tách theo cả `category`/`decision` trong `post_submit_outcome_decision` và UI đang hiện trên trang):**
  - **`AMBIGUOUS_COMMIT` khi giao diện đang hiện hộp 2 nút** *(lúc này form không tồn tại, không tìm điền form; chỉ nhánh này dựa vào kết quả đối soát Bảng sổ giao dịch đủ 5 cột: `order_ref` khớp chính xác `booking_code`, `stamp` là `selected_stamp` đã xác minh, `receiver` là `wallet_receiver`, `amount` là `deposit_amount`, và `status` là `PAID`)*:
    - `PROCEED_TO_OTP`: Khi đủ 5 cột `PAID`, chọn ngay nút nhánh biên lai đã có (`Đã có biên lai — Nhập OTP`).
    - `RETRY_SUBMIT_ONCE`: Khi đối soát xác nhận chưa có dòng `PAID` khớp 5 cột, chọn đúng nhánh thử thanh toán lại **tối đa 1 lần** (`Chưa ghi nhận — Thử thanh toán lại`).
    - `ABORT_ERROR`: Dừng ngay (`done`), không gửi thêm lệnh.
  - **`TRANSIENT_NOT_ACCEPTED` khi giao diện dựng lại form đặt cọc mới** *(không có nút thử lại; đọc lại trường trên form mới)*: điền đầy đủ tất cả trường bắt buộc trên form mới (gồm `selected_stamp`, `wallet_receiver`, `deposit_amount`, cùng `wallet_source` / `return_pledge` nếu hiện) rồi gửi lại **1 lần**, không tìm nút thử lại không tồn tại.
  - **`FIX_FORM_AND_RESUBMIT` (hoặc `FIXABLE_FORM_ERROR`):** Điền lại trường báo lỗi cùng toàn bộ dữ liệu bắt buộc trên biểu mẫu (kể cả `wallet_source` / `return_pledge` nếu hiện) **đúng 1 lượt rồi bấm gửi ngay**; không lặp đi điền lại chỉ vì `aria-invalid` vẫn còn hiển thị trước khi bấm submit.
- **3. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):** Khi thấy ô nhập OTP, dừng mọi thao tác nhập liệu và gọi ngay action **`request_handoff`** trên ref OTP đó. Tuyệt đối không mở trang Điện Thoại (`/my-phone`), không đọc và không tự điền hay gửi mã OTP 6 số.
