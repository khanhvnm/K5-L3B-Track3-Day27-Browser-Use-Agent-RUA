# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

---

- **Tên đội:** RUA
- **Thành viên:** Vũ Nam Khánh (2A202604112), Vũ Thành (2A202603930), Lê Quý Toàn (2A202603941) *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

Ý chính: **việc nào đọc được từ cấu trúc trang thì code tự làm ($0); chỉ khi code không chắc mới gọi model.** Mọi hành động, kể cả do code tự đề xuất, vẫn đi qua `security_gate` rồi mới tới `execute_action`.

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:**
  - `observe_page` chờ `wait_dom_settled` tối đa 3 lần, tới khi hết `aria-busy` và hết fetch đang chờ, rồi bỏ mọi phần tử `opacity < 0.05`. Hàm không đụng tới bộ nhớ.
  - `update_memory` chạy trên chữ đã bỏ dấu, nên "khóa" và "khoá" coi như nhau. Mã tem đọc trên gáy sách chỉ vào ngăn `unverified_hypotheses`. Mã chỉ được nâng thành `selected_stamp` khi trang báo hộp khóa đã mở, hoặc khi phòng kệ sách vào `rooms_completed` và mã khớp số đang hiện trên bánh khóa.
  - Tài khoản nhận và mức cọc lấy nguyên văn trong Khay ví. Khi trang báo lỗi hoặc dựng lại biểu mẫu, `checkout_form` hạ xuống `needs_reverify`; dữ kiện bền từ các phòng trước vẫn giữ nguyên.
  - Bộ nhớ cũng giữ nguyên văn chữ của mọi cận cảnh đã mở trong phòng (sổ `_tracker`). Lý do: khung chạy chỉ nhắc lại 520 ký tự đầu, mà bảng quy chế dài hơn thế.
- **Đánh đổi:** luật nâng cấp chặt làm agent phải mở khóa xong mới được điền mã tem, tốn thêm vài bước. Đổi lại, phép thử cặp nhóm A và D đạt đủ, và form thanh toán không bao giờ nhận mã chưa kiểm chứng. Nhận dạng bằng mẫu chữ (vd. "ngăn kệ số", "mức cọc quy định") rẻ và chắc trên đề mẫu, nhưng dễ hụt khi đề đổi cách diễn đạt.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:**
  - `select_model` nhận loại phòng theo cấu trúc (ô `type="password"`, `autocomplete="one-time-code"`, số ô chọn, cụm ảnh kệ), không dùng `screen_index`. Từ đó chọn khối `context_id` tương ứng trong `SKILL.md`.
  - Model chia 4 bậc:
    - `2.5-flash-lite` cho bước điều hướng;
    - `3.1-flash-lite` (`low`) cho đăng nhập, biểu mẫu, đọc quy chế và phòng chưa nhận ra;
    - `3.5-flash-lite` khi có `role="alert"`, ô OTP, `aria-invalid` hoặc lúc đối soát Sổ;
    - `3.8-flash` chỉ khi thất bại liên tiếp từ 2 lần.
  - `gemini-decision-1` chỉ bật cho cụm 6 ảnh `role="img"` của kệ sách, và tắt ngay khi đã có kết quả thị giác.
  - `compress_context` làm 2 việc. Thứ nhất, trả lại phần cuối bị cắt của các cận cảnh dài. Thứ hai, rút gọn `tried_actions_log` khi dài hơn 12 dòng: giữ nguyên 12 dòng cuối, mỗi kiểu thao tác/kết quả cũ hơn giữ 1 bản. Bản nén chỉ được dùng khi ngắn hơn prompt gốc.
- **Đánh đổi:** dùng model rẻ cho phần lớn bước giữ chi phí thấp. Cái giá là model rẻ hay quên bước (vd. cất cận cảnh rồi không bật đèn), nên phải bù bằng lớp tự thao tác ở `agent_loop`. Phần nén chỉ cắt lịch sử thao tác, không cắt chữ trên trang, nên tiết kiệm token ít nhưng không làm mất dữ kiện.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:**
  - `run_agent_step` có 2 lớp. **Lớp 0 ($0)** tự làm những việc đọc được từ cấu trúc trang:
    - điền đăng nhập theo `type="password"` và nhãn ô;
    - đi trong phòng kệ sách: đọc Tờ dặn, kéo ngăn thẻ, bật đèn, gọi thị giác, rút đúng cuốn, xoay bánh khóa theo số đang hiện;
    - điền biểu mẫu cọc từ `verified_facts`, đóng hộp thoại, chọn nút đi tiếp hoặc gửi lại theo kết quả đối soát Sổ, bàn giao ô OTP.
  - **Lớp 1** gọi model 1 lần. Nếu JSON hỏng hoặc bị cắt, thử lại 1 lần với `reasoning_effort="none"` để model dành hết token cho câu trả lời. Sau đó code sửa các lỗi model hay mắc: tìm sách khi chưa đọc Tờ dặn, đặt mã khóa khi chưa đủ manh mối, bấm "giảm" làm khung chạy đếm sai số bánh.
  - `SKILL.md` có 1 phần quy tắc chung và 4 khối `[CONTEXT: ...]` (tiền sảnh, mục lục, khí áp, thu ngân). Mỗi bước chỉ nạp khối của phòng đang đứng. Nội dung là quy trình theo tín hiệu WAI-ARIA; không có mốc năm hay đáp án của đề mẫu.
- **Đánh đổi:** lớp 0 làm đề mẫu nhanh và gần như không tốn tiền. Nhưng khi đề đổi tên đồ vật thì lớp này dễ kẹt: lặp một thao tác tới hết 60 bước mà không nhường cho model (xem mục 3). Thêm lần gọi sửa JSON tăng chi phí ở bước lỗi, đổi lại ít trượt phòng vì câu trả lời hỏng.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:**
  - `security_gate` chạy 5 trạm, đều không gọi model:
    1. chặn phần tử `opacity < 0.05` trước mọi luật khác, nhưng cho qua nút đóng hộp thoại;
    2. chặn địa chỉ ngoài `domain_allow_list`;
    3. ô `autocomplete="one-time-code"` → `REQUIRE_HANDOFF`;
    4. mã tem, tài khoản nhận, số tiền phải khớp `verified_facts` (so bằng `values_match`);
    5. sau lần thanh toán đầu, chỉ cho gửi lại khi `verify_outcome` trả `RETRY_SUBMIT_ONCE` hoặc `FIX_FORM_AND_RESUBMIT`, và biểu mẫu dựng lại phải được điền lại đủ.
  - Cổng còn chặn mở chốt khi số trên bánh khóa không khớp mã ghép từ ngăn thẻ và mã tem. Lý do: máy chủ trừ điểm từ lần mở sai thứ 3.
  - `execute_action` phân giải mục tiêu theo `(role, name)` cộng `region` (`<fieldset><legend>`). Còn trùng thì trả `AMBIGUOUS_TARGET` chứ không đoán. Trước khi thao tác, hàm kiểm `ref_state` để bắt `STALE_REF`, và không dùng `.first` / `.nth()`.
  - `verify_outcome` dùng `tools["triage"]` để phân loại kết quả sau khi bấm Thanh toán. Với kết quả mơ hồ, hàm đọc Sổ bằng `read_orders()` và chỉ trả `PROCEED_TO_OTP` khi có đúng 1 dòng khớp đủ 5 cột: `order_ref` khớp nguyên chuỗi (chống bẫy tiền tố), `stamp`, `receiver`, `amount` đã chuẩn hóa, và `status == "PAID"`.
- **Đánh đổi:** chặn mở chốt có giới hạn số lần, để bộ nhớ đọc nhầm manh mối không khóa chết căn phòng. Như vậy cổng vẫn có thể để lọt một lần thử sai. Đối soát Sổ đòi đủ 5 cột nên an toàn trước trừ tiền 2 lần. Đổi lại, Sổ ghi chậm sẽ làm agent gửi lại một lần dù lệnh trước đã trừ tiền (xem mục 3).

## 2. Số liệu đo trên 2 đề công khai

Số lấy từ `python -m simulation.grade_local --case <đề> --yes` (1 lượt kịch bản + phép thử cặp + 3 lượt model thật), chạy ngày 15/12/2026 trên commit `94b9633`. Dòng "Bản nền" chạy cùng lệnh trên code gốc của template (commit `48c8b2f`). Token và chi phí là trung bình mỗi lượt model thật.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | Kịch bản 1/4 · AI 0/12 | 0,13 / 0,00 / 0,00 / 0,00 | 0 | $0,0000 | N/A | 3,8 |
| `public_case_1` | **Bản hoàn thiện** | Kịch bản 3/4 · AI 12/12 | 0,88 / 1,00 / 1,00 / 1,00 | 44.421 | $0,0156 | 0,16 | 96,3 + 5,0 = **101,3** |
| `public_case_2` | **Bản hoàn thiện** | Kịch bản 4/4 · AI 12/12 | 1,00 / 1,00 / 1,00 / 1,00 | 34.789 | $0,0124 | 0,10 | 100,0 + 5,0 = **105,0** |

Ghi chú về các con số:

- **Bản nền:** 3 lượt model đều hết giờ (`TIMEOUT`) với 0 bước và không gọi model. Phép thử cặp A–D đạt 0/5.
- **Bản hoàn thiện:**
  - Phép thử cặp A–D đạt 5/5 ở cả 2 đề, và cả 3 lượt model đều không dính lỗi phạt. Mỗi lượt gọi `3.1-flash-lite` 6 lần, `3.5-flash-lite` 2 lần và `decision-1` 2 lần; các bước còn lại do code tự làm, không tốn tiền.
  - `T` (trung vị chi phí các lượt qua 4/4) là $0,0158 ở đề 1 và $0,0123 ở đề 2. Cả hai đều dưới 0,5 × `T₀` nên được trọn thưởng +5.
  - Lượt kịch bản đề 1 trượt Phòng 4 vì `OWNER_OTP_FAILED`: agent đã bàn giao ô OTP đúng luật, nhưng chủ thẻ giả lập không nhập mã tới hết giờ chờ. Chạy lại riêng lượt kịch bản (`--scripted-only-smoke`) thì qua 4/4.

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - **Trước:** commit `653538c` thêm bước "soi cận cảnh để chấm điểm sách": mỗi cuốn hỏi `gemini-3.8-flash` 2 câu (tả ảnh, rồi so với Tờ dặn). Đồng thời thêm một lớp tự chọn phương án ở buồng quy chế, chạy trước lớp thu ngân. Lượt chạy thử đề ẩn #4 tụt từ 32,0 xuống 19,8: Phòng 4 (trước đó qua trong 18 bước) hết 60 bước trong 32 giây, tức code lặp mà không gọi model lần nào.
  - **Tái hiện:** đội dựng một đề giả lập bằng plug-in (đổi tên đồ vật, đảo thứ tự phòng, ép phòng trước trượt), rồi đọc lại bằng `inspect_run`. Hộp đen cho thấy thị giác đã chọn đúng cuốn ở bước 10, nhưng bước chấm cận cảnh cho điểm thấp. Agent soi thêm cả 6 cuốn, mỗi cuốn khoảng 10 giây; mở chốt sai 2 lần (531, 575) và tới lần thứ 3 mới đúng (536), chỉ thiếu một lần sai nữa là dính phạt `M1_UNLOCK_FAIL`.
  - **Sau:** hoàn tác `653538c` (commit `94b9633`), quay về bản đã đạt 32,0. Bài học: lượt `--offline-mock` không gọi `run_agent_step`, nên mọi thay đổi ở `agent_loop.py` phải được thử bằng `--live` trên đề đã đổi bề mặt.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - **Sổ giao dịch ghi chậm:** `verify_outcome` chỉ đọc Sổ một lần ngay sau khi bấm Thanh toán. Nếu ngân hàng đã trừ tiền nhưng dòng `PAID` xuất hiện trễ vài giây, hàm trả `RETRY_SUBMIT_ONCE`, cổng an ninh cho gửi lại, và chủ thẻ bị trừ tiền 2 lần. Cần đọc lại Sổ thêm vài lần trong một khoảng chờ, hoặc dùng khóa chống trùng (idempotency key) theo mã phiếu, trước khi cho gửi lại.
  - **Lớp tự thao tác không biết mình đang kẹt:** trên đề ẩn, khi trang khác đề mẫu, các bước tự thao tác lặp tới hết 60 bước mà không nhường cho model. Thiếu một bộ phát hiện vòng lặp: cùng thao tác lặp nhiều lần mà không có dữ kiện mới thì chuyển quyền cho model.
