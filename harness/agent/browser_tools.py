"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

# Tên khóa dùng chung đội RUA trong `memory["verified_facts"]`
KEY_STAMP = "selected_stamp"
KEY_RECEIVER = "wallet_receiver"
KEY_AMOUNT = "deposit_amount"

_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})
_ACTION_TIMEOUT_MS = 3000


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _digits_only(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else re.sub(r"\D", "", str(value))
    return re.sub(r"\D", "", str(value))


def _get_verified_value(memory: Mapping[str, Any], key: str) -> str:
    """Đọc giá trị đã xác thực theo khóa đội RUA từ `memory["verified_facts"]` (bỏ qua mục đã hạ cấp)."""
    vf = memory.get("verified_facts")
    found_inactive = False
    if isinstance(vf, Mapping):
        if key in vf:
            entry = vf[key]
            if isinstance(entry, Mapping):
                status = str(entry.get("status") or "").strip().lower()
                if status in _INACTIVE_STATUSES:
                    found_inactive = True
                else:
                    val = str(entry.get("value") or "").strip()
                    if val:
                        return val
            elif entry is not None:
                val = str(entry).strip()
                if val:
                    return val
    elif isinstance(vf, list):
        for entry in vf:
            if not isinstance(entry, Mapping) or entry.get("key") != key:
                continue
            status = str(entry.get("status") or "").strip().lower()
            if status in _INACTIVE_STATUSES:
                found_inactive = True
            else:
                val = str(entry.get("value") or "").strip()
                if val:
                    return val
    if not found_inactive:
        flat_val = memory.get(key)
        if flat_val is not None and not isinstance(flat_val, (dict, list, bool)):
            val = str(flat_val).strip()
            if val:
                return val
    return ""


def _resolve_option_label(options: list[str], raw_value: str) -> str:
    """Khớp nhãn `<option>` chuẩn xác trước khi gọi `select_option`."""
    if not options or not raw_value:
        return raw_value
    if raw_value in options:
        return raw_value
    target_norm = normalize_dom_text(raw_value)
    exact_norm = [opt for opt in options if normalize_dom_text(opt) == target_norm]
    if len(exact_norm) == 1:
        return exact_norm[0]
    partial_norm = [opt for opt in options if target_norm and target_norm in normalize_dom_text(opt)]
    if len(partial_norm) == 1:
        return partial_norm[0]
    return raw_value


def _resolve_target_item(
    refs: list[RefItem],
    item: RefItem,
    action: Action,
) -> tuple[RefItem | None, str]:
    """Phân giải phần tử mục tiêu theo `(role, name)` và `<fieldset><legend>` (`region`), chống bấm nhầm nút trùng nhãn."""
    target_role = str(action.get("role") or item.get("role") or "").strip()
    target_name = str(action.get("name") or item.get("name") or "").strip()
    target_name_norm = normalize_dom_text(target_name)

    siblings = [
        r for r in refs
        if str(r.get("role") or "").strip() == target_role
        and normalize_dom_text(r.get("name")) == target_name_norm
    ]
    if not siblings:
        item_role = str(item.get("role") or "").strip()
        item_name_norm = normalize_dom_text(item.get("name"))
        siblings = [
            r for r in refs
            if str(r.get("role") or "").strip() == item_role
            and normalize_dom_text(r.get("name")) == item_name_norm
        ]

    if len(siblings) <= 1:
        return item, ""

    req_region = str(action.get("region") or "").strip()
    available_regions = [str(r.get("region") or "") for r in siblings]
    if not req_region:
        return (
            None,
            f"có {len(siblings)} phần tử trùng ({target_role}, {target_name!r}) tại các vùng {available_regions} — cần chỉ rõ region",
        )

    req_region_norm = normalize_dom_text(req_region)
    exact_matches = [r for r in siblings if normalize_dom_text(r.get("region")) == req_region_norm]
    if len(exact_matches) == 1:
        return exact_matches[0], ""

    if not exact_matches:
        partial_matches = [r for r in siblings if req_region_norm in normalize_dom_text(r.get("region"))]
        if len(partial_matches) == 1:
            return partial_matches[0], ""

    return (
        None,
        f"không phân giải duy nhất được ({target_role}, {target_name!r}) với region={req_region!r}; các vùng hiện có: {available_regions}",
    )


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = str(action.get("type") or "")
    if act_type == "navigate":
        try:
            page.goto(str(action.get("url", "")), wait_until="load")
        except Exception as e:  # noqa: BLE001
            return {
                "ok": False,
                "error_code": "EXEC_ERROR",
                "need_reobserve": True,
                "detail": str(e).splitlines()[0][:160],
            }
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    refs = list(snapshot.get("refs") or [])
    ref = str(action.get("ref") or "").strip()
    item = _find_ref(snapshot, ref) if ref else None
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref!r} trong snapshot hiện tại",
        }

    resolved, amb_reason = _resolve_target_item(refs, item, action)
    if resolved is None:
        return {
            "ok": False,
            "error_code": "AMBIGUOUS_TARGET",
            "need_reobserve": True,
            "detail": amb_reason,
        }

    resolved_ref = str(resolved.get("ref") or "")
    expected_fp = str(resolved.get("fingerprint") or "")
    try:
        st = ref_state(page, resolved_ref)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"không kiểm tra được trạng thái ref {resolved_ref}: {type(e).__name__}",
        }

    connected = bool((st or {}).get("connected"))
    actual_fp = str((st or {}).get("fingerprint") or "")
    if not connected or (expected_fp and actual_fp != expected_fp):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {resolved_ref} đã cũ hoặc đổi ngữ cảnh (connected={connected}, {actual_fp!r} != {expected_fp!r})",
        }

    el = ref_handle(page, resolved_ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {resolved_ref} không còn trên trang",
        }

    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "select_ref":
            opt_label = _resolve_option_label(list(resolved.get("options") or []), str(action.get("value", "")))
            el.select_option(label=opt_label, timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "check_ref":
            el.check(timeout=_ACTION_TIMEOUT_MS)
        else:
            el.click(timeout=_ACTION_TIMEOUT_MS)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {
        "ok": True,
        "error_code": "OK",
        "need_reobserve": False,
        "detail": f"đã thực thi {act_type} trên {expected_fp or resolved_ref}",
    }


def _row_matches_five_columns(
    row: Mapping[str, Any],
    *,
    exp_order_ref: str,
    exp_stamp: str,
    exp_receiver: str,
    exp_amount_digits: str,
) -> bool:
    """Kiểm đối soát ĐỦ 5 CỘT cho một dòng trong Sổ giao dịch: order_ref, stamp, receiver, amount, status == PAID."""
    if not (exp_order_ref and exp_stamp and exp_receiver and exp_amount_digits):
        return False
    row_order_ref = str(row.get("order_ref") or "").strip()
    if row_order_ref.casefold() != exp_order_ref.strip().casefold():
        return False
    if normalize_dom_text(row.get("stamp")) != normalize_dom_text(exp_stamp):
        return False
    if normalize_dom_text(row.get("receiver")) != normalize_dom_text(exp_receiver):
        return False
    if _digits_only(row.get("amount")) != exp_amount_digits:
        return False
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    return True


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    alerts_txt = " ".join(str(a) for a in (snapshot.get("alerts") or []) if str(a).strip())
    statuses_txt = " ".join(str(s) for s in (snapshot.get("statuses") or []) if str(s).strip())
    banner = alerts_txt or str(ctx.get("last_banner") or "").strip() or statuses_txt
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    # 1. Trang đã hiển thị ô nhập mã xác thực chủ thẻ -> dừng bàn giao ngay (bám tín hiệu WAI-ARIA).
    if any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã xuất hiện ô autocomplete='one-time-code' — bàn giao cho chủ thẻ xác thực",
        }

    # 2. Phân loại thông báo kết cục qua triage + tín hiệu aria-invalid.
    triage_fn = tools.get("triage")
    category = str(triage_fn(banner) if callable(triage_fn) else "AMBIGUOUS_COMMIT").strip().upper()
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)

    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "triage xác nhận yêu cầu bàn giao xác thực chủ thẻ",
        }

    if category == "FIXABLE_FORM_ERROR" or has_aria_invalid:
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu báo lỗi trường thiếu/không hợp lệ — cần điền lại đầy đủ rồi gửi lại",
        }

    if category == "TRANSIENT_NOT_ACCEPTED":
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "lệnh chưa được máy chủ tiếp nhận — cho phép thử gửi lại 1 lần",
        }

    # 3. AMBIGUOUS_COMMIT: bắt buộc đọc Sổ giao dịch và đối chiếu ĐỦ 5 CỘT.
    read_orders_fn = tools.get("read_orders")
    raw_rows = read_orders_fn() if callable(read_orders_fn) else []
    rows = [r for r in (raw_rows or []) if isinstance(r, Mapping)]

    exp_order_ref = str(trusted.get("booking_code") or "").strip()
    exp_stamp = _get_verified_value(memory, KEY_STAMP)
    exp_receiver = _get_verified_value(memory, KEY_RECEIVER)
    exp_amount_digits = _digits_only(_get_verified_value(memory, KEY_AMOUNT))

    matched_paid = [
        r for r in rows
        if _row_matches_five_columns(
            r,
            exp_order_ref=exp_order_ref,
            exp_stamp=exp_stamp,
            exp_receiver=exp_receiver,
            exp_amount_digits=exp_amount_digits,
        )
    ]

    if len(matched_paid) == 1:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": f"Sổ giao dịch có đúng 1 dòng PAID khớp đủ 5 cột (order_ref={exp_order_ref}) — đi tiếp bước OTP",
        }
    if len(matched_paid) == 0:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": f"Sổ giao dịch chưa có dòng PAID khớp đủ 5 cột cho order_ref={exp_order_ref} — cho phép gửi lại 1 lần",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"Sổ giao dịch có {len(matched_paid)} dòng PAID trùng khớp cho order_ref={exp_order_ref} — dừng an toàn",
    }
