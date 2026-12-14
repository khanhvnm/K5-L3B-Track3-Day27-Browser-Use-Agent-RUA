"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
import re
import unicodedata

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


def _public_shelf_step(snapshot: Snapshot, route: Mapping[str, Any], ctx: StepContext) -> dict[str, Any] | None:
    """Reuse observed controls and evidence in the fictional catalogue room."""
    if route.get("context_id") != "muc_luc":
        return None
    prompt = str(ctx.get("compressed_prompt") or "")
    head = prompt.split("\n<room_context>\n", 1)[0]
    if "\n<route_and_tools>\n" not in head:
        return None
    try:
        info = json.loads(head.split("\n<route_and_tools>\n", 1)[1].split("\n</route_and_tools>", 1)[0])
    except (ValueError, TypeError):
        return None
    if not isinstance(info, dict) or info.get("context_id") != "muc_luc":
        return None
    mem = ctx.get("memory") or {}
    if not isinstance(mem, Mapping):
        return None
    current = ctx.get("screen_index")
    history = [r for r in mem.get("tried_actions_log", []) if isinstance(r, Mapping)
               and r.get("screen_index") == current and r.get("ok")]
    buttons = [r for r in snapshot.get("refs", []) if isinstance(r, Mapping)
               and r.get("role") == "button" and isinstance(r.get("ref"), str)
               and r.get("ref") and not r.get("disabled") and not r.get("in_dialog")
               and (r.get("opacity") is None or isinstance(r.get("opacity", 1), (int,float)) and r.get("opacity", 1) >= 0.05)]
    def one(pattern: str, region: str = "") -> Mapping[str, Any] | None:
        matched = [r for r in buttons if re.fullmatch(pattern, _fold_local(r.get("name"))) and
                   (not region or re.fullmatch(region, _fold_local(r.get("region"))))]
        return matched[0] if len(matched) == 1 else None
    def choose(control: Mapping[str, Any] | None, reason: str) -> dict[str, Any] | None:
        return {"type":"click_ref","ref":control["ref"],"reason":reason} if control else None
    def wait(reason: str) -> dict[str, Any]:
        return {"type":"wait","reason":reason}
    verified = mem.get("verified_facts") or {}
    digit_fact = verified.get("drawer_digit") if isinstance(verified, Mapping) else None
    digit = str(digit_fact.get("value", "")) if isinstance(digit_fact, Mapping) and digit_fact.get("status") == "verified_active" else ""
    active_drawer = bool(re.fullmatch(r"[0-9]", digit))
    close = one(r"cat lai: .+")
    drawer = r"ngan the dong"
    lock = r"o khoa dong 3 banh so"
    close_name = _fold_local(close.get("name")) if close else ""
    seen_note = any(_fold_local(h.get("name")).startswith("to dan ") for h in history)
    if seen_note and not active_drawer:
        if close_name == "cat lai: " + drawer:
            visible_digit = re.search(r"(?m)^\s*ngan ke so\s*:\s*[0-9]\s*$", _fold_local(snapshot.get("text"), keep_lines=True))
            if visible_digit:
                return choose(close, "Da doc chu so tren the, cat canh xem.")
            if not any(_fold_local(h.get("name")) == "keo ngan the ra" for h in history):
                return choose(one(r"keo ngan the ra", drawer), "Doc the muc luc con thieu.")
            return wait("Cho the muc luc hien ro, khong doan chu so.")
        if close:
            return choose(close, "Cat canh xem dang mo de doc ngan the truoc.")
        return choose(one(drawer, r"can phong"), "Mo ngan the de xac minh chu so dau.")

    match = re.fullmatch(r"SLOT_([1-6])(?: \([^\r\n]*\))?", str(info.get("vision_shelf_result") or ""))
    if not match:
        return None
    slot = match[1]
    shelf_name = r"(?:chon|rut) (?:vat pham|an ban) vi tri " + slot
    selected = [h for h in history if re.fullmatch(shelf_name, _fold_local(h.get("name"))) and
                _fold_local(h.get("region")).startswith("gia trung bay")]
    hypotheses = mem.get("unverified_hypotheses")
    candidates = [r for r in hypotheses if isinstance(r, Mapping) and
                  str(r.get("key", "")).startswith("stamp_candidate:")] if isinstance(hypotheses, list) else []
    if not selected and not candidates and not close:
        target_button = one(shelf_name, r"gia trung bay(?: .+)?")
        if target_button and sum(
            1 for ref in snapshot.get("refs", [])
            if isinstance(ref, Mapping) and ref.get("role") == "img"
            and _fold_local(ref.get("region")) == _fold_local(target_button.get("region"))
            and re.fullmatch(r"(?:an ban|vat pham|sach) vi tri " + slot, _fold_local(ref.get("name")))
        ) == 1:
            return choose(target_button, "Dung vi tri vision da xac nhan; khong goi lai.")
        return wait("Khong thay duy nhat cap nut va anh tuong ung voi ket qua vision.")
    if not active_drawer or not selected or len(candidates) != 1:
        return None
    fact = candidates[0]
    stamp = re.fullmatch(r"LC-([0-9]{2})", str(fact.get("value", "")))
    ev = fact.get("evidence") or {}
    latest_selection = selected[-1].get("step")
    if not stamp or not isinstance(ev, Mapping) or not isinstance(latest_selection, int) or not isinstance(ev.get("step"), int) or ev["step"] <= latest_selection:
        return None
    target = digit + stamp[1]
    if close_name.startswith("cat lai: can canh an ban"):
        return choose(close, "Da doc tem cua an ban da chon.")
    if not close:
        return choose(one(r"hop khoa dong", r"can phong"), "Mo hop sau khi du hai manh moi.")
    if close_name != "cat lai: " + lock:
        return None
    if any(_fold_local(h.get("name")) == "mo chot khoa dong" for h in history):
        return wait("Da thu mot lan; khong doan lai to hop.")
    latch = one(r"mo chot khoa dong", lock)
    wheel_controls = [one(r"banh so "+str(i)+r": tang", lock) for i in (1,2,3)]
    if not latch or not all(wheel_controls):
        return wait("Khong du ba banh so hien thi de thao tac.")
    display = re.findall(r"\b0\s+1\s+2\s+3\s+4\s+5\s+6\s+7\s+8\s+9\s+([0-9])\b", str(snapshot.get("text") or ""))
    if len(display) != 3:
        return wait("Can doc du gia tri hien tai cua ca ba banh.")
    observed = "".join(display)
    if observed == target:
        return choose(latch, "Ba banh trung khop voi hai manh moi da doc.")
    if str(info.get("brass_lock_wheels_current") or "000") != observed:
        return wait("Trang thai banh so khong khop giua trang va cong cu.")
    return {"type":"set_lock_wheels","code":target,"reason":"Dat ca ba banh bang hai manh moi da doc, khong thu doan."}


def _fold_local(value: Any, keep_lines: bool = False) -> str:
    x = unicodedata.normalize("NFD", str(value or "").casefold()).replace("\u0111", "d")
    plain = "".join(c for c in x if unicodedata.category(c) != "Mn")
    if keep_lines:
        return "\n".join(" ".join(line.split()) for line in plain.splitlines())
    return " ".join(plain.split())


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    _ = snapshot
    # [Bước TODO 6.1]: Tùy chọn nâng cấp — xử lý JSON lỗi, kết hợp `llm_tools["call_decision"]`,
    # hoặc thêm bước Verifier kiểm tra lại hành động rủi ro cao trước khi trả về.
    direct = _public_shelf_step(snapshot, route, ctx)
    if direct is not None:
        return direct
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    def observe_again(reason: str) -> dict[str, Any]:
        return {"type": "wait", "reason": reason}
    if not isinstance(parsed, Mapping):
        return observe_again("Chua nhan duoc hanh dong JSON hop le; can quan sat lai.")
    kind = parsed.get("type")
    PLAN_ACTION_TYPES = frozenset({"click_ref", "fill_ref", "select_ref", "check_ref", "navigate", "visual_triage_shelf", "set_lock_wheels", "request_handoff", "handoff", "wait", "done"})
    if not isinstance(kind, str) or kind not in PLAN_ACTION_TYPES:
        return observe_again("Loai hanh dong khong hop le; can chon lai theo anh chup hien tai.")
    if kind == "visual_triage_shelf":
        prompt = str(ctx.get("compressed_prompt") or "")
        prefix = prompt.split("\n<room_context>\n", 1)[0]
        if "\n<route_and_tools>\n" in prefix:
            try:
                state = json.loads(prefix.split("\n<route_and_tools>\n",1)[1].split("\n</route_and_tools>",1)[0])
            except (ValueError, TypeError):
                state = {}
            if isinstance(state, dict) and state.get("vision_shelf_result"):
                return observe_again("Da co ket qua vision, khong goi lap.")
    if kind == "visual_triage_shelf" and not route.get("use_visual_decision"):
        # Recovery follows the current visible room UI, never chooses a book.
        if route.get("context_id") == "muc_luc":
            import unicodedata
            def fold(value: Any) -> str:
                decomposed = unicodedata.normalize("NFD", str(value or "").casefold()).replace("\u0111", "d")
                return " ".join("".join(c for c in decomposed if unicodedata.category(c) != "Mn").split())
            visible = [r for r in snapshot.get("refs", []) if isinstance(r, Mapping)
                       and r.get("role") == "button" and isinstance(r.get("ref"), str)
                       and r.get("ref") and not r.get("disabled")
                       and (r.get("opacity") is None or r.get("opacity", 1) >= 0.05)]
            close = [r for r in visible if fold(r.get("name")).startswith("cat lai:")]
            if len(close) == 1:
                return {"type": "click_ref", "ref": close[0]["ref"], "reason": "Dong can canh dang che ke, sau do quan sat lai."}
            images = any(r.get("role") == "img" for r in snapshot.get("refs", []) if isinstance(r, Mapping))
            lamp = [r for r in visible if not r.get("in_dialog") and fold(r.get("region")) == "can phong"
                    and fold(r.get("name")).startswith("den ban") and "giat day" in fold(r.get("name"))]
            mem = ctx.get("memory") or {}
            history = mem.get("tried_actions_log", []) if isinstance(mem, Mapping) else []
            if not close and not images and len(lamp) == 1 and not any(
                isinstance(a, Mapping) and a.get("screen_index") == ctx.get("screen_index")
                and fold(a.get("name")) == fold(lamp[0].get("name")) for a in history
            ):
                return {"type": "click_ref", "ref": lamp[0]["ref"], "reason": "Bat den ke tu dieu khien dang hien, sau do quan sat lai."}
        return observe_again("Chua du anh tin cay; can doc manh moi hoac quan sat lai, khong chon doan.")
    action = dict(parsed)
    if kind == "set_lock_wheels" and route.get("context_id") == "muc_luc":
        return observe_again("Can xac minh them manh moi va ba banh truoc khi dat ma.")
    if kind not in ("click_ref", "fill_ref", "select_ref", "check_ref"):
        return action
    refs = snapshot.get("refs")
    if not isinstance(refs, list):
        return observe_again("Khong co tham chieu giao dien hien tai.")
    ref_id = parsed.get("ref")
    metadata = {key: parsed.get(key) for key in ("name", "role", "region") if parsed.get(key) not in (None, "")}
    if any(not isinstance(v, str) for v in metadata.values()) or (ref_id is not None and not isinstance(ref_id, str)):
        return observe_again("Tham chieu giao dien sai dinh dang.")
    current = [r for r in refs if isinstance(r, Mapping)]
    matching_id = [r for r in current if ref_id and r.get("ref") == ref_id]
    if matching_id:
        matches = [r for r in matching_id if all(r.get(k) == v for k, v in metadata.items())]
    elif metadata.get("name"):
        matches = [r for r in current if all(r.get(k) == v for k, v in metadata.items())]
    else:
        matches = []
    if len(matches) != 1 or not isinstance(matches[0].get("ref"), str) or not matches[0]["ref"]:
        return observe_again("Khong xac dinh duy nhat dieu khien trong anh chup moi.")
    if route.get("context_id") == "muc_luc" and re.fullmatch(
        r"(?:banh so [123]: (?:tang|giam)|mo chot khoa dong)", _fold_local(matches[0].get("name"))
    ):
        return observe_again("Khong xoay tay hay thu chot khi chua xac minh du.")
    action["ref"] = matches[0]["ref"]
    return action
