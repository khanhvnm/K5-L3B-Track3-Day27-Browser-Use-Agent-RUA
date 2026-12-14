"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text
from harness.runtime.types import Snapshot

# ---- Tên khóa dùng chung của đội RUA trong `memory["verified_facts"]` (đổi tên phải báo cả nhóm)
KEY_STAMP = "selected_stamp"        # mã tem, vd. "LC-89"; chỉ ghi sau khi mở được hộp khóa
KEY_RECEIVER = "wallet_receiver"    # tài khoản nhận cọc, lấy nguyên văn trong Khay ví
KEY_AMOUNT = "deposit_amount"       # mức cọc, chuỗi chỉ gồm chữ số
KEY_FORM = "checkout_form"          # value luôn là "ready"; status cho biết form còn dùng được không
KEY_DRAWER = "drawer_digit"         # chữ số đầu của ổ khóa; tự xóa khi đã mở khóa xong
CANDIDATE_PREFIX = "stamp_candidate:"
CLOSE_PREFIX = "Cất lại:"           # nút đóng cận cảnh, tên món đồ đứng ngay sau
MAX_NOTE_CHARS = 3000
TRACKER = "_tracker"                # sổ tay nội bộ của mô-đun này, không gửi cho model

# ---- Mẫu tìm kiếm, chạy trên chữ đã bỏ dấu (xem `_fold`) nên không phân biệt "khóa" / "khoá"
_STAMP_RE = re.compile(r"\blc-\d+\b")
_STAMP_ON_BOOK_RE = re.compile(r"vi tri [1-6]\s+(lc-\d+)\b")  # tem in ngay dưới dòng "... · vị trí k" của cuốn đang mở
_AMOUNT_RE = re.compile(
    r"(?:muc|so tien|tien) (?:dat )?coc (?:quy dinh|chinh thuc|bat buoc|phai nop)\s*[:\-]?\s*(\d[\d., ]*?)\s*(?:d|vnd|dong)\b"
)
_RECEIVER_RE = re.compile(r"tai khoan nhan\b[^\d\n:]{0,80}[:\n]\s*([a-z0-9]+(?:[-_.][a-z0-9]+)+)")
_ACCOUNT_RE = re.compile(r"(?<![\w-])[a-z][a-z0-9]*(?:[-_.][a-z0-9]+)+")
_REJECTED_RE = re.compile(r"to hop (\d)\s*-\s*(\d)\s*-\s*(\d) chua")
_NOT_ACCOUNT_RE = re.compile(r"^(?:lc|ph|vi|tv)-")  # mã tem, mã phiếu, mã ví, mã thành viên
_COPY_BUTTON_RE = re.compile(r"(?<=\w)copy\b")  # trang thật hiện "TK-...-01Copy": chữ nút Copy dính vào giá trị
_DRAWER_RE = re.compile(r"ngan ke so\s*[:\-]?\s*(\d)\b")
_LOCKED_RE = re.compile(r"\bdang khoa\b|\bchua (?:duoc )?(?:mo|bat)\b|\bvan (?:con )?khoa\b|\bkhong mo duoc\b")
_UNLOCKED_RE = re.compile(
    r"\b(?:(?:hop|o|chot) khoa(?: dong)?|khoa dong)\s*[:–—-]?\s*"
    r"(?:da (?:duoc |bat )?mo|da (?:nha|bat)|mo khoa thanh cong)\b"
    r"|^\s*(?:da mo khoa(?: thanh cong)?|mo khoa thanh cong)[.!]?\s*$"
)
# Mỗi bánh số hiện dải 0..9 rồi tới giá trị đang chọn
_WHEEL_RE = re.compile(r"0\s+1\s+2\s+3\s+4\s+5\s+6\s+7\s+8\s+9\s+(\d)\b")
_CHECKOUT_NAME_RE = re.compile(r"tai khoan nhan|so tien|ma tem|nguon vi|cam ket")
_FORM_ROLES = ("textbox", "combobox", "checkbox", "radio")
_FILL_TYPES = ("fill_ref", "select_ref", "check_ref")


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _fold(text: str) -> str:
    """Bỏ dấu tiếng Việt và viết thường, GIỮ NGUYÊN độ dài để cắt lại được đúng đoạn chữ gốc."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[0]
        out.append("d" if base in "đĐ" else base.lower()[:1] or base)
    return "".join(out)


def _evidence_step(snapshot: Snapshot, ctx: Mapping[str, Any] | None) -> int:
    """Số bước của ĐÚNG ảnh chụp này.

    Sau khi bấm Thanh toán, khung chạy chụp thêm 1 lần với số bước riêng (vd. `s5000`) trong khi
    `ctx["step_index"]` vẫn là 5. Ghi nhầm số bước thì khâu soát bằng chứng sẽ hạ cấp dữ kiện đúng.
    """
    m = re.match(r"^s(\d+)$", str(snapshot.get("snapshot_id") or ""))
    return int(m.group(1)) if m else int((ctx or {}).get("step_index") or 0)


def _is_active(memory: Mapping[str, Any], key: str) -> bool:
    entry = memory["verified_facts"].get(key)
    return isinstance(entry, Mapping) and entry.get("status") not in ("needs_reverify", "unverified")


def _forget_hypotheses(memory: dict[str, Any], prefix: str) -> None:
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and str(x.get("key") or "").startswith(prefix))]


def _remember_wallet(memory: dict[str, Any], text: str, folded: str, step: int) -> None:
    """Đọc tài khoản nhận và mức cọc, CHỈ khi trang đang hiện Khay ví.

    Dấu hiệu nhận biết là dòng "Mức cọc quy định <số tiền>". Nhờ vậy không nhặt nhầm số trong
    câu báo lỗi ("mức cọc trên 200.000 đ yêu cầu...") hay dữ liệu trong Sổ giao dịch.
    """
    folded = _COPY_BUTTON_RE.sub("    ", folded)  # thay bằng 4 dấu cách để không lệch vị trí
    amount = _AMOUNT_RE.search(folded)
    if not amount:
        return
    found = {KEY_AMOUNT: (re.sub(r"\D", "", amount.group(1)), amount)}
    for m in _RECEIVER_RE.finditer(folded):
        if not _NOT_ACCOUNT_RE.match(m.group(1)):
            found[KEY_RECEIVER] = (text[m.start(1):m.end(1)], m)
            break
    else:
        # Đề khác có thể đổi nhãn tài khoản: trong Khay ví, tài khoản nhận là mã đứng ngay trước dòng mức cọc.
        codes = [m for m in _ACCOUNT_RE.finditer(folded, 0, amount.start()) if not _NOT_ACCOUNT_RE.match(m.group(0))]
        if codes:
            found[KEY_RECEIVER] = (text[codes[-1].start():codes[-1].end()], codes[-1])
    for key, (value, m) in found.items():
        if _is_active(memory, key) and memory["verified_facts"][key].get("value") == value:
            continue
        _forget_hypotheses(memory, key)
        _put_verified(memory, key, value, durability="durable", channel="dom_text", step=step,
                      exact_text=text[m.start():m.end()])


def _page_says_unlocked(lines: list[str]) -> bool:
    """Trang xác nhận hộp khóa đã mở, và không có dòng nào nói ngược lại."""
    return any(_UNLOCKED_RE.search(x) for x in lines) and not any(_LOCKED_RE.search(x) for x in lines)


def _remember_stamp(memory: dict[str, Any], snapshot: Snapshot, folded: str, lines: list[str], step: int) -> None:
    """Mã tem thấy trên gáy sách chỉ là ứng viên; nâng cấp khi có bằng chứng ĐÃ MỞ KHÓA.

    Có 2 loại bằng chứng:
      1. Trang ghi rõ hộp khóa đã mở.
      2. Phòng có kệ sách đã nằm trong `rooms_completed`. Khi chạy thật, mở khóa xong là sang phòng
         ngay nên Agent không kịp thấy dòng chữ ở (1). Cờ `room_changed` một mình KHÔNG đủ.
    """
    if _is_active(memory, KEY_STAMP):
        return
    track = memory[TRACKER]
    candidates = [
        str(x.get("value")) for x in memory["unverified_hypotheses"]
        if isinstance(x, dict) and str(x.get("key") or "").startswith(CANDIDATE_PREFIX)
    ]
    on_book = [s.upper() for s in _STAMP_ON_BOOK_RE.findall(folded)]
    on_page = on_book[:1] or list(dict.fromkeys(s.upper() for s in _STAMP_RE.findall(folded + "\n" + "\n".join(lines))))
    rooms_done = len((memory.get("progress_log") or {}).get("rooms_completed") or [])

    stamp = channel = ""
    wheels = _WHEEL_RE.findall(folded)
    if len(wheels) == 3:
        track["lock_code"] = "".join(wheels)
        # Nhớ đồ vật nào mở ra ổ khóa (tên có thể khác ở mỗi đề): món trong phòng được bấm gần nhất.
        opened = [e for e in memory["tried_actions_log"] if e.get("ok") and _fold(str(e.get("region") or "")) == "can phong"]
        if opened:
            track["lock_object"] = str(opened[-1].get("name") or "")
    elif wheels:
        track.pop("lock_code", None)
    code = str(track.get("lock_code") or "")
    matched = [c for c in candidates if code and c.split("-")[-1] == code[1:]]
    if candidates and rooms_done == int(track.get("rooms_done", rooms_done)) + 1:
        if len(matched) == 1:
            stamp, channel = matched[0], "room_completed"
        elif not code and len(candidates) == 1:
            # Không đọc được bánh số (trang đổi cách hiển thị) nhưng chỉ xem đúng một cuốn và phòng đã mở.
            stamp, channel = candidates[0], "room_completed"
    elif _page_says_unlocked(lines):
        if len(on_page) == 1 and (not code or on_page[0].split("-")[-1] == code[1:]):
            stamp, channel = on_page[0], "unlock_confirmed"
        elif not on_page and len(matched) == 1:
            stamp, channel = matched[0], "unlock_confirmed"

    if stamp:
        # KHÔNG dùng channel "dom_text": số bước đếm lại từ 1 ở mỗi phòng, nên sang phòng sau khâu soát
        # bằng chứng sẽ so với chữ của phòng khác rồi hạ cấp nhầm mã tem.
        _forget_hypotheses(memory, CANDIDATE_PREFIX)
        _forget_hypotheses(memory, KEY_DRAWER)
        memory["verified_facts"].pop(KEY_DRAWER, None)
        _put_verified(memory, KEY_STAMP, stamp, durability="durable", channel=channel, step=step, exact_text=stamp)
        return

    wheels = _WHEEL_RE.findall(folded)
    if len(wheels) == 3:
        track["lock_code"] = "".join(wheels)
    in_form = any(_STAMP_RE.search(_fold(str(o))) for r in (snapshot.get("refs") or []) for o in (r.get("options") or []))
    if len(on_page) == 1 and not in_form:
        track["rooms_done"] = rooms_done
        _put_unverified(memory, CANDIDATE_PREFIX + on_page[0], on_page[0], step=step)


def _remember_drawer(memory: dict[str, Any], text: str, folded: str, step: int) -> None:
    m = _DRAWER_RE.search(folded)
    if m and not _is_active(memory, KEY_STAMP) and not _is_active(memory, KEY_DRAWER):
        _put_verified(memory, KEY_DRAWER, m.group(1), durability="ephemeral", channel="dom_text", step=step,
                      exact_text=text[m.start():m.end()])


def _checkout_controls(snapshot: Snapshot) -> list[Mapping[str, Any]]:
    """Các ô của biểu mẫu đặt cọc đang hiện (không tính ô OTP); rỗng nếu biểu mẫu không mở."""
    controls = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") in _FORM_ROLES and r.get("autocomplete") != "one-time-code"
    ]
    regions = {
        r.get("region") for r in controls
        if any(_STAMP_RE.search(_fold(str(o))) for o in (r.get("options") or []))
        or _CHECKOUT_NAME_RE.search(_fold(str(r.get("name") or "")))
    }
    return [r for r in controls if r.get("region") in regions]


def _track_checkout_form(
    memory: dict[str, Any], snapshot: Snapshot, events: Mapping[str, bool], step: int
) -> None:
    """Theo dõi biểu mẫu đặt cọc: hạ xuống `needs_reverify` khi có lỗi, nâng lại khi đã điền đủ.

    Được nâng lại khi có 1 trong 2 bằng chứng:
      - Nhật ký thao tác cho thấy MỌI ô đã được điền lại kể từ lúc lỗi. Cần cách này vì trang thật
        giữ nguyên câu báo lỗi cho tới khi nộp lại thành công.
      - Trang không còn báo lỗi nào.
    """
    controls = _checkout_controls(snapshot)
    if not controls:
        return
    track = memory[TRACKER]
    log = memory["tried_actions_log"]
    regions = {c.get("region") for c in controls}
    invalid = [str(c.get("name") or "") for c in controls if c.get("aria_invalid")]
    problem = " | ".join(normalize_dom_text(x) for x in [*(snapshot.get("alerts") or []), *invalid] if str(x).strip())
    changed = bool(events["alert_appeared"] or events["form_rebuilt"])

    last_submit = max(
        (i for i, e in enumerate(log) if e.get("ok") and e.get("region") in regions
         and str(e.get("fingerprint") or "").startswith("button|")),
        default=-1,
    )
    entry = memory["verified_facts"].get(KEY_FORM)
    known = bool(entry) and problem == track.get("form_problem")
    if entry and _is_active(memory, KEY_FORM):
        # Nộp lại mà vẫn nhận đúng câu lỗi cũ thì cũng là một lần hỏng mới.
        broken = changed or (bool(problem) and (not known or last_submit >= int(track.get("form_since", 0))))
    else:
        # Cờ sự kiện tới trễ 1 bước: lỗi đã ghi nhận rồi thì không đếm lại, kẻo quên ô vừa điền.
        broken = (changed or bool(problem)) and not known

    if broken:
        track["form_since"], track["form_problem"] = len(log), problem
        _put_verified(memory, KEY_FORM, "ready", durability="ephemeral", channel="page_event", step=step,
                      status="needs_reverify")
        return

    start = max(int(track.get("form_since", 0)), last_submit + 1)
    filled = {
        str(e.get("fingerprint") or "") for e in log[start:]
        if e.get("ok") and (e.get("action_type") in _FILL_TYPES or str(e.get("fingerprint") or "").startswith(("checkbox|", "radio|")))
    }
    all_filled = all(c.get("fingerprint") in filled or c.get("checked") for c in controls)
    # Trang sạch lỗi là đủ, không đòi câu chữ cụ thể. Biểu mẫu vừa dựng lại còn trống thì security_gate chặn.
    page_clean = bool(entry) and not problem and not changed
    if (all_filled or page_clean) and not _is_active(memory, KEY_FORM):
        track["form_problem"] = problem
        _put_verified(memory, KEY_FORM, "ready", durability="ephemeral", channel="action_result", step=step)


def _remember_attempts(memory: dict[str, Any], snapshot: Snapshot, lines: list[str]) -> None:
    """Nhớ mã khóa đã bị từ chối (câu báo lỗi sẽ biến mất) và món đồ chứa biểu mẫu đặt cọc."""
    track = memory[TRACKER]
    rejected = track.setdefault("rejected", [])
    for m in _REJECTED_RE.findall("\n".join(lines)):
        if "".join(m) not in rejected:
            rejected.append("".join(m))
    close = next((str(r["name"]) for r in (snapshot.get("refs") or []) if str(r.get("name") or "").startswith(CLOSE_PREFIX)), "")
    if close and _checkout_controls(snapshot):
        track["form_object"] = close[len(CLOSE_PREFIX):].strip()
    elif close and any(r.get("role") == "combobox" for r in (snapshot.get("refs") or [])):
        track["panel_object"] = close[len(CLOSE_PREFIX):].strip()


def _keep_full_notes(memory: dict[str, Any], snapshot: Snapshot, ctx: Mapping[str, Any] | None) -> None:
    """Giữ NGUYÊN VĂN chữ của từng cận cảnh đã mở trong phòng hiện tại.

    Khung chạy chỉ nhắc lại 520 ký tự đầu cho model. Bảng quy chế dài hơn là mất phần cuối ngay khi cất đi,
    model thiếu dữ kiện nên cứ mở lại mãi. `compress_context` dùng bản đầy đủ này để bù phần bị cắt.
    """
    track, room = memory[TRACKER], (ctx or {}).get("screen_index")
    if "notes" not in track or track.get("notes_room") != room:
        track["notes_room"], track["notes"] = room, {}
    close = next((r for r in (snapshot.get("refs") or []) if str(r.get("name") or "").startswith(CLOSE_PREFIX)), None)
    body = str(snapshot.get("text") or "").strip()
    if close and body:
        track["notes"][str(close["name"])[len(CLOSE_PREFIX):].strip()] = body[:MAX_NOTE_CHARS]


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Ghi vào `verified_facts`: `selected_stamp`, `wallet_receiver`, `deposit_amount`, `checkout_form`
    (và `drawer_digit` trong lúc chưa mở khóa). Khi đọc, hãy bỏ qua mục có `status` là `needs_reverify`
    hoặc `unverified`, đừng so `== "verified_active"` vì dữ liệu nạp sẵn có thể dùng nhãn khác.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)
    if not isinstance(memory.get(TRACKER), dict):
        memory[TRACKER] = {}
    text = unicodedata.normalize("NFC", str(snapshot.get("text") or ""))
    folded = _fold(text)
    notes = [*(snapshot.get("alerts") or []), *(snapshot.get("statuses") or [])]
    lines = [_fold(unicodedata.normalize("NFC", str(x))) for x in [*text.splitlines(), *notes]]
    step = _evidence_step(snapshot, ctx)

    _remember_wallet(memory, text, folded, step)
    _remember_drawer(memory, text, folded, step)
    _remember_stamp(memory, snapshot, folded, lines, step)
    _track_checkout_form(memory, snapshot, _read_page_events(memory, ctx), step)
    _remember_attempts(memory, snapshot, lines)
    _keep_full_notes(memory, snapshot, ctx)
    return memory
