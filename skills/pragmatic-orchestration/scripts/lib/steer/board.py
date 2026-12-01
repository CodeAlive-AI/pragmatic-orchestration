"""Read-only terminal board over existing Porch delegate runs.

Designed for SSH / remote-agent hosts and headless terminals where the desktop
Electron UI is unavailable. Never mutates registry state, reaps runs, or sends
signals to workers.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from .classify import QUOTA_EXHAUSTED, classify_failure
from .launcher import launcher_metadata
from .registry import Registry, RegistryError, TERMINAL_STATUSES
from .util import preview_text, utc_now_iso
from .waiter import idle_seconds, normalized_events_path

_TAIL_BYTES = 16 * 1024

_LAUNCHER_LABELS = {
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "grok": "Grok",
    "devin": "Devin",
    "gemini": "Gemini",
    "agy": "Antigravity",
    "cursor": "Cursor",
    "cursor-agent": "Cursor",
    "terminal": "Terminal",
}


def _elapsed_seconds(meta: Dict[str, Any]) -> Optional[float]:
    started = meta.get("started_at")
    if not isinstance(started, str) or not started:
        return None
    try:
        start = datetime.fromisoformat(started.replace("Z", "+00:00"))
        finished = meta.get("finished_at")
        if isinstance(finished, str) and finished:
            end = datetime.fromisoformat(finished.replace("Z", "+00:00"))
        elif meta.get("status") not in TERMINAL_STATUSES:
            end = datetime.now(timezone.utc)
        else:
            return None
        if start.tzinfo is None or end.tzinfo is None:
            return None
        return max(0.0, (end - start).total_seconds())
    except (ValueError, TypeError):
        return None


def _fmt_duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "-"
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m{total % 60:02d}s"
    return f"{total // 3600}h{(total % 3600) // 60:02d}m"


def _read_tail_event(meta: Dict[str, Any]) -> Optional[Dict[str, str]]:
    path = normalized_events_path(meta)
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - _TAIL_BYTES))
            raw = fh.read().decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return None
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or not obj.get("type"):
            continue
        typ = str(obj.get("type"))
        data = obj.get("data")
        if data is not None and not isinstance(data, str):
            data = json.dumps(data, ensure_ascii=False)
        tool = str(obj.get("tool_name") or "")
        summary = preview_text(f"{tool}: {data}" if tool and data else (tool or data or ""), 90)
        return {
            "type": typ,
            "ts": str(obj.get("ts") or ""),
            "summary": summary,
        }
    return None


def _read_deliveries_count(run_dir: Path) -> int:
    path = run_dir / "deliveries.jsonl"
    if not path.is_file():
        return 0
    try:
        return sum(1 for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    except OSError:
        return 0


def _read_state_summary(reg: Registry, run_id: str) -> Tuple[int, int]:
    try:
        state = reg.load_state(run_id)
    except RegistryError:
        return 0, 0
    steers = state.get("steers") if isinstance(state.get("steers"), dict) else {}
    tools = state.get("active_tools") if isinstance(state.get("active_tools"), dict) else {}
    return len(steers), len(tools)


def _display_status(meta: Dict[str, Any], error_kind: Optional[str]) -> str:
    if meta.get("unreadable"):
        return "unreadable"
    eff = str(meta.get("effective_status") or meta.get("status") or "unknown")
    if eff == "failed" and error_kind == QUOTA_EXHAUSTED:
        return "quota_exhausted"
    return eff


def collect_board(
    reg: Registry,
    *,
    run_ids: Optional[List[str]] = None,
    include_all: bool = False,
    mine: bool = False,
    limit: int = 50,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Collect a read-only grouped board snapshot from the registry."""
    caller: Optional[Dict[str, Any]] = None
    if mine:
        caller = launcher_metadata(env if env is not None else os.environ)
        if caller.get("launcher") == "unknown":
            raise RegistryError(
                "cannot identify this launcher for --mine; set PORCH_LAUNCHER or omit --mine",
                exit_code=5,
            )

    if run_ids:
        selected: List[Dict[str, Any]] = []
        for rid in dict.fromkeys(run_ids):
            meta = dict(reg.load_meta(rid))
            meta["effective_status"] = reg.effective_status(meta)
            selected.append(meta)
    else:
        selected = reg.list_runs()
        if caller:
            inst = caller.get("launcher_instance")
            selected = [
                m
                for m in selected
                if not m.get("unreadable")
                and m.get("launcher") == caller.get("launcher")
                and (not inst or m.get("launcher_instance") == inst)
            ]
        if not include_all:
            selected = [
                m
                for m in selected
                if m.get("unreadable") or m.get("status") not in TERMINAL_STATUSES
            ]
        if limit > 0:
            selected = selected[:limit]

    entries: List[Dict[str, Any]] = []
    for m in selected:
        rid = str(m.get("run_id") or "")
        if m.get("unreadable"):
            entries.append(
                {
                    "run_id": rid,
                    "status": "unreadable",
                    "display_status": "unreadable",
                    "unreadable": m.get("unreadable"),
                    "launcher": "unknown",
                    "launcher_instance": None,
                }
            )
            continue
        status = str(m.get("status") or "")
        effective = str(m.get("effective_status") or status)
        error_kind = classify_failure(m.get("error"), meta=m) if effective == "failed" else None
        steers_count, active_tools_count = _read_state_summary(reg, rid)
        try:
            deliveries = _read_deliveries_count(reg.run_path(rid))
        except RegistryError:
            deliveries = 0
        entries.append(
            {
                "run_id": rid,
                "agent_id": m.get("agent_id"),
                "backend": m.get("backend"),
                "model": m.get("model"),
                "effort": m.get("effort"),
                "cwd": m.get("cwd"),
                "status": status,
                "effective_status": effective,
                "display_status": _display_status(m, error_kind),
                "error": m.get("error"),
                "error_kind": error_kind,
                "exit_code": m.get("exit_code"),
                "started_at": m.get("started_at"),
                "finished_at": m.get("finished_at"),
                "elapsed_seconds": _elapsed_seconds(m),
                "idle_seconds": idle_seconds(m),
                "turn_count": m.get("turn_count"),
                "steers_count": steers_count,
                "active_tools_count": active_tools_count,
                "delivered": deliveries > 0,
                "deliveries_count": deliveries,
                "continued_from": m.get("continued_from"),
                "switched_from": m.get("switched_from"),
                "launcher": m.get("launcher") or "unknown",
                "launcher_instance": m.get("launcher_instance"),
                "last_event": _read_tail_event(m),
            }
        )

    # Group honestly by recorded (launcher, launcher_instance).
    groups_map: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for entry in entries:
        key = (str(entry.get("launcher") or "unknown"), str(entry.get("launcher_instance") or ""))
        groups_map.setdefault(key, []).append(entry)

    groups: List[Dict[str, Any]] = []
    for (launcher, instance), items in groups_map.items():
        # Chronological inside each session group so parallel waves read top-to-bottom.
        items.sort(key=lambda item: str(item.get("started_at") or ""))
        label = _LAUNCHER_LABELS.get(launcher, "Unknown launcher")
        if instance:
            short = instance.split(":")[-1][-8:]
            label = f"{label} ({short})"
        newest = max((str(i.get("started_at") or "") for i in items), default="")
        has_active = any(i.get("effective_status") not in TERMINAL_STATUSES for i in items)
        groups.append(
            {
                "launcher": launcher,
                "launcher_instance": instance or None,
                "label": label,
                "active_count": sum(1 for i in items if i.get("effective_status") in ("starting", "running")),
                "completed_count": sum(1 for i in items if i.get("effective_status") == "completed"),
                "error_count": sum(
                    1
                    for i in items
                    if i.get("effective_status") in ("failed", "stale", "unreadable")
                ),
                "runs": items,
                "_sort": (1 if has_active else 0, newest),
            }
        )
    groups.sort(key=lambda g: g["_sort"], reverse=True)
    for g in groups:
        g.pop("_sort", None)

    return {
        "generated_at": utc_now_iso(),
        "registry": str(reg.root),
        "total": len(entries),
        "groups": groups,
    }


def _color(text: str, code: str, *, use_color: bool) -> str:
    if not use_color:
        return text
    return f"\033[{code}m{text}\033[0m"


def render_board(snapshot: Dict[str, Any], *, use_color: bool = False) -> str:
    """Render a compact human-readable terminal board."""
    lines: List[str] = []
    header = f"PORCH BOARD  ({snapshot['total']} runs)  {snapshot['generated_at']}"
    lines.append(_color(header, "1", use_color=use_color))
    if not snapshot["groups"]:
        lines.append("  No matching runs.")
        return "\n".join(lines)

    status_colors = {
        "running": "32",
        "starting": "36",
        "completed": "34",
        "failed": "31",
        "quota_exhausted": "33",
        "stale": "33",
        "cancelled": "90",
        "unreadable": "31",
    }

    for group in snapshot["groups"]:
        counts = (
            f"active={group['active_count']} "
            f"done={group['completed_count']} "
            f"err={group['error_count']}"
        )
        lines.append("")
        lines.append(_color(f"== {group['label']}  [{counts}] ==", "1", use_color=use_color))
        for r in group["runs"]:
            st = str(r.get("display_status") or r.get("status") or "unknown")
            st_colored = _color(f"{st:<15}", status_colors.get(st, "0"), use_color=use_color)
            rid = str(r.get("run_id") or "")
            if st == "unreadable":
                lines.append(f"  {st_colored} {rid}  {preview_text(r.get('unreadable'), 70)}")
                continue
            model = str(r.get("model") or "-")
            effort = f"/{r['effort']}" if r.get("effort") else ""
            elapsed = _fmt_duration(r.get("elapsed_seconds"))
            idle = _fmt_duration(r.get("idle_seconds")) if r.get("idle_seconds") is not None else "-"
            turns = r.get("turn_count")
            steers = int(r.get("steers_count") or 0)
            meta_bits = [f"{r.get('agent_id') or '-'} ({model}{effort})", f"t={elapsed}"]
            if r.get("idle_seconds") is not None:
                meta_bits.append(f"idle={idle}")
            if turns is not None:
                meta_bits.append(f"turns={turns}")
            if steers:
                meta_bits.append(f"steers={steers}")
            if r.get("effective_status") == "completed":
                meta_bits.append("delivered" if r.get("delivered") else "unread")
            lines.append(f"  {st_colored} {rid}  " + "  ".join(meta_bits))
            lineage: List[str] = []
            if r.get("continued_from"):
                lineage.append(f"continued_from={r['continued_from']}")
            if isinstance(r.get("switched_from"), dict):
                sf = r["switched_from"]
                lineage.append(
                    f"swapped {sf.get('model') or '-'}/{sf.get('effort') or '-'} -> {model}/{r.get('effort') or '-'}"
                )
            if lineage:
                lines.append("      " + _color("  ".join(lineage), "90", use_color=use_color))
            if r.get("error"):
                lines.append("      " + _color(f"error: {preview_text(r['error'], 100)}", "31", use_color=use_color))
            elif isinstance(r.get("last_event"), dict):
                ev = r["last_event"]
                ev_line = f"last: [{ev.get('type')}] {ev.get('summary')}" if ev.get("summary") else f"last: [{ev.get('type')}]"
                lines.append("      " + _color(ev_line, "90", use_color=use_color))
    return "\n".join(lines)


def run_board(
    reg: Registry,
    *,
    run_ids: Optional[List[str]] = None,
    include_all: bool = False,
    mine: bool = False,
    watch: bool = False,
    interval: float = 2.0,
    limit: int = 50,
    as_json: bool = False,
) -> int:
    """Execute one snapshot or a live refreshing terminal board."""
    is_tty = sys.stdout.isatty()
    use_color = is_tty and not os.environ.get("NO_COLOR") and not as_json
    try:
        while True:
            snap = collect_board(
                reg,
                run_ids=run_ids,
                include_all=include_all,
                mine=mine,
                limit=limit,
            )
            if as_json:
                print(json.dumps(snap, indent=2 if not watch else None, ensure_ascii=False), flush=True)
            else:
                if watch and is_tty:
                    sys.stdout.write("\033[2J\033[H")
                print(render_board(snap, use_color=use_color), flush=True)
            if not watch:
                return 0
            time.sleep(max(0.2, interval))
    except KeyboardInterrupt:
        return 0
