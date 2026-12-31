"""Recognize repeated, literal terminal waits in a persistent Codex rollout."""

import json
import re
from pathlib import Path

THRESHOLD = 3
CLIENT_ID = "poll-watchdog"
MESSAGE = (
    'Repeated waits on the same command are resending your conversation. '
    'Wait for the existing command without restarting it. For a terminal session use '
    'empty write_stdin with yield_time_ms=3600000. In code mode let the cell wait '
    'without a short pragma, or wait on its existing cell with yield_time_ms=3600000. '
    'For future long commands use "$PORCH_WAIT" -- command and await the terminal '
    'session inside the same code-mode exec call.'
)

_JS_TOOL = re.compile(r"\btools\.(\w+)\s*\(")
_JS_POLL = re.compile(r"\btools\.write_stdin\s*\(\s*\{([^{}]*)\}")
_JS_EMPTY = re.compile(r"""(?:^|,)\s*(?:chars|"chars"|'chars')\s*:\s*(?:""|'')\s*(?:,|$)""")
_JS_SESSION = re.compile(r"""(?:^|,)\s*(?:session_id|"session_id"|'session_id')\s*:\s*(\d+)\s*(?:,|$)""")
_CELL = re.compile(r"\bScript running with cell ID (\d+)\b")


def _arguments(item):
    try:
        args = json.loads(item.get("arguments") or "{}")
    except (TypeError, ValueError):
        return {}
    return args if isinstance(args, dict) else {}


def _target(item):
    name = item.get("name")
    if name == "exec":
        source = item.get("input") or ""
        if not isinstance(source, str) or _JS_TOOL.findall(source) != ["write_stdin"]:
            return None
        poll = _JS_POLL.search(source)
        if poll and _JS_EMPTY.search(poll[1]):
            session = _JS_SESSION.search(poll[1])
            if session:
                return ("terminal", int(session[1]))
    elif name in {"wait", "write_stdin"}:
        args = _arguments(item)
        if name == "wait" and not args.get("terminate") and isinstance(args.get("cell_id"), str):
            return ("cell", args["cell_id"])
        if name == "write_stdin" and args.get("chars", "") == "" and type(args.get("session_id")) is int:
            return ("terminal", args["session_id"])
    return None


class PollWatchdog:
    def __init__(self, path: Path, offset: int):
        self.path = path
        self.offset = offset
        self.target = None
        self.streak = 0
        self.cell_alias = None
        self.pending_exec = None

    def scan(self):
        """Read only new, complete records. Return the kind of target at threshold."""
        try:
            stream = self.path.open("rb")
        except FileNotFoundError:
            # The first rollout line may be written after thread/start.
            return None
        with stream:
            stream.seek(self.offset)
            for _ in range(256):
                line = stream.readline()
                if not line.endswith(b"\n"):
                    break
                self.offset = stream.tell()
                try:
                    record = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                kind = self._record(record)
                if kind:
                    return kind
        return None

    def _record(self, record):
        item = record.get("payload") or {}
        kind = item.get("type")
        if record.get("type") == "event_msg" and kind == "task_started":
            self.target, self.streak = None, 0
            self.cell_alias = self.pending_exec = None
        if record.get("type") != "response_item":
            return None
        if kind == "custom_tool_call_output" and self.pending_exec:
            if item.get("call_id") == self.pending_exec:
                output = item.get("output")
                cell = _CELL.search(output) if isinstance(output, str) else None
                if cell:
                    self.cell_alias = ("cell", cell[1])
                self.pending_exec = None
            return None
        if kind not in {"function_call", "custom_tool_call", "local_shell_call", "web_search_call"}:
            if kind == "message" and item.get("role") == "user":
                self.target, self.streak = None, 0
                self.cell_alias = self.pending_exec = None
            return None

        target = _target(item)
        if target and target == self.cell_alias:
            target = self.target
        else:
            self.cell_alias = None
        self.pending_exec = item.get("call_id") if target and item.get("name") == "exec" else None
        self.streak = self.streak + 1 if target and target == self.target else 1
        self.target = target
        if target and self.streak == THRESHOLD:
            return target[0]
        return None
