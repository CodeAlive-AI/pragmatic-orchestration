"""Antigravity CLI steerable adapter: `agy acp` same-turn steering + cancel.

Wire facts verified against agy 1.5.4 (live probes, 2026-11-10):
- A second `session/prompt` sent while a turn runs is injected into that
  turn (the server sends the user message to the same conversation without a
  new update stream); every in-flight request resolves when the turn ends.
- `session/cancel` (notification) resolves the running prompt with
  stopReason "cancelled"; the next prompt keeps the conversation context.
- Model and thinking level are per-session config options:
  `session/set_config_option {configId: "model"}` accepts a family
  (`gemini-4-hydrogen`) or an effort-suffixed id (`gemini-4-hydrogen-high`);
  `{configId: "thought_level"}` takes low|medium|high where the model offers
  it. Unknown values fail with JSON-RPC -32602, so a bad profile fails the
  launch instead of silently running the account's default model.
- Updates include `user_message_chunk` echoes of every prompt; they are
  progress only and never part of the answer.
- `--dangerously-skip-permissions` auto-approves tool calls for the
  full-access delegate; explicit deny rules in the user's settings still apply.

Background work (live probes on agy 1.6.4, 2026-12-25): a `run_command` that
outlasts its `WaitMsBeforeAsync` moves to the background, and a subagent runs
there. Since 1.5.15 `session/prompt` stays open across them and resolves once
the work and the agent's follow-up are done, so the prompt response is the end
of the run (google-antigravity/antigravity-cli#1461). `IsDaemon` tool calls
(dev servers, watchers) do not hold the turn. Two `end_turn`s are failures:
- a non-daemon tool call is still open: agy older than 1.5.15, or a turn that
  broke off;
- the last message is agy's quota notice: agy reports an exhausted quota as
  answer text and a normal `end_turn`.
`session/cancel` and `session/close` stop background tasks and subagents;
close is sent before the process is killed.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .acp_turn import AcpTurnAdapter

# Capability chatter re-sent while skills load and on every config change.
_SILENT_UPDATES = frozenset({"available_commands_update", "config_option_update"})
# ACP tool call statuses are pending|in_progress|completed|failed; "cancelled"
# is accepted defensively. An unknown status never closes a call.
_TOOL_CLOSED_STATUSES = frozenset({"completed", "failed", "cancelled", "canceled"})
# The whole of agy's own notice, so an answer that quotes it is not a match.
_QUOTA_NOTICE = re.compile(r"\s*⚠\s*Individual quota reached\.[^\n]*\s*\Z")
_CLOSE_TIMEOUT_S = 5.0


class AgyAdapter(AcpTurnAdapter):
    backend_name = "antigravity-cli"
    raw_name = "agy"

    def _argv(self) -> List[str]:
        return [self.binary, "acp", "--dangerously-skip-permissions"]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Written by the reader thread, read by the prompt waiter, under _lock.
        self._open_tools: Dict[str, str] = {}  # toolCallId -> title
        self._last_message = ""

    def _end_turn_problem(self) -> str:
        if _QUOTA_NOTICE.match(self._last_message):
            return f"quota_exceeded: {self._last_message.strip()}"
        if self._open_tools:
            names = ", ".join(f"{t} ({cid})" for cid, t in list(self._open_tools.items())[:5])
            return (f"end_turn_with_open_tools: {names}; agy ended the turn before this work "
                    "finished (agy older than 1.5.15 always does: run `agy update`)")
        return ""

    def _track_update(self, update: Dict[str, Any]) -> None:
        kind = update.get("sessionUpdate") or update.get("type")
        if kind == "agent_message_chunk":
            content = update.get("content")
            text = content.get("text") if isinstance(content, dict) else content
            if text:
                self._last_message = str(text)
            return
        call_id = str(update.get("toolCallId") or "")
        if kind not in ("tool_call", "tool_call_update") or not call_id:
            return
        if str(update.get("status") or "").lower() in _TOOL_CLOSED_STATUSES:
            self._open_tools.pop(call_id, None)
        elif kind == "tool_call" and not self._is_daemon_tool(update):
            self._open_tools[call_id] = str(update.get("title") or update.get("kind") or "tool")

    def _is_daemon_tool(self, update: Dict[str, Any]) -> bool:
        for key in ("rawInput", "args"):
            value = update.get(key)
            if isinstance(value, dict) and value.get("IsDaemon") is True:
                return True
        return False

    def _send_prompt(self, text: str, *, client_id: str) -> Any:
        with self._lock:
            if not self._in_flight:
                # A new turn: whatever a cancelled one left open is stopped.
                self._open_tools.clear()
                self._last_message = ""
        return super()._send_prompt(text, client_id=client_id)

    def _close_session(self) -> None:
        if not self.rpc or not self.session_id:
            return
        self.rpc.request("session/close", {"sessionId": self.session_id},
                         timeout=_CLOSE_TIMEOUT_S)

    def _configure_session(self) -> None:
        assert self.rpc and self.session_id
        if self.model:
            self._set_option("model", self.model)
        if self.effort:
            self._set_option("thought_level", self.effort)

    def _set_option(self, config_id: str, value: str) -> None:
        assert self.rpc and self.session_id
        try:
            self.rpc.request(
                "session/set_config_option",
                {"sessionId": self.session_id, "configId": config_id, "value": value},
                timeout=30.0,
            )
        except Exception as e:
            raise RuntimeError(f"agy rejected {config_id}={value!r}: {e}") from e

    def _on_session_update(self, params: Dict[str, Any]) -> None:
        update = params.get("update") if isinstance(params.get("update"), dict) else {}
        if (update.get("sessionUpdate") or update.get("type")) in _SILENT_UPDATES:
            return
        with self._lock:
            self._track_update(update)
        super()._on_session_update(params)
