import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "coordinator_mode.py"))
SKILL = os.path.join(os.path.dirname(os.path.dirname(SCRIPT)), "SKILL.md")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home = os.path.join(self.tmp, "state")
        self.project = os.path.join(self.tmp, "My Project")
        os.mkdir(self.project)

    def run_cli(self, *args, env=None, stdin=None):
        e = {k: v for k, v in os.environ.items()
             if k not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "XDG_STATE_HOME")}
        e["COORDINATOR_MODE_HOME"] = self.home
        e.update(env or {})
        return subprocess.run([sys.executable, SCRIPT, *args], input=stdin, env=e,
                              capture_output=True, text=True)

    def hook(self, event, raw=None):
        return self.run_cli("hook", stdin=raw if raw is not None else json.dumps(event))

    def activate(self, session="s1", journal=None):
        journal = journal or os.path.join(self.tmp, "j.md")
        r = self.run_cli("on", "--journal", journal, "--executors", "codex-1", "--session", session)
        self.assertEqual(r.returncode, 0, r.stderr)
        return journal

    def pointer_file(self, session):
        return os.path.join(self.home, "sessions", hashlib.sha256(session.encode()).hexdigest() + ".json")


class SessionTests(Base):
    def test_round_trip_each_source(self):
        cases = [({"CLAUDE_CODE_SESSION_ID": "a"}, []), ({"CODEX_THREAD_ID": "b"}, []),
                 ({}, ["--session", "c"]),
                 ({"CLAUDE_CODE_SESSION_ID": "same", "CODEX_THREAD_ID": "same"}, [])]
        for env, extra in cases:
            with self.subTest(env=env, extra=extra):
                j = os.path.join(self.tmp, "rt.md")
                r = self.run_cli("on", "--journal", j, *extra, env=env)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("COORDINATOR MODE ACTIVE", r.stdout)
                s = self.run_cli("status", *extra, env=env)
                self.assertIn("Journal: " + j, s.stdout)
                self.assertIn("Skill: " + SKILL, s.stdout)
                self.assertIn("Executors: not chosen yet", s.stdout)
                o = self.run_cli("off", *extra, env=env)
                self.assertEqual(o.stdout.strip(), "Coordinator Mode off for this session. Journal kept: " + j)
                self.assertTrue(os.path.exists(j))
                s = self.run_cli("status", *extra, env=env)
                self.assertEqual(s.stdout.strip(), "Coordinator Mode is not active for this session.")

    def test_session_flag_wins_over_env(self):
        self.activate("flag")
        r = self.run_cli("status", "--session", "flag", env={"CLAUDE_CODE_SESSION_ID": "other"})
        self.assertIn("Journal:", r.stdout)

    def test_conflicting_variables_refused(self):
        r = self.run_cli("status", env={"CLAUDE_CODE_SESSION_ID": "a", "CODEX_THREAD_ID": "b"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("--session", r.stderr)
        self.assertIn("CLAUDE_CODE_SESSION_ID", r.stderr)
        self.assertIn("CODEX_THREAD_ID", r.stderr)

    def test_no_session_refused(self):
        for cmd in (["status"], ["off"], ["on", "--journal", os.path.join(self.tmp, "x.md")]):
            r = self.run_cli(*cmd)
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn("--session <id>", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "x.md")))

    def test_off_without_pointer_exits_zero(self):
        r = self.run_cli("off", "--session", "nobody")
        self.assertEqual(r.returncode, 0)
        self.assertIn("not active", r.stdout)

    def test_pointer_file_named_by_hash_and_has_fields(self):
        j = self.activate("weird/../id")
        with open(self.pointer_file("weird/../id")) as f:
            data = json.load(f)
        self.assertEqual(data["session"], "weird/../id")
        self.assertEqual(data["journal"], j)
        self.assertEqual(data["executors"], "codex-1")
        datetime.datetime.fromisoformat(data["activated_at"])


class OnTests(Base):
    def test_project_task_creates_journal_with_template(self):
        r = self.run_cli("on", "--project", self.project, "--task", "Fix the Bug!!", "--session", "s")
        self.assertEqual(r.returncode, 0, r.stderr)
        digest = hashlib.sha256(self.project.encode()).hexdigest()[:8]
        name = datetime.date.today().isoformat() + "-fix-the-bug.md"
        path = os.path.join(self.home, "journals", "My Project-" + digest, name)
        self.assertIn("Journal: " + path, r.stdout)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("# Coordinator journal: fix-the-bug\n\nCOORDINATOR MODE ACTIVE"))
        self.assertIn("Journal: " + path + "\n", text)
        self.assertIn("Project: " + self.project + "\n", text)
        self.assertIn("Started: " + datetime.date.today().isoformat(), text)
        for h in ("Goal and constraints", "Decisions and approvals", "Invariants", "Verification plan",
                  "Work items", "Workers", "Accepted results and evidence",
                  "Open questions and blockers", "Next action", "Log"):
            self.assertIn("\n## " + h + "\n", text)
        self.assertTrue(text.index(r.stdout.strip().splitlines()[0]) < text.index("## Goal"))

    def test_long_slug_truncated_and_empty_slug_refused(self):
        r = self.run_cli("on", "--project", self.project, "--task", "a" * 80, "--session", "s")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-" + "a" * 48 + ".md", r.stdout)
        r = self.run_cli("on", "--project", self.project, "--task", "!!!", "--session", "s")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--task", r.stderr)

    def test_missing_project_refused(self):
        r = self.run_cli("on", "--project", os.path.join(self.tmp, "nope"), "--task", "x", "--session", "s")
        self.assertEqual(r.returncode, 2)
        self.assertIn("on --project", r.stderr)

    def test_existing_journal_untouched(self):
        j = os.path.join(self.tmp, "keep.md")
        body = b"# mine\r\nnot a template \xc3\xa9\n"
        with open(j, "wb") as f:
            f.write(body)
        self.activate("s", journal=j)
        with open(j, "rb") as f:
            self.assertEqual(f.read(), body)

    def test_second_on_replaces_pointer(self):
        a, b = os.path.join(self.tmp, "a.md"), os.path.join(self.tmp, "b.md")
        self.activate("s", journal=a)
        self.activate("s", journal=b)
        s = self.run_cli("status", "--session", "s").stdout
        self.assertIn("Journal: " + b, s)
        self.assertNotIn(a, s)

    def test_relative_journal_refused_with_next_command(self):
        r = self.run_cli("on", "--journal", "rel/j.md", "--session", "s")
        self.assertEqual(r.returncode, 2)
        self.assertIn("absolute", r.stderr)
        self.assertIn("on --journal /", r.stderr)
        self.assertFalse(os.path.exists(self.pointer_file("s")))

    def test_missing_location_refused(self):
        r = self.run_cli("on", "--session", "s")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--project <dir> --task <slug>", r.stderr)

    def test_skill_override_and_state_root_fallbacks(self):
        r = self.run_cli("on", "--journal", os.path.join(self.tmp, "j.md"), "--skill", "/x/SKILL.md",
                         "--session", "s")
        self.assertIn("Skill: /x/SKILL.md", r.stdout)
        xdg = os.path.join(self.tmp, "xdg")
        r = self.run_cli("on", "--journal", os.path.join(self.tmp, "j2.md"), "--session", "s",
                         env={"COORDINATOR_MODE_HOME": "", "XDG_STATE_HOME": xdg})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isdir(os.path.join(xdg, "coordinator-mode", "sessions")))


ROSTER = ('- review: opencode-go-deepseek-v4.1-flash (max) - user 2026-12-06: "review via deepseek flash max"\n'
          '- implementation: devin, DEVIN_MODEL=swe-2-1-max, up to 2 - user 2026-12-06: "swe 2.1 max"')


def write_journal(path, roster=ROSTER, executors="old-exec"):
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Coordinator journal: old\n\nExecutors: %s\n\n## Roster\n\n%s\n\n"
                "## Goal and constraints\n\n- something\n" % (executors, roster))
    return path


class RosterTests(Base):
    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_template_seeds_roster_under_capsule(self):
        j = self.activate("s1")
        text = self.read(j)
        self.assertIn("\n## Roster\n\n- executors: codex-1\n\n## Goal and constraints\n", text)
        self.assertLess(text.index("COORDINATOR MODE ACTIVE"), text.index("## Roster"))
        self.assertNotIn("Predecessor:", text)

    def test_predecessor_roster_copied_verbatim(self):
        old = write_journal(os.path.join(self.tmp, "old.md"))
        new = os.path.join(self.tmp, "new.md")
        r = self.run_cli("on", "--journal", new, "--predecessor", old, "--session", "s")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.read(new)
        self.assertIn("Predecessor: " + old + "\n\n## Roster\n\n" + ROSTER + "\n\n## Goal", text)
        self.assertIn("Executors: old-exec\n", text)
        self.assertIn(ROSTER, r.stdout)

    def test_predecessor_without_roster_falls_back_to_executors_line(self):
        old = os.path.join(self.tmp, "legacy.md")
        with open(old, "w", encoding="utf-8") as f:
            f.write("# legacy\nExecutors: luna max; review: deepseek-v4.1-flash max\n\n## Log\n")
        new = os.path.join(self.tmp, "new.md")
        r = self.run_cli("on", "--journal", new, "--predecessor", old, "--executors", "mine", "--session", "s")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.read(new)
        self.assertIn("## Roster\n\n- executors: luna max; review: deepseek-v4.1-flash max\n", text)
        self.assertIn("Executors: mine\n", text)

    def test_bad_predecessor_refused_without_side_effects(self):
        empty = os.path.join(self.tmp, "empty.md")
        with open(empty, "w", encoding="utf-8") as f:
            f.write("# nothing here\n")
        new = os.path.join(self.tmp, "new.md")
        for pred, needle in (("rel/old.md", "absolute"), (os.path.join(self.tmp, "nope.md"), "cannot be read"),
                             (empty, "Roster")):
            with self.subTest(pred=pred):
                r = self.run_cli("on", "--journal", new, "--predecessor", pred, "--session", "s")
                self.assertEqual(r.returncode, 2)
                self.assertIn(needle, r.stderr)
                self.assertFalse(os.path.exists(new))
                self.assertFalse(os.path.exists(self.pointer_file("s")))

    def test_status_and_hooks_print_roster(self):
        j = write_journal(os.path.join(self.tmp, "j.md"))
        self.activate("s1", journal=j)
        status = self.run_cli("status", "--session", "s1").stdout
        start = self.hook({"hook_event_name": "SessionStart", "session_id": "s1"}).stdout
        pre = self.hook({"hook_event_name": "PreCompact", "session_id": "s1"}).stdout
        for out in (status, start, pre):
            self.assertIn("\n\n", out)
            self.assertTrue(out.rstrip().endswith(ROSTER.splitlines()[-1]), out)
            self.assertNotIn("## Goal", out)
            self.assertNotIn("- something", out)
        self.assertIn("launch each role on the profile", start)
        self.assertIn("verbatim in the summary as well", pre)

    def test_long_roster_truncated_and_missing_journal_silent(self):
        j = write_journal(os.path.join(self.tmp, "j.md"), roster="- x" * 2000)
        self.activate("s1", journal=j)
        out = self.hook({"hook_event_name": "SessionStart", "session_id": "s1"}).stdout
        self.assertIn("(truncated; read the Roster section of the journal)", out)
        self.assertLess(len(out), 4000)
        os.remove(j)
        r = self.hook({"hook_event_name": "SessionStart", "session_id": "s1"})
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Roster", r.stdout)
        self.assertIn("Journal: " + j, r.stdout)


class GuardTests(Base):
    def guard(self, command, session="s1", camel=False, raw=None, **extra):
        if camel:
            event = {"sessionId": session, "toolName": "run_command", "toolInput": {"CommandLine": command}}
        else:
            event = {"session_id": session, "tool_name": "Bash", "tool_input": {"command": command}}
        event.update(extra)
        return self.run_cli("guard", stdin=raw if raw is not None else json.dumps(event))

    def setUp(self):
        super().setUp()
        self.activate("s1", journal=write_journal(os.path.join(self.tmp, "j.md")))

    def assert_allowed(self, r):
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def deny_reason(self, r, camel=False):
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        if camel:
            self.assertEqual(out["decision"], "deny")
            return out["reason"]
        hso = out["hookSpecificOutput"]
        self.assertEqual((hso["hookEventName"], hso["permissionDecision"]), ("PreToolUse", "deny"))
        return hso["permissionDecisionReason"]

    def test_roster_profiles_allowed(self):
        for cmd in ('porch review ask -a opencode-go-deepseek-v4.1-flash "review the diff"',
                    '"$PORCH" delegate -a devin --detach "implement X" && echo started',
                    'cd /p && /opt/porch/scripts/porch review ask -a devin --researcher=devin "q"'):
            with self.subTest(cmd=cmd):
                self.assert_allowed(self.guard(cmd))

    def test_off_roster_agent_denied(self):
        r = self.guard('porch review ask -a opencode-go-deepseek-v4-pro "review the diff"')
        reason = self.deny_reason(r)
        self.assertIn("-a opencode-go-deepseek-v4-pro", reason)
        self.assertIn(ROSTER.splitlines()[0], reason)
        self.assertIn("add it to the Roster with the user's words, or mark it as your own choice there, "
                      "then retry", reason)

    def test_off_roster_researcher_denied(self):
        reason = self.deny_reason(self.guard(
            '"${PORCH}" review ask -a devin --researcher grok-fast --assignment "design"'))
        self.assertIn("--researcher grok-fast", reason)
        self.assertNotIn("-a devin", reason)

    def test_non_porch_commands_allowed(self):
        for cmd in ("ls -la", "porch delegate status RUN1", "porch --list-agents",
                    'git commit -m "porch delegate -a opencode-go-deepseek-v4-pro"',
                    "echo porch delegate -a grok"):
            with self.subTest(cmd=cmd):
                self.assert_allowed(self.guard(cmd))

    def test_no_pointer_subagent_and_other_tools_silent(self):
        bad = "porch delegate -a grok t"
        self.assert_allowed(self.guard(bad, session="ghost"))
        self.assert_allowed(self.guard(bad, agent_id="sub-1"))
        self.assert_allowed(self.run_cli("guard", stdin=json.dumps(
            {"session_id": "s1", "tool_name": "Write", "tool_input": {"command": bad}})))

    def test_antigravity_payload(self):
        self.assert_allowed(self.guard("porch delegate -a devin t", camel=True))
        reason = self.deny_reason(self.guard("porch delegate -a grok t", camel=True), camel=True)
        self.assertIn("-a grok", reason)
        r = self.run_cli("guard", stdin=json.dumps(
            {"sessionId": "s1", "toolName": "Bash", "toolInput": {"CommandLine": "porch delegate -a grok t"}}))
        self.assert_allowed(r)

    def test_unreadable_journal_denied_with_next_step(self):
        os.remove(os.path.join(self.tmp, "j.md"))
        reason = self.deny_reason(self.guard("porch delegate -a devin t"))
        self.assertIn("cannot be read", reason)
        self.assertIn(" off", reason)

    def test_malformed_input_never_blocks(self):
        for raw in ("not json", "", "[1]",
                    json.dumps({"session_id": "s1", "tool_name": "Bash", "tool_input": "porch delegate -a x"}),
                    json.dumps({"session_id": "s1", "tool_name": "Bash", "tool_input": {}})):
            with self.subTest(raw=raw):
                r = self.guard(None, raw=raw)
                self.assertEqual((r.returncode, r.stdout), (0, ""))
                self.assertIn("not blocking", r.stderr)


class HookTests(Base):
    def test_nothing_without_pointer(self):
        for name in ("SessionStart", "PreCompact"):
            r = self.hook({"hook_event_name": name, "session_id": "ghost"})
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_session_start_text(self):
        j = self.activate("s1")
        r = self.hook({"hook_event_name": "SessionStart", "session_id": "s1"})
        self.assertEqual(r.returncode, 0)
        self.assertIn("Skill: " + SKILL + "\nJournal: " + j + "\nExecutors: codex-1\n", r.stdout)
        self.assertIn("Your context was just compacted, cleared or resumed.", r.stdout)
        self.assertNotIn("Keep the following", r.stdout)

    def test_pre_compact_text(self):
        j = self.activate("s1")
        r = self.hook({"hook_event_name": "PreCompact", "session_id": "s1"})
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith(
            "This session is in Coordinator Mode. Keep the following five lines verbatim"))
        self.assertIn("Skill: " + SKILL + "\nJournal: " + j + "\nExecutors: codex-1\nAfter any", r.stdout)
        self.assertIn("ids of workers that are still running.", r.stdout)

    def test_other_session_and_other_events_silent(self):
        self.activate("s1")
        for ev in ({"hook_event_name": "SessionStart", "session_id": "s2"},
                   {"hook_event_name": "Stop", "session_id": "s1"},
                   {"session_id": "s1"},
                   {"hook_event_name": "SessionStart"},
                   {"hook_event_name": "SessionStart", "session_id": ""}):
            r = self.hook(ev)
            self.assertEqual((r.returncode, r.stdout), (0, ""), ev)

    def test_subagent_silent(self):
        self.activate("s1")
        r = self.hook({"hook_event_name": "PreCompact", "session_id": "s1", "agent_id": "sub-9"})
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = self.hook({"hook_event_name": "PreCompact", "session_id": "s1", "agent_id": ""})
        self.assertIn("Coordinator Mode", r.stdout)

    def test_malformed_stdin(self):
        self.activate("s1")
        for raw in ("not json", "", "[1]"):
            r = self.hook(None, raw=raw)
            self.assertEqual((r.returncode, r.stdout), (1, ""), raw)
            self.assertTrue(r.stderr.strip())

    def test_corrupt_pointer(self):
        self.activate("s1")
        for content in ("{broken", "[]", json.dumps({"skill": "x"})):
            with open(self.pointer_file("s1"), "w") as f:
                f.write(content)
            r = self.hook({"hook_event_name": "SessionStart", "session_id": "s1"})
            self.assertEqual((r.returncode, r.stdout), (1, ""), content)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        s = self.run_cli("status", "--session", "s1")
        self.assertEqual(s.returncode, 1)
        self.assertIn("off --session s1", s.stderr)
        self.assertEqual(self.run_cli("off", "--session", "s1").returncode, 0)
        self.assertFalse(os.path.exists(self.pointer_file("s1")))


if __name__ == "__main__":
    unittest.main()
