#!/usr/bin/env python3
"""Regression checks for a single automatic steer on repeated Codex waits."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from steer.poll_watchdog import PollWatchdog


def call(name, call_id="call", **args):
    return dict(type="function_call", name=name, call_id=call_id, arguments=json.dumps(args))


class PollWatchdogTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.rollout = Path(state.name) / "rollout.jsonl"
        self.watchdog = PollWatchdog(self.rollout, 0)

    def append(self, *items, complete=True):
        with self.rollout.open("a") as stream:
            for item in items:
                stream.write(json.dumps(dict(type="response_item", payload=item)))
                if complete:
                    stream.write("\n")

    def test_three_consecutive_empty_writes_on_same_session(self):
        poll = call("write_stdin", session_id=17, chars="")
        self.append(poll, poll)
        self.assertIsNone(self.watchdog.scan())
        self.append(poll)
        self.assertEqual(self.watchdog.scan(), "terminal")

    def test_other_work_or_target_resets_streak(self):
        poll = call("write_stdin", session_id=17, chars="")
        self.append(poll, poll, call("write_stdin", session_id=19, chars=""),
                    poll, poll, call("write_stdin", session_id=17, chars="hello"),
                    poll, poll, call("exec_command", cmd="true"), poll, poll)
        self.assertIsNone(self.watchdog.scan())

    def test_code_mode_poll_and_waits_on_its_cell_count_as_one_target(self):
        self.append(
            dict(type="custom_tool_call", name="exec", call_id="code",
                 input='let r = await tools.write_stdin({session_id: 17, chars: "", yield_time_ms: 1000}); text(r);'),
            dict(type="custom_tool_call_output", call_id="code", output="Script running with cell ID 42"),
            call("wait", cell_id="42"), call("wait", cell_id="42"),
        )
        self.assertEqual(self.watchdog.scan(), "terminal")

    def test_direct_cell_polls_and_incomplete_line(self):
        poll = call("wait", cell_id="42")
        self.append(poll, poll)
        self.append(poll, complete=False)
        self.assertIsNone(self.watchdog.scan())
        with self.rollout.open("a") as stream:
            stream.write("\n")
        self.assertEqual(self.watchdog.scan(), "cell")

    def test_resume_boundary_excludes_old_streak(self):
        poll = call("wait", cell_id="42")
        self.append(poll, poll, poll)
        resumed = PollWatchdog(self.rollout, self.rollout.stat().st_size)
        self.append(poll, poll)
        self.assertIsNone(resumed.scan())
        self.append(poll)
        self.assertEqual(resumed.scan(), "cell")


if __name__ == "__main__":
    unittest.main()
