"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import unicodedata

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, RefItem, Snapshot, StepContext


def _fold(text: str) -> str:
    """Bỏ dấu tiếng Việt và viết thường để khớp từ khóa ổn định."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[0]
        out.append("d" if base in "đĐ" else base.lower()[:1] or base)
    return "".join(out)


def _collect_signal_text(snapshot: Snapshot, refs: list[RefItem]) -> str:
    parts: list[str] = [str(snapshot.get("text") or "")]
    for a in snapshot.get("alerts") or []:
        parts.append(str(a))
    for s in snapshot.get("statuses") or []:
        parts.append(str(s))
    for r in refs:
        parts.append(str(r.get("name") or ""))
        parts.append(str(r.get("region") or ""))
    return _fold(" ".join(parts))


def _detect_context(snapshot: Snapshot, refs: list[RefItem], signal: str) -> str | None:
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan"
    if any(
        k in signal
        for k in (
            "thu ngan",
            "thanh toan",
            "tai khoan nhan",
            "khay vi",
            "so giao dich",
            "muc coc",
            "dat coc",
            "nguon vi",
        )
    ):
        return "thu_ngan"
    if sum(1 for r in refs if r.get("role") == "combobox") >= 2 or any(
        k in signal
        for k in (
            "khi ap",
            "bao goi",
            "bao quan",
            "tu kinh",
            "quy che",
            "ho so vat pham",
        )
    ):
        return "khi_ap"
    if sum(1 for r in refs if r.get("role") == "img") >= 4 or any(
        k in signal
        for k in (
            "muc luc",
            "an ban",
            "ke sach",
            "gia trung bay",
            "ngan keo",
            "hop khoa",
            "o khoa",
            "banh so",
            "ma tem",
        )
    ):
        return "muc_luc"
    if any(r.get("input_type") == "password" for r in refs) or any(
        k in signal for k in ("tien sanh", "tram kiem the", "ma dat cho", "ma thanh vien")
    ):
        return "tien_sanh"
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`."""
    refs = snapshot.get("refs") or []
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_invalid = any(r.get("aria_invalid") for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    signal = _collect_signal_text(snapshot, refs)
    context_id = _detect_context(snapshot, refs, signal)
    escalate = failures >= 2 or upgrade_requested

    # 1. Kệ 6 ảnh: chỉ bật thị giác khi có nhiều phần tử `role="img"` trên trang
    if len(img_refs) >= 4:
        return {
            "model": cheapest_chat_model(),
            "reasoning_effort": "none",
            "max_output_tokens": 450,
            "temperature": None,
            "send_image": True,
            "use_visual_decision": True,
            "context_id": "muc_luc",
            "subgoal": "đối chiếu lưới ảnh ấn bản bằng công cụ thị giác",
            "reason": "phát hiện nhiều phần tử role=img cần bật gemini-decision-1",
        }

    # 2. Lỗi lặp nhiều lần hoặc agent tự xin nâng bậc -> dùng model mạnh + nạp đầy đủ SKILL.md
    if escalate:
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "medium",
            "max_output_tokens": 900,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": None,
            "subgoal": "gỡ lỗi và xác minh lại điều kiện sau thất bại",
            "reason": "nâng bậc lên gemini-3.8-flash khi consecutive_failures>=2 hoặc upgrade_requested",
        }

    # 3. Khu vực thu ngân / OTP / cảnh báo / form báo lỗi: cần suy luận chặt và tránh phạt
    if context_id == "thu_ngan":
        if has_alert or has_otp_input or has_invalid or "so giao dich" in signal:
            return {
                "model": "gemini-3.5-flash-lite",
                "reasoning_effort": "low",
                "max_output_tokens": 700,
                "temperature": None,
                "send_image": False,
                "use_visual_decision": False,
                "context_id": "thu_ngan",
                "subgoal": "đối soát thu ngân, xử lý cảnh báo hoặc bàn giao OTP an toàn",
                "reason": "bước thu ngân nhạy cảm có alert/OTP/sổ giao dịch -> dùng gemini-3.5-flash-lite",
            }
        return {
            "model": "gemini-3.1-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 600,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": "thu_ngan",
            "subgoal": "thu thập thông tin ví cọc và điền biểu mẫu thanh toán",
            "reason": "bước thu ngân thường -> dùng gemini-3.1-flash-lite cân bằng chi phí",
        }

    # 4. Khu vực khí áp / quy chế: nhiều ràng buộc combobox & điều kiện động
    if context_id == "khi_ap":
        if sum(1 for r in refs if r.get("role") == "combobox") >= 2 or has_alert:
            return {
                "model": "gemini-3.5-flash-lite",
                "reasoning_effort": "low",
                "max_output_tokens": 700,
                "temperature": None,
                "send_image": False,
                "use_visual_decision": False,
                "context_id": "khi_ap",
                "subgoal": "đối chiếu bảng quy chế và kích hoạt đúng tổ hợp điều khiển",
                "reason": "nhiều combobox/ràng buộc quy chế -> dùng gemini-3.5-flash-lite",
            }
        return {
            "model": "gemini-3.1-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 550,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": "khi_ap",
            "subgoal": "đọc hồ sơ vật phẩm và quy chế bảo quản của phiên",
            "reason": "đọc quy chế/hồ sơ -> dùng gemini-3.1-flash-lite",
        }

    # 5. Nếu có cảnh báo bất ngờ ngoài các bối cảnh trên
    if has_alert or has_invalid:
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 700,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "kiểm tra cảnh báo và khôi phục trạng thái hợp lệ",
            "reason": "xuất hiện alert hoặc aria_invalid -> nâng lên gemini-3.5-flash-lite",
        }

    # 6. Tiền sảnh / mục lục dạng chữ / điều hướng đơn giản -> model chat rẻ nhất
    return {
        "model": cheapest_chat_model(),
        "reasoning_effort": "none",
        "max_output_tokens": 450,
        "temperature": None,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "đọc manh mối và thao tác điều hướng cơ bản",
        "reason": "bước đơn giản -> dùng model chat rẻ nhất với reasoning=none",
    }
