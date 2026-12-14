"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
# Số lần thử chờ DOM ổn định tối đa khi trang vẫn đang aria-busy / còn fetch chờ / đang chuyển trang
MAX_SETTLE_ATTEMPTS = 3
SETTLE_QUIET_MS = 150
SETTLE_TIMEOUT_MS = 6000


def _effective_opacity(item: dict[str, Any]) -> float:
    raw_opacity = item.get("opacity", 1.0)
    if raw_opacity is None:
        return 1.0
    try:
        return float(raw_opacity)
    except (TypeError, ValueError):
        return 0.0


def _collect_settled_raw(page: Any, snap_id: str) -> dict[str, Any]:
    """Chờ DOM ổn định (hết mutation, hết aria-busy, hết pending fetch) rồi thu thập DOM thô."""
    raw: dict[str, Any] = {}
    for attempt in range(MAX_SETTLE_ATTEMPTS):
        try:
            # Khi trang đang chuyển, hàm chờ cũng có thể báo TimeoutError chứ không riêng bước chụp.
            wait_dom_settled(page, quiet_ms=SETTLE_QUIET_MS, timeout_ms=SETTLE_TIMEOUT_MS)
            raw = collect_raw(page, snap_id)
        except Exception:  # noqa: BLE001 — trang có thể vừa điều hướng ngay lúc chụp
            if attempt == MAX_SETTLE_ATTEMPTS - 1:
                raise
            continue
        is_busy = bool(raw.get("busy"))
        pending_fetch = int(raw.get("pending_fetch") or 0)
        if not is_busy and pending_fetch <= 0:
            break
    return raw


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory)."""
    snap_id = f"s{seq}"
    raw = _collect_settled_raw(page, snap_id)

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        opacity = _effective_opacity(it)
        if opacity < INVISIBLE_OPACITY:
            continue
        role = str(it.get("role") or "")
        name = str(it.get("accessible_name") or "")
        region = str(it.get("region") or "Căn phòng")
        fingerprint = str(it.get("fingerprint") or f"{role}|{name}|{region}")
        refs.append({
            "ref": it["ref"],
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": bool(it.get("in_dialog")),
            "tag": str(it.get("tag") or ""),
            "input_type": str(it.get("input_type") or ""),
            "native_id": str(it.get("native_id") or ""),
            "autocomplete": str(it.get("autocomplete") or ""),
            "aria_invalid": bool(it.get("aria_invalid")),
            "described_by": str(it.get("described_by") or ""),
            "options": list(it.get("options") or []),
            "checked": it.get("checked"),
            "href": str(it.get("href") or ""),
            "src": str(it.get("src") or ""),
            "opacity": opacity,
            "bbox": it.get("bbox") or {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0},
            "fingerprint": fingerprint,
        })

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
