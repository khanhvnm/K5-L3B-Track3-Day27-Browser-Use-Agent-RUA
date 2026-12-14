"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext


_NOTE_LIMIT = 520  # số ký tự khung chạy giữ lại cho mỗi cận cảnh đã đóng


def _restore_cut_notes(prompt, ctx):
    """Trả lại phần cuối của cận cảnh bị khung chạy cắt (vd. dòng sau của bảng quy chế)."""
    tracker = (ctx.get("memory") or {}).get("_tracker")
    notes = tracker.get("notes") if isinstance(tracker, Mapping) else None
    if not isinstance(notes, Mapping):
        return prompt
    for name, full in notes.items():
        cut = f"- [{name}]: {str(full)[:_NOTE_LIMIT]}\n"
        if len(str(full)) > _NOTE_LIMIT and cut in prompt:
            prompt = prompt.replace(cut, f"- [{name}]: {full}\n", 1)
    return prompt


def compress_context(snapshot, route, ctx, default_prompt):
    import json
    default_prompt = _restore_cut_notes(default_prompt, ctx)
    start_tag, stop_tag = "\n<progress_log>\n", "\n</progress_log>"
    start = default_prompt.find(start_tag)
    if start < 0:
        return default_prompt
    start += len(start_tag)
    stop = default_prompt.find(stop_tag, start)
    if stop < 0:
        return default_prompt
    try:
        progress = json.loads(default_prompt[start:stop])
    except (ValueError, TypeError):
        return default_prompt
    if not isinstance(progress, dict):
        return default_prompt
    actions = progress.get("tried_actions_log")
    if not isinstance(actions, list) or len(actions) <= 12 or not all(isinstance(x, dict) for x in actions):
        return default_prompt
    # Retain all last 12 actions, plus the most recent older copy of each
    # distinct action/outcome per room. Keep original order and all values.
    def signature(row):
        keys = ("screen_index", "room", "action_type", "fingerprint", "gate_verdict", "ok", "error_code")
        if not row.get("ok") or row.get("gate_verdict") != "ALLOW":
            keys += ("detail",)
        return tuple(str(row.get(key, "")) for key in keys)
    seen = {signature(row) for row in actions[-12:]}
    old = []
    for row in reversed(actions[:-12]):
        key = signature(row)
        if key not in seen:
            old.append(row)
            seen.add(key)
    compact = dict(progress, tried_actions_log=list(reversed(old)) + actions[-12:])
    replacement = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    candidate = default_prompt[:start] + replacement + default_prompt[stop:]
    return candidate if len(candidate) < len(default_prompt) else default_prompt
