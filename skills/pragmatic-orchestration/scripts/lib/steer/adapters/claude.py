"""Claude Code steerable adapter: stream-json stdin + replay-user-messages."""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from ..util import detached_popen_kwargs, kill_process_group, resolve_argv
from .base import AdapterEvent, BackendAdapter, DeliveryClass, SteerResult


_SUMMARY_LIMIT = 200
_BASH_LIMIT = 120
# Claude Code system subtypes that carry no information for a supervisor.
_ROUTINE_SYSTEM = frozenset(
    {"hook_started", "hook_response", "commands_changed", "task_summary", "post_turn_summary"}
)
# Non-system message types that are routine bookkeeping.
_ROUTINE_TYPES = frozenset({"command_lifecycle"})
# Same progress label is persisted at most once per this many seconds.
_PROGRESS_COALESCE_SECONDS = 30.0
_PATH_KEYS = ("file_path", "notebook_path", "path")
_FIRST_KEY = {
    "Grep": ("pattern", "path"),
    "Glob": ("pattern", "path"),
    "WebFetch": ("url",),
    "WebSearch": ("query",),
    "Task": ("description", "prompt"),
    "Agent": ("description", "prompt"),
    "Skill": ("skill",),
}


def _squash(value: Any, limit: int) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def summarize_tool_input(name: str, tool_input: Any) -> str:
    """Short, bounded description of a tool call. Never file contents or edit strings."""
    if not isinstance(tool_input, dict):
        return ""
    if name == "Bash":
        return _squash(tool_input.get("command") or "", _BASH_LIMIT)
    for key in _PATH_KEYS if name not in _FIRST_KEY else ():
        if isinstance(tool_input.get(key), str) and tool_input[key]:
            return _squash(tool_input[key], _SUMMARY_LIMIT)
    for key in _FIRST_KEY.get(name, ()):
        if isinstance(tool_input.get(key), str) and tool_input[key]:
            return _squash(tool_input[key], _SUMMARY_LIMIT)
    if not tool_input:
        return ""
    return _squash("keys: " + ",".join(sorted(str(k) for k in tool_input)), _SUMMARY_LIMIT)


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            c.get("text") or "" for c in content if isinstance(c, dict) and c.get("type") == "text"
        )
    return ""


class ClaudeAdapter(BackendAdapter):
    backend_name = "claude-code"
    auto_delivery = DeliveryClass.QUEUE_NEXT_TURN

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.persist_session = False
        self.resume_thread_id = ""
        self.on_session_ready = None
        self.proc: Optional[subprocess.Popen] = None
        self._events: "queue.Queue[AdapterEvent]" = queue.Queue()
        self._stdin_lock = threading.Lock()
        self._reader: Optional[threading.Thread] = None
        self._stderr_reader: Optional[threading.Thread] = None
        self._pending_steers: Dict[str, Dict[str, Any]] = {}
        self._raw_path = Path(self.artifacts_dir) / "raw" / f"{self.agent_id or 'claude'}.jsonl"
        self._norm_path = Path(self.artifacts_dir) / "normalized" / f"{self.agent_id or 'claude'}.jsonl"
        self._result_text: Optional[str] = None
        self._final_parts: List[str] = []
        self._cancelled = False
        self._result_seen = False
        self._lock = threading.RLock()
        self._turn_ready = False
        self._interrupt: Optional[Dict[str, Any]] = None
        self._seen_results: set[str] = set()
        self._queued_user_sent = False
        # Track open tool_use content blocks by index so stop maps only tools.
        self._open_tool_blocks: Dict[str, str] = {}
        self._open_tool_ids: Dict[str, str] = {}
        # tool_use id -> name, for whole-message tool_use blocks and streamed starts.
        # Used to name completions and to dedupe streamed vs whole-message calls.
        self._tool_names: Dict[str, str] = {}
        self._tool_completed: set[str] = set()
        self._progress_seen: Dict[str, float] = {}
        self._clock = time.monotonic

    def _argv(self) -> List[str]:
        cmd = [
            self.binary,
            "--dangerously-skip-permissions",
            "--model",
            self.model,
        ]
        if self.effort:
            cmd += ["--effort", self.effort]
        if self.resume_thread_id:
            cmd += ["--resume", self.resume_thread_id]
        cmd += [
            "--output-format",
            "stream-json",
            "--input-format",
            "stream-json",
            "--replay-user-messages",
            "--verbose",
            "-p",
        ]
        return cmd

    def start(self, task: str) -> None:
        self._raw_path.parent.mkdir(parents=True, exist_ok=True)
        self._norm_path.parent.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            resolve_argv(self._argv(), cwd=self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cwd,
            text=True,
            encoding="utf-8",
            bufsize=1,
            **detached_popen_kwargs(),
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        # Always drain stderr so a chatty process cannot block on a full pipe.
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_reader.start()
        # Claude Code ignores a message uuid the resumed session already holds.
        self._write_user(task, client_id=str(uuid.uuid4()))

    def _write_user(self, text: str, client_id: str) -> None:
        msg = {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": text}],
            },
            "uuid": client_id,
            "parent_tool_use_id": None,
        }
        self._write_json(msg)

    def _write_json(self, msg: Dict[str, Any]) -> None:
        line = json.dumps(msg, ensure_ascii=False) + "\n"
        assert self.proc and self.proc.stdin
        with self._stdin_lock:
            self.proc.stdin.write(line)
            self.proc.stdin.flush()
        with open(self._raw_path, "a", encoding="utf-8") as f:
            f.write(">> " + line)

    def _read_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        try:
            for line in self.proc.stderr:
                with open(self._raw_path, "a", encoding="utf-8") as f:
                    f.write("stderr: " + line)
        except Exception:
            pass

    def _read_loop(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            if not line:
                continue
            with open(self._raw_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                self._events.put(AdapterEvent(kind="raw", data=line))
                continue
            if isinstance(obj, dict):
                try:
                    self._handle_obj(obj)
                except Exception as error:
                    with self._lock:
                        self._error = f"Claude stream handling failed: {error}"
                        self._exit_code = 1
                        self._done = True
                        if self._interrupt:
                            self._ack_interrupt("failed", "stream_handover_failed")
                        self._events.put(AdapterEvent(kind="error", data=self._error))
                        self._events.put(AdapterEvent(kind="done", data="stream_error"))
                    return
        # stdout closed — wait for process, but result may already have marked done
        rc = self.proc.wait()
        with self._lock:
            if self._interrupt:
                self._ack_interrupt("failed", "process_exited_before_handover")
                self._error = "Claude process exited before the interrupt handover completed"
                self._exit_code = 1
                self._events.put(AdapterEvent(kind="error", data=self._error))
            if self._exit_code is None:
                self._exit_code = rc
            if not self._done:
                self._done = True
                self._events.put(AdapterEvent(kind="done", data=str(rc)))

    def _handle_obj(self, obj: Dict[str, Any]) -> None:
        # Reader events and mailbox delivery share one transition lock. Follow-up
        # input is never sent between an unrecorded result and its state change.
        with self._lock:
            self._handle_locked(obj)

    def _handle_locked(self, obj: Dict[str, Any]) -> None:
        native_id = obj.get("session_id")
        if isinstance(native_id, str) and native_id and not self.session_id:
            self.session_id = native_id
        typ = obj.get("type")
        if typ == "control_response":
            self._handle_control_response(obj)
            return
        if typ == "system" and obj.get("subtype") == "init":
            self._turn_ready = True
            self._send_interrupt_if_ready()
        if typ == "system":
            self._handle_system(obj)
            return
        if typ == "rate_limit_event":
            self._coalesced_progress("rate_limit_event", obj)
            return
        if typ in _ROUTINE_TYPES:
            return
        if typ == "stream_event" and isinstance(obj.get("event"), dict):
            self._handle_locked(obj["event"])
            return
        if typ == "user" or typ == "user_message" or obj.get("role") == "user":
            uuid = obj.get("uuid") or ""
            content_preview = ""
            msg = obj.get("message") or obj
            content = msg.get("content") if isinstance(msg, dict) else None
            tool_results = []
            if isinstance(content, list):
                parts = []
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text":
                        parts.append(c.get("text") or "")
                    elif isinstance(c, dict) and c.get("type") == "tool_result":
                        tool_results.append(c)
                    elif isinstance(c, str):
                        parts.append(c)
                content_preview = "".join(parts)
            elif isinstance(content, str):
                content_preview = content
            for block in tool_results:
                self._tool_result(block)
            # Correlate by client UUID only — never substring match on content
            # (avoids false applied when guidance text appears inside model output).
            # Tool-result messages carry their own uuids; only pending steers ack.
            is_steer = bool(uuid) and uuid in self._pending_steers
            if content_preview.strip() or is_steer:
                self._events.put(
                    AdapterEvent(
                        kind="user_replay",
                        data=content_preview,
                        raw={"uuid": uuid, "obj": obj},
                    )
                )
            if is_steer:
                pending = self._pending_steers[uuid]
                pending["replayed"] = True
                if not pending.get("ack_emitted"):
                    pending["ack_emitted"] = True
                    self._events.put(
                        AdapterEvent(
                            kind="steer_ack",
                            data=uuid,
                            raw={
                                "promptId": uuid,
                                "status": "applied",
                                "evidence": "user_message_replay",
                            },
                        )
                    )
            return
        if typ == "content_block_start":
            block = obj.get("content_block") or {}
            if isinstance(block, dict) and block.get("type") == "tool_use":
                name = block.get("name") or "tool"
                tid = block.get("id") or ""
                key = str(obj.get("index", tid or name))
                self._open_tool_blocks[key] = name
                self._open_tool_ids[key] = tid
                if tid:
                    self._tool_names[tid] = name
                self._events.put(
                    AdapterEvent(kind="tool", data=str(name), raw=obj)
                )
            else:
                self._events.put(
                    AdapterEvent(kind="progress", data=typ or "block_start", raw=obj)
                )
            return
        if typ == "content_block_stop":
            # Only tool blocks map to tool_completed; text/thinking stops are progress.
            # Arbitrary-pop only when index is actually missing. A present unknown
            # or text index is structural progress — never a false tool_completed.
            if "index" in obj and obj.get("index") is not None:
                idx = str(obj.get("index"))
                tool_name = self._open_tool_blocks.pop(idx, None)
                tool_id = self._open_tool_ids.pop(idx, "")
            else:
                tool_name = None
                tool_id = ""
                if self._open_tool_blocks:
                    key, tool_name = self._open_tool_blocks.popitem()
                    tool_id = self._open_tool_ids.pop(key, "")
            if tool_name is not None:
                if tool_id:
                    self._tool_completed.add(tool_id)
                self._events.put(
                    AdapterEvent(kind="tool", data=f"completed:{tool_name}", raw=obj)
                )
            else:
                self._events.put(
                    AdapterEvent(kind="progress", data="block_stop", raw=obj)
                )
            return
        if typ == "content_block_delta":
            d = obj.get("delta") or {}
            if d.get("type") == "text_delta":
                t = d.get("text") or ""
                if t:
                    self._final_parts.append(t)
                    self._events.put(AdapterEvent(kind="text", data=t, raw=obj))
            return
        if typ in ("result", "result_success"):
            result_id = obj.get("uuid")
            if isinstance(result_id, str):
                if result_id in self._seen_results:
                    return
                self._seen_results.add(result_id)
            self._turn_ready = False
            if self._interrupt:
                if self._interrupt["sent"]:
                    # A result can precede its interrupt acknowledgement. Retain
                    # both barriers; neither alone authorizes the new instruction.
                    self._interrupt["result"] = obj
                    self._resume_after_interrupt()
                    return
                self._ack_interrupt("failed", "turn_ended_before_interrupt_sent")
                self._interrupt = None
            self._complete_result(obj)
            return
        self._handle_content(obj, typ)

    def _complete_result(self, obj: Dict[str, Any]) -> None:
        # Authoritative result completes the adapter even if stdin stays open.
        result = obj.get("result")
        is_error = bool(obj.get("is_error") or obj.get("error"))
        if isinstance(result, str) and result.strip() and not is_error:
            self._result_text = result
            self._final_parts = [result]
        self._result_seen = True
        self._done = True
        if is_error:
            self._exit_code = 1
            errors_list = obj.get("errors")
            errors_text = (
                "; ".join(str(x) for x in errors_list if x)
                if isinstance(errors_list, list)
                else ""
            )
            self._error = str(obj.get("error") or result or errors_text or "result_error")
            self._events.put(AdapterEvent(kind="error", data=self._error, raw=obj))
        else:
            self._exit_code = 0
        self._events.put(AdapterEvent(kind="done", data="result", raw=obj))

    def _handle_content(self, obj: Dict[str, Any], typ: str) -> None:
        if typ == "assistant":
            msg = obj.get("message") or obj
            content = msg.get("content") if isinstance(msg, dict) else None
            if isinstance(content, list):
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text" and c.get("text"):
                        self._final_parts.append(c["text"])
                        self._events.put(AdapterEvent(kind="text", data=c["text"], raw=obj))
                    elif isinstance(c, dict) and c.get("type") == "tool_use":
                        self._tool_started(c)
            return
        if typ == "error" or obj.get("error"):
            self._error = str(obj.get("error") or obj)
            self._events.put(AdapterEvent(kind="error", data=self._error, raw=obj))
            return
        self._events.put(AdapterEvent(kind="progress", data=typ or "event", raw=obj))

    def _tool_started(self, block: Dict[str, Any]) -> None:
        name = str(block.get("name") or "tool")
        tid = str(block.get("id") or "")
        if tid and tid in self._tool_names:
            return  # already announced via streamed content_block_start
        if tid:
            self._tool_names[tid] = name
        summary = summarize_tool_input(name, block.get("input"))
        self._events.put(
            AdapterEvent(
                kind="tool",
                data=f"{name}: {summary}" if summary else name,
                raw={"tool_use_id": tid, "name": name},
            )
        )

    def _tool_result(self, block: Dict[str, Any]) -> None:
        tid = str(block.get("tool_use_id") or "")
        if tid in self._tool_completed:
            return  # already completed via streamed content_block_stop
        name = self._tool_names.get(tid) or "tool"
        if tid:
            self._tool_completed.add(tid)
        failed = bool(block.get("is_error"))
        data = f"completed:{name}"
        if failed:
            detail = _squash(_result_text(block.get("content")), 100)
            data += " [error]" + (f" {detail}" if detail else "")
        self._events.put(
            AdapterEvent(
                kind="tool",
                data=data,
                raw={"tool_use_id": tid, "name": name, "is_error": failed},
            )
        )

    def _coalesced_progress(self, label: str, obj: Dict[str, Any]) -> None:
        """Emit a progress label at most once per window; later repeats are dropped."""
        now = self._clock()
        last = self._progress_seen.get(label)
        if last is not None and now - last < _PROGRESS_COALESCE_SECONDS:
            return
        self._progress_seen[label] = now
        self._events.put(AdapterEvent(kind="progress", data=label, raw={"type": obj.get("type"), "subtype": obj.get("subtype")}))

    def _handle_system(self, obj: Dict[str, Any]) -> None:
        subtype = str(obj.get("subtype") or "")
        if subtype == "init":
            self._events.put(AdapterEvent(kind="progress", data="system:init",
                                          raw={"type": "system", "subtype": "init"}))
            return
        if subtype == "hook_response":
            failed = obj.get("outcome") not in (None, "success") or obj.get("exit_code") not in (None, 0)
            if failed:
                self._coalesced_progress("system:hook_failed", obj)
            return
        if subtype in _ROUTINE_SYSTEM:
            return
        if subtype in ("compact_boundary", "api_retry"):
            detail = obj.get("error") or obj.get("trigger") or ""
            label = f"system:{subtype}" + (f" {_squash(detail, 80)}" if detail else "")
            self._events.put(AdapterEvent(kind="progress", data=label,
                                          raw={"type": "system", "subtype": subtype}))
            return
        self._coalesced_progress(f"system:{subtype or 'unknown'}", obj)

    def poll_events(self) -> Iterator[AdapterEvent]:
        while True:
            try:
                yield self._events.get_nowait()
            except queue.Empty:
                break
        # The reader owns EOF/result transitions. Observing process exit here
        # can race buffered stdout and incorrectly complete an unfinished handover.

    def _queue_class(self) -> DeliveryClass:
        # Claude Code queues stream-json messages sent while work is in flight
        # as their own later turn; replay only proves the backend accepted it.
        return DeliveryClass.QUEUE_NEXT_TURN

    def _interrupt_class(self) -> DeliveryClass:
        return DeliveryClass.CANCEL_AND_SEND

    def _ack_interrupt(self, status: str, evidence: str) -> None:
        assert self._interrupt
        self._events.put(AdapterEvent(kind="steer_ack", data=self._interrupt["client_id"], raw={
            "promptId": self._interrupt["client_id"], "status": status, "evidence": evidence}))

    def _send_interrupt_if_ready(self) -> None:
        pending = self._interrupt
        if pending and self._turn_ready and not pending["sent"]:
            pending["sent"] = True
            self._write_json({"type": "control_request", "request_id": pending["request_id"],
                              "request": {"subtype": "interrupt"}})

    def _handle_control_response(self, obj: Dict[str, Any]) -> None:
        response = obj.get("response")
        pending = self._interrupt
        if not isinstance(response, dict) or not pending or response.get("request_id") != pending["request_id"]:
            return
        if response.get("subtype") != "success":
            self._ack_interrupt("rejected", "interrupt_rejected")
            previous_result = pending["result"]
            self._interrupt = None
            if previous_result is not None:
                self._complete_result(previous_result)
            return
        receipt = response.get("response") or {}
        if not isinstance(receipt, dict) or receipt.get("still_queued"):
            # Native queue ownership is outside this single-turn handover. Never
            # erase accepted instructions or mistake a queued result for ours.
            self._ack_interrupt("failed", "interrupt_queue_unresolved")
            self._error = "Claude interrupt left queued work; cancel or inspect the native session"
            self._events.put(AdapterEvent(kind="error", data=self._error, raw=obj))
            # Keep the session and its already-accepted native queue alive. No
            # follow-up is sent; caller can inspect or explicitly cancel it.
            return
        pending["acknowledged"] = True
        self._ack_interrupt("queued", "interrupt_acknowledged_waiting_turn_end")
        self._resume_after_interrupt()

    def _resume_after_interrupt(self) -> None:
        pending = self._interrupt
        if not pending or not pending["acknowledged"] or pending["result"] is None:
            return
        self._events.put(AdapterEvent(kind="turn_completed", data="interrupted_turn_ended", raw=pending["result"]))
        self._final_parts = []
        self._result_text = None
        self._open_tool_blocks.clear()
        self._open_tool_ids.clear()
        self._interrupt = None
        self._write_user(pending["content"], client_id=pending["client_id"])

    def steer(self, content: str, mode: str, client_id: str) -> SteerResult:
        with self._lock:
            return self._steer_locked(content, mode, client_id)

    def _steer_locked(self, content: str, mode: str, client_id: str) -> SteerResult:
        if self._done:
            return SteerResult(
                ok=False,
                delivery_class=self.auto_delivery,
                status="rejected",
                error="backend already completed",
            )
        try:
            dclass = self.map_mode(mode)
        except NotImplementedError as e:
            return SteerResult(
                ok=False,
                delivery_class=self.auto_delivery,
                status="rejected",
                error=str(e),
            )
        self._pending_steers[client_id] = {"content": content, "replayed": False}
        if self._interrupt or (mode == "interrupt" and self._queued_user_sent):
            return SteerResult(ok=False, delivery_class=dclass, status="rejected",
                               error="Claude handover or queued input is unresolved; no instruction sent")
        try:
            if mode == "interrupt":
                self._interrupt = {"client_id": client_id, "content": content, "sent": False,
                                   "request_id": "interrupt_" + uuid.uuid4().hex,
                                   "acknowledged": False, "result": None}
                self._send_interrupt_if_ready()
            else:
                self._queued_user_sent = True
                self._write_user(content, client_id=client_id)
        except Exception as e:
            return SteerResult(
                ok=False,
                delivery_class=dclass,
                status="failed",
                error=str(e),
                meta={"promptId": client_id},
            )
        # Non-blocking: return request_sent immediately so the supervisor can
        # accept more mailbox work. Replay correlation (by client UUID) emits
        # an async steer_ack → applied when the user message is re-emitted.
        if self._pending_steers.get(client_id, {}).get("replayed"):
            return SteerResult(
                ok=True,
                delivery_class=dclass,
                status="applied",
                evidence="user_message_replay",
                meta={"promptId": client_id},
            )
        return SteerResult(
            ok=True,
            delivery_class=dclass,
            status="request_sent",
            evidence=("interrupt_request_sent" if self._interrupt and self._interrupt["sent"]
                      else "waiting_native_turn_start" if self._interrupt else "stdin_write"),
            meta={"promptId": client_id},
        )

    def child_pid(self) -> Optional[int]:
        return self.proc.pid if self.proc else None

    def cancel(self) -> None:
        self._cancelled = True
        if self.proc and self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
            except Exception:
                pass
            kill_process_group(self.proc.pid, timeout=3.0)
        self._done = True

    def final_text(self) -> str:
        if self._result_text is not None:
            return self._result_text
        return "".join(self._final_parts)

    def close(self) -> None:
        self.cancel()
