"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, RefItem, Snapshot, StepContext

# Bỏ tiền tố số thứ tự phòng trên heading (ví dụ "Màn 1 · Phòng Mục Lục" -> "Phòng Mục Lục").
_HEADING_PREFIX_RE = re.compile(r"^(?:man|phong|buong|chang|screen|room)\s*\d+\s*[·:\-–—.]\s*")
_AX_HEADING_RE = re.compile(r'heading\s+"([^"]+)"', re.IGNORECASE)
# Cửa dẫn sang phòng kế tiếp hoặc liên kết điều hướng không phải tín hiệu phòng đang đứng.
_NAV_REF_RE = re.compile(
    r"^(?:cua\s+(?:go|kinh|chinh|phong|vao|sang|ra)|di\s+sang|mo\s+so\s+giao\s+dich\b)"
)
_NAV_TEXT_LINE_RE = re.compile(r"\bcua\s+(?:go\s+soi\s+kinh|kinh)\s+(?:sang|vao)\b")
# Matcher thô y hệt `runner.py` (`find_refs(snap, r"vị trí \d$", role="img")`, KHÔNG chuẩn hoá NFC hay strip).
_RUNNER_SHELF_IMG_RE = re.compile(r"vị trí \d$", re.IGNORECASE)
_SHELF_IMG_REGION_RE = re.compile(r"\b(?:gia\s+trung\s+bay|ke\s+(?:sach|an\s+ban|trung\s+bay))\b")
_DECOR_IMG_MARKERS = ("trang tri", "decor", "logo", "icon", "banner", "avatar", "hoa van", "khung", "can canh")
_VALID_SLOTS = frozenset({"1", "2", "3", "4", "5", "6"})
# Trần token đầu ra tính CẢ phần suy nghĩ của model. Chạy live thấy riêng phần suy nghĩ đã tới 670 token,
# trần 600-700 làm JSON bị cắt cụt và hỏng cả phòng. Chỉ trả tiền cho token thật sự dùng nên đặt rộng.
_MAX_TOKENS_REASONING = 2500
_MAX_TOKENS_ESCALATE = 4000
_MAX_TOKENS_PLAIN = 800


def _fold(text: str) -> str:
    """Chuẩn hoá NFD, loại bỏ dấu tổ hợp tiếng Việt và viết thường để khớp từ khóa ổn định."""
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "d").lower()


def _is_navigational_ref(ref: RefItem) -> bool:
    role = str(ref.get("role") or "").strip().lower()
    name_f = _fold(str(ref.get("name") or "")).strip()
    if role == "link":
        return True
    if role == "button" and (_NAV_REF_RE.search(name_f) or ("(dang khoa)" in name_f and "sang " in name_f)):
        return True
    return False


def _match_room_phrase(folded_phrase: str) -> str | None:
    cleaned = _HEADING_PREFIX_RE.sub("", folded_phrase.strip())
    if any(k in cleaned for k in ("tien sanh", "kiosk kiem the")):
        return "tien_sanh"
    if any(k in cleaned for k in ("muc luc", "gia trung bay 6 an ban", "ke an ban")):
        return "muc_luc"
    if any(k in cleaned for k in ("khi ap", "buong khi ap")):
        return "khi_ap"
    if any(k in cleaned for k in ("thu ngan", "quay thu ngan")):
        return "thu_ngan"
    return None


def _heading_context(snapshot: Snapshot) -> str | None:
    # Only a room title, not a topic or navigation label that mentions another room.
    def title_context(raw: str) -> tuple[int, str] | None:
        folded = _fold(raw).strip()
        prefix = _HEADING_PREFIX_RE.match(folded)
        title = folded[prefix.end():] if prefix else folded
        for pattern, room in (
            (r"tien sanh\b", "tien_sanh"),
            (r"(?:phong\s+)?muc luc\b", "muc_luc"),
            (r"(?:buong\s+)?khi ap\b", "khi_ap"),
            (r"(?:quay\s+)?thu ngan\b", "thu_ngan"),
        ):
            if re.match(pattern, title):
                return (1 if prefix else 0, room)
        return None

    ax_titles = [m.group(1) for m in _AX_HEADING_RE.finditer(str(snapshot.get("ax_tree") or ""))]
    text_titles = str(snapshot.get("text") or "").splitlines()[:5]
    found = []
    for is_ax, titles in ((True, ax_titles), (False, text_titles)):
        for raw in titles:
            result = title_context(raw)
            if result is not None:
                numbered, room = result
                found.append((2 * numbered + int(is_ax), room))
    if not found:
        return None
    best = max(rank for rank, _ in found)
    rooms = {room for rank, room in found if rank == best}
    return next(iter(rooms)) if len(rooms) == 1 else None


def _has_open_ledger(refs: list[RefItem], body_text_f: str) -> bool:
    if any(_fold(str(r.get("name") or "")).strip().startswith("cat lai: bang so giao dich") for r in refs):
        return True
    if any(r.get("role") in ("table", "columnheader") for r in refs):
        return True
    return "ma phieu" in body_text_f and "tai khoan nhan" in body_text_f and "trang thai" in body_text_f


def _collect_filtered_text(snapshot: Snapshot, control_refs: list[RefItem]) -> str:
    parts: list[str] = []
    for raw_line in str(snapshot.get("text") or "").splitlines():
        line_f = _fold(raw_line)
        if _NAV_TEXT_LINE_RE.search(line_f) or _NAV_REF_RE.match(line_f.strip()):
            continue
        parts.append(line_f)
    for a in snapshot.get("alerts") or []:
        parts.append(_fold(str(a)))
    for s in snapshot.get("statuses") or []:
        parts.append(_fold(str(s)))
    for r in control_refs:
        parts.append(_fold(str(r.get("name") or "")))
        parts.append(_fold(str(r.get("region") or "")))
    return " ".join(parts)


def _detect_context(snapshot: Snapshot, refs: list[RefItem], control_refs: list[RefItem]) -> str | None:
    # 1. Tín hiệu OTP / mật khẩu đang hiện trực tiếp
    if any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in control_refs):
        return "thu_ngan"
    if any(str(r.get("input_type") or "").strip().lower() == "password" for r in control_refs):
        return "tien_sanh"

    # 2. Heading hiện tại (bỏ số thứ tự phòng, chuẩn hoá Unicode)
    heading_ctx = _heading_context(snapshot)
    if heading_ctx is not None:
        return heading_ctx

    # 3. Fallback sang cụm control đặc trưng đang dùng (đã lọc bỏ cửa dẫn đi)
    ctrl_names = [_fold(str(r.get("name") or "")) for r in control_refs]
    ctrl_regions = [_fold(str(r.get("region") or "")) for r in control_refs]
    joined_ctrl = " | ".join(ctrl_names + ctrl_regions)

    if any(
        k in joined_ctrl
        for k in (
            "may thu ngan",
            "khay vi",
            "tai khoan nhan",
            "so tien coc",
            "ma tem an ban",
            "nguon vi thanh toan",
            "cam ket hoan tra",
            "thanh toan coc",
            "da co bien lai",
            "thu thanh toan lai",
            "bieu mau dat coc",
        )
    ):
        return "thu_ngan"

    if (
        sum(1 for r in control_refs if r.get("role") == "combobox") >= 1
        and any(k in joined_ctrl for k in ("bao goi", "ngan tu", "khi ap"))
    ) or any(
        k in joined_ctrl
        for k in ("tram dieu khien tu kinh", "tu kinh khi ap", "quy che bao quan", "ho so an ban")
    ):
        return "khi_ap"

    if _is_strict_runtime_shelf(refs) or any(
        k in joined_ctrl
        for k in (
            "to dan",
            "ngan the",
            "keo ngan the",
            "hop khoa dong",
            "o khoa dong",
            "mo chot khoa",
            "banh so",
            "can canh an ban",
            "gia trung bay",
            "den ban xanh luc",
        )
    ):
        return "muc_luc"

    if any(
        k in joined_ctrl
        for k in ("tram kiem the", "dang nhap nhan sach", "ma thanh vien", "ma phieu hen", "gio dong cua")
    ):
        return "tien_sanh"

    # Fallback cuối cùng trên text đã loại bỏ cửa dẫn sang phòng khác
    filtered_text = _collect_filtered_text(snapshot, control_refs)
    return _match_room_phrase(filtered_text)


def _slots_with_button(refs: list[RefItem]) -> set[tuple[str, str]]:
    """Các cặp (vùng, số vị trí) có nút chọn. Ảnh trang trí không có nút đi kèm, nên đây là bằng chứng kệ thật."""
    found = set()
    for r in refs:
        m = re.search(r"\bvi tri ([1-6])$", _fold(str(r.get("name") or "")).strip())
        if m and r.get("role") == "button" and not r.get("in_dialog"):
            found.add((str(r.get("region") or ""), m.group(1)))
    return found


def _runtime_shelf_slot(ref: RefItem, with_button: set[tuple[str, str]]) -> int | None:
    """Kiểm một ref từ tập thô của `runner.py` có hợp lệ để dùng cho `visual_triage_shelf` không."""
    if ref.get("in_dialog"):
        return None
    opacity = ref.get("opacity", 1.0)
    if opacity is not None and float(opacity) < 0.05:
        return None

    raw_name = str(ref.get("name") or "")
    parts = raw_name.rsplit(" ", 1)
    if len(parts) != 2 or parts[1] not in _VALID_SLOTS:
        return None
    # Bắt buộc ký tự ngay trước "vị trí <d>" là đầu chuỗi hoặc khoảng trắng để khớp đúng token vị trí.
    if not re.search(r"(?:^|\s)vị trí [1-6]$", raw_name, re.IGNORECASE):
        return None

    name_f = _fold(raw_name)
    if any(marker in name_f for marker in _DECOR_IMG_MARKERS):
        return None
    # Đề khác có thể đổi tên kệ và tên vật phẩm: nút chọn cùng vùng, cùng số vị trí là đủ bằng chứng.
    if (str(ref.get("region") or ""), parts[1]) in with_button:
        return int(parts[1])
    has_item_evidence = any(k in name_f for k in ("an ban", "vat pham"))

    region_f = _fold(str(ref.get("region") or "")).strip()
    if region_f:
        if _SHELF_IMG_REGION_RE.search(region_f):
            # Nếu nằm trong vùng kệ trưng bày, vẫn yêu cầu nhãn không mang dấu hiệu trang trí/giả (đã kiểm ở trên)
            # và có bằng chứng tên ấn bản/vật phẩm hoặc đúng nhãn kệ chuẩn.
            if not (has_item_evidence or name_f.startswith("vi tri ")):
                return None
        elif region_f == "can phong" and has_item_evidence:
            pass
        else:
            return None
    elif not has_item_evidence:
        return None

    return int(parts[1])


def _is_strict_runtime_shelf(refs: list[RefItem]) -> bool:
    """Dò tập ứng viên theo tên thô y hệt `runner.py`; chỉ True khi tập đó gồm đúng 6 slot 1..6 hợp lệ."""
    # Không lọc/chuẩn hoá trước: giữ đúng tập mà `find_refs(snap, r"vị trí \d$", role="img")` sẽ chọn.
    runner_candidates = [
        r for r in refs
        if r.get("role") == "img" and _RUNNER_SHELF_IMG_RE.search(str(r.get("name") or ""))
    ]
    if len(runner_candidates) != 6:
        return False
    slots: list[int] = []
    with_button = _slots_with_button(refs)
    for r in runner_candidates:
        slot = _runtime_shelf_slot(r, with_button)
        if slot is None:
            return False
        slots.append(slot)
    return len(slots) == 6 and set(slots) == {1, 2, 3, 4, 5, 6}


def _has_vision_shelf_result(ctx: StepContext) -> bool:
    """Chỉ coi đã có kết quả vision từ cờ/trạng thái runtime thật, KHÔNG suy từ giả thuyết mã tem."""
    if ctx.get("visual_triage_shelf_available") is False:
        return True
    if bool(ctx.get("vision_shelf_result")) or bool(ctx.get("visual_shelf_result")) or bool(ctx.get("shelf_pick")):
        return True
    route_tools = ctx.get("route_and_tools")
    if isinstance(route_tools, dict):
        if route_tools.get("visual_triage_shelf_available") is False:
            return True
        if route_tools.get("vision_shelf_result"):
            return True
    mem = ctx.get("memory") or {}
    if isinstance(mem, dict):
        if mem.get("vision_shelf_result"):
            return True
        vf = mem.get("verified_facts")
        if isinstance(vf, dict):
            stamp = vf.get("selected_stamp")
            if isinstance(stamp, dict) and stamp.get("status") not in ("needs_reverify", "unverified"):
                return True
        prog = mem.get("progress_log")
        log = (prog.get("tried_actions_log") if isinstance(prog, dict) else None) or mem.get("tried_actions_log") or []
        for entry in log:
            if isinstance(entry, dict) and entry.get("action_type") == "visual_triage_shelf" and entry.get("ok"):
                return True
    return False


def _should_enable_vision(
    snapshot: Snapshot,
    control_refs: list[RefItem],
    ctx: StepContext,
    context_id: str | None,
) -> bool:
    if _has_vision_shelf_result(ctx):
        return False
    all_refs = snapshot.get("refs") or []
    if any(bool(r.get("in_dialog")) for r in all_refs):
        return False
    if any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in all_refs):
        return False
    if context_id in ("tien_sanh", "khi_ap", "thu_ngan"):
        return False
    # Không bật vision nếu đang thao tác form, hộp khóa đồng (Bánh số / Mở chốt) hoặc đang mở cận cảnh đồ vật
    for r in control_refs:
        role = str(r.get("role") or "")
        name_f = _fold(str(r.get("name") or ""))
        if role in ("textbox", "combobox", "checkbox") or r.get("input_type") == "password":
            return False
        if "banh so" in name_f or "mo chot khoa" in name_f or name_f.startswith("cat lai: "):
            return False
    return _is_strict_runtime_shelf(all_refs)


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`."""
    refs = snapshot.get("refs") or []
    control_refs = [r for r in refs if not _is_navigational_ref(r)]
    has_alert = bool(snapshot.get("alerts"))
    has_invalid = any(bool(r.get("aria_invalid")) for r in control_refs)
    has_otp_input = any(
        str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in control_refs
    )
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    escalate = failures >= 2 or upgrade_requested

    context_id = _detect_context(snapshot, refs, control_refs)
    use_vision = _should_enable_vision(snapshot, control_refs, ctx, context_id)

    filtered_text = _collect_filtered_text(snapshot, control_refs)
    ledger_open = _has_open_ledger(control_refs, filtered_text)
    ambig_buttons = any(
        k in filtered_text for k in ("da co bien lai", "thu thanh toan lai")
    )
    multi_combobox = sum(1 for r in control_refs if r.get("role") == "combobox") >= 2
    cashier_form_open = any(
        _fold(str(r.get("name") or "")).startswith("cat lai: may thu ngan")
        or _fold(str(r.get("region") or "")) == "bieu mau dat coc"
        or str(r.get("role") or "") in ("textbox", "combobox", "checkbox")
        for r in control_refs
    )

    # Chọn độ mạnh model ĐỘC LẬP với kênh thị giác vision, luôn giữ model trong 5 model chat hợp lệ.
    if escalate:
        model = "gemini-3.8-flash"
        reasoning = "medium"
        max_tokens = _MAX_TOKENS_ESCALATE
        subgoal = "gỡ lỗi và xác minh lại điều kiện sau thất bại"
        reason = "nâng bậc lên gemini-3.8-flash khi consecutive_failures>=2 hoặc upgrade_requested"
    elif has_alert or has_otp_input or has_invalid or (context_id == "thu_ngan" and (ledger_open or ambig_buttons)):
        model = "gemini-3.5-flash-lite"
        reasoning = "low"
        max_tokens = _MAX_TOKENS_REASONING
        subgoal = "xử lý trạng thái nhạy cảm, đối soát sổ mở hoặc bàn giao OTP"
        reason = "có alert/OTP/aria_invalid/sổ đang mở hoặc lựa chọn sau submit -> gemini-3.5-flash-lite"
    elif context_id == "khi_ap" and multi_combobox:
        model = "gemini-3.5-flash-lite"
        reasoning = "low"
        max_tokens = _MAX_TOKENS_REASONING
        subgoal = "đối chiếu quy chế bảo quản và chọn đúng tổ hợp tủ khí áp"
        reason = "nhiều combobox quy chế ở Buồng Khí Áp -> gemini-3.5-flash-lite"
    elif (context_id is None and not use_vision) or any(r.get("input_type") == "password" for r in control_refs):
        # Đề khác đổi tên phòng và đồ vật: không có hướng dẫn riêng cho phòng thì cần model biết suy luận.
        # Biểu mẫu đăng nhập cũng vậy: chạy thật từng thấy model rẻ nhất bỏ cuộc giữa chừng.
        model = "gemini-3.1-flash-lite"
        reasoning = "low"
        max_tokens = _MAX_TOKENS_REASONING
        subgoal = "xem hết đồ vật trong phòng, đọc manh mối rồi thao tác theo chữ trên trang"
        reason = "chưa nhận ra loại phòng -> gemini-3.1-flash-lite để suy luận"
    elif (context_id == "thu_ngan" and cashier_form_open) or context_id == "khi_ap":
        model = "gemini-3.1-flash-lite"
        reasoning = "low"
        max_tokens = _MAX_TOKENS_REASONING
        subgoal = "đọc biểu mẫu hoặc tài liệu quy chế cẩn thận"
        reason = "bước biểu mẫu thu ngân / đọc quy chế -> gemini-3.1-flash-lite"
    else:
        model = cheapest_chat_model()
        reasoning = "none"
        max_tokens = _MAX_TOKENS_PLAIN
        subgoal = (
            "đối chiếu lưới ảnh ấn bản bằng công cụ thị giác"
            if use_vision
            else "đọc manh mối và thao tác điều hướng cơ bản"
        )
        reason = "bước điều hướng hoặc bước đơn giản -> dùng model chat rẻ nhất"

    if use_vision:
        reason = f"{reason}; bật gemini-decision-1 cho cụm ảnh kệ đánh số"

    return {
        "model": model,
        "reasoning_effort": reasoning,
        "max_output_tokens": max_tokens,
        "temperature": None,
        "send_image": use_vision,
        "use_visual_decision": use_vision,
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": reason,
    }
