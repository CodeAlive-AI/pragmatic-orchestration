#!/usr/bin/env python3
"""Coordinator Mode: remember per session where the skill and journal are,
remind the session after compaction (hook), and refuse porch launches on
profiles missing from the journal's Roster (guard). Standard library only."""
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile

SELF = os.path.abspath(__file__)
SCRIPT = os.path.basename(SELF)
CAPSULE = """COORDINATOR MODE ACTIVE (this session only; workers do not inherit it)
Skill: {skill}
Journal: {journal}
Executors: {executors}
After any compaction, reset or resume: reread the skill and the journal before anything else."""
SESSION_START = """COORDINATOR MODE ACTIVE (this session only; workers do not inherit it)
Skill: {skill}
Journal: {journal}
Executors: {executors}
Your context was just compacted, cleared or resumed. Before any other action, reread the skill file and the journal in full, then check the workers the journal lists before starting or repeating work. You plan, design verification, delegate and accept; implementation normally stays with executors."""
PRE_COMPACT = """This session is in Coordinator Mode. Keep the following five lines verbatim at the top of the summary:
""" + CAPSULE + """
Also keep: the user's current goal and latest instructions, decisions and approvals not yet written to the journal, and the ids of workers that are still running."""
ROSTER_HEADER = ("Roster (the user's model choices, from the journal; launch each role on the profile "
                 "named here, and treat shorthand such as \"DeepSeek reviewer\" as this entry):")
ROSTER_KEEP = "Keep this Roster from the journal verbatim in the summary as well (the user's model choices):"
ROSTER_LIMIT = 3000
DEFAULT_EXECUTORS = "not chosen yet"
TEMPLATE = """# Coordinator journal: {title}

{capsule}
Project: {project}
Started: {date}
{predecessor}
## Roster

{roster}

## Goal and constraints

## Decisions and approvals

## Invariants

## Verification plan

## Work items

## Workers

## Accepted results and evidence

## Open questions and blockers

## Next action

## Log
"""


def die(msg, code=2):
    sys.stderr.write(msg.rstrip("\n") + "\n")
    sys.exit(code)


def state_root():
    if os.environ.get("COORDINATOR_MODE_HOME"):
        return os.environ["COORDINATOR_MODE_HOME"]
    if os.environ.get("XDG_STATE_HOME"):
        return os.path.join(os.environ["XDG_STATE_HOME"], "coordinator-mode")
    return os.path.join(os.path.expanduser("~"), ".local", "state", "coordinator-mode")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pointer_path(session):
    return os.path.join(state_root(), "sessions", sha(session) + ".json")


def load_pointer(session):
    """Return the pointer dict, None if absent; ValueError if unreadable."""
    path = pointer_path(session)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ValueError("cannot read session pointer %s (%s)" % (path, e))
    if not isinstance(data, dict) or not all(
            isinstance(data.get(k), str) for k in ("skill", "journal", "executors")):
        raise ValueError("session pointer %s is corrupt" % path)
    return data


def write_atomic(path, text):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def resolve_session(arg):
    if arg:
        return arg
    claude = os.environ.get("CLAUDE_CODE_SESSION_ID")
    codex = os.environ.get("CODEX_THREAD_ID")
    if claude and codex and claude != codex:
        die("Both CLAUDE_CODE_SESSION_ID (%s) and CODEX_THREAD_ID (%s) are set and differ.\n"
            "Rerun with the id of this session: %s <command> --session <id>" % (claude, codex, SCRIPT))
    if claude or codex:
        return claude or codex
    die("No session id: neither CLAUDE_CODE_SESSION_ID nor CODEX_THREAD_ID is set.\n"
        "Rerun with the id of this session: %s <command> --session <id>" % SCRIPT)


def journal_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None


def roster_of(lines):
    """Return the body of the '## Roster' section, '' if there is none."""
    body, inside = [], False
    for line in lines or []:
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip().lower().startswith("roster")
            continue
        if inside:
            body.append(line)
    return "\n".join(body).strip()


def capsule_executors(lines):
    for line in lines or []:
        if line.startswith("Executors: "):
            return line[len("Executors: "):].strip()
    return ""


def roster_block(journal, header=ROSTER_HEADER):
    """The roster as printed by status and the hook; '' if the journal has none."""
    roster = roster_of(journal_lines(journal))
    if not roster:
        return ""
    if len(roster) > ROSTER_LIMIT:
        roster = roster[:ROSTER_LIMIT].rstrip() + "\n... (truncated; read the Roster section of the journal)"
    return "\n\n" + header + "\n" + roster


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-")


def cmd_on(args):
    session = resolve_session(args.session)
    project = None
    if args.project:
        project = os.path.abspath(os.path.expanduser(args.project))
        if not os.path.isdir(project):
            die("--project %s is not an existing directory.\nRerun with an existing directory: "
                "%s on --project <dir> --task <slug>" % (args.project, SCRIPT))
    slug = None
    if args.task is not None:
        slug = slugify(args.task)
        if not slug:
            die("--task %r has no letters or digits.\nRerun with a slug such as: "
                "%s on --project <dir> --task my-task" % (args.task, SCRIPT))
    if args.journal:
        journal = os.path.expanduser(args.journal)
        if not os.path.isabs(journal):
            die("--journal must be an absolute path, got %s.\nRerun with: %s on --journal %s"
                % (args.journal, SCRIPT, os.path.abspath(journal)))
    elif project and slug:
        folder = "%s-%s" % (os.path.basename(project) or "root", sha(project)[:8])
        name = "%s-%s.md" % (datetime.date.today().isoformat(), slug)
        journal = os.path.join(state_root(), "journals", folder, name)
    else:
        die("Say where the journal is.\nRun either: %s on --project <dir> --task <slug>\n"
            "or: %s on --journal <absolute path>" % (SCRIPT, SCRIPT))
    executors, roster, predecessor = args.executors, None, ""
    if args.predecessor and not os.path.exists(journal):
        old = os.path.expanduser(args.predecessor)
        if not os.path.isabs(old):
            die("--predecessor must be an absolute path, got %s.\nRerun with: %s on ... --predecessor %s"
                % (args.predecessor, SCRIPT, os.path.abspath(old)))
        lines = journal_lines(old)
        if lines is None:
            die("--predecessor %s cannot be read.\nRerun with the absolute path of the previous journal, "
                "or without --predecessor." % old)
        old_executors = capsule_executors(lines)
        roster = roster_of(lines) or ("- executors: " + old_executors if old_executors else "")
        if not roster:
            die("--predecessor %s has neither a '## Roster' section nor an 'Executors:' line.\n"
                "Add a Roster section to it, or rerun without --predecessor and write the roster "
                "into the new journal." % old)
        if executors == DEFAULT_EXECUTORS and old_executors:
            executors = old_executors
        predecessor = "Predecessor: %s\n" % old
    skill = os.path.abspath(os.path.expanduser(args.skill)) if args.skill else os.path.join(
        os.path.dirname(os.path.dirname(SELF)), "SKILL.md")
    data = {"session": session, "skill": skill, "journal": journal,
            "executors": executors, "activated_at": datetime.datetime.now().astimezone().isoformat()}
    if not os.path.exists(journal):
        title = args.title or slug or os.path.splitext(os.path.basename(journal))[0]
        capsule = CAPSULE.format(skill=skill, journal=journal, executors=executors)
        write_atomic(journal, TEMPLATE.format(
            title=title, capsule=capsule, project=project or "not recorded",
            date=datetime.date.today().isoformat(), predecessor=predecessor,
            roster=roster or "- executors: " + executors))
    write_atomic(pointer_path(session), json.dumps(data, indent=2) + "\n")
    print(CAPSULE.format(**data) + roster_block(journal))


def cmd_off(args):
    session = resolve_session(args.session)
    try:
        pointer = load_pointer(session)
    except ValueError:
        pointer = {"journal": "unknown (pointer was unreadable)"}
    if pointer is None:
        print("Coordinator Mode was not active for this session.")
        return
    os.remove(pointer_path(session))
    print("Coordinator Mode off for this session. Journal kept: %s" % pointer["journal"])


def cmd_status(args):
    session = resolve_session(args.session)
    try:
        pointer = load_pointer(session)
    except ValueError as e:
        die("%s\nRemove it with: %s off --session %s" % (e, SCRIPT, session), 1)
    if pointer is None:
        print("Coordinator Mode is not active for this session.")
        return
    print(CAPSULE.format(**pointer) + roster_block(pointer["journal"]))


def cmd_hook(_args):
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
        agent_id, session = event.get("agent_id"), event.get("session_id")
        if (isinstance(agent_id, str) and agent_id) or not isinstance(session, str) or not session:
            return
        name = event.get("hook_event_name")
        if name not in ("PreCompact", "SessionStart"):
            return
        pointer = load_pointer(session)
        if pointer is None:
            return
        text = (PRE_COMPACT if name == "PreCompact" else SESSION_START).format(**pointer)
        text += roster_block(pointer["journal"], ROSTER_KEEP if name == "PreCompact" else ROSTER_HEADER)
    except ValueError as e:
        die("coordinator-mode hook: %s" % e, 1)
    print(text)


PORCH_VAR = re.compile(r"^\$\{?PORCH\}?$")
SEPARATORS = {";", "&", "&&", "|", "||", "\n", "(", ")"}
PROFILE_FLAGS = {"-a": "-a", "--agent": "-a", "--agents": "-a", "--researcher": "--researcher"}


def shell_tokens(command):
    """Tokens of a shell command; separators (; && | newline ...) are tokens of their own."""
    def split(text):
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
        lexer.whitespace, lexer.whitespace_split = " \t\r", True
        return list(lexer)
    command = command.replace("\\\n", " ")
    try:
        return split(command)
    except ValueError:  # an unbalanced quote, usually in a heredoc body: parse line by line
        tokens = []
        for line in command.split("\n"):
            try:
                tokens += split(line) + ["\n"]
            except ValueError:
                tokens.append("\n")
        return tokens


WRAPPERS = {"env", "time", "nohup", "exec", "command", "sudo", "nice", "timeout", "mac-heavy",
            "bash", "sh", "zsh", "builtin"}


def is_porch(token):
    return os.path.basename(token) == "porch" or bool(PORCH_VAR.match(token))


def command_word(segment):
    """Index of the program in a simple command, past assignments, wrappers and their options."""
    for k, token in enumerate(segment):
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", token) or token.startswith("-") \
                or os.path.basename(token) in WRAPPERS or re.match(r"^\d+[smhd]?$", token):
            continue
        return k
    return None


def porch_launches(command, depth=0):
    """[(flag, profile)] for every -a/--agent and --researcher of a porch launch in the command."""
    tokens, found, start = shell_tokens(command), [], 0
    while start < len(tokens):
        end = start
        while end < len(tokens) and tokens[end] not in SEPARATORS:
            end += 1
        segment, start = tokens[start:end], end + 1
        for k in range(1, len(segment)):  # bash -c "porch delegate ...", eval "..."
            if depth < 2 and segment[k - 1] in ("-c", "-lc", "eval") and "porch" in segment[k].lower():
                found += porch_launches(segment[k], depth + 1)
        k = command_word(segment)
        if k is None or not is_porch(segment[k]):
            continue
        args = segment[k + 1:]
        words = [a for a in args if not a.startswith("-")][:2]
        if not words or not (words[0] == "delegate" or words[:2] in (["review", "ask"], ["review", "code"])):
            continue
        j = 0
        while j < len(args):
            arg, value = args[j], None
            if arg in PROFILE_FLAGS and j + 1 < len(args):
                flag, value, j = PROFILE_FLAGS[arg], args[j + 1], j + 2
            elif "=" in arg and arg.split("=", 1)[0] in PROFILE_FLAGS:
                name, value = arg.split("=", 1)
                flag, j = PROFILE_FLAGS[name], j + 1
            else:
                j += 1
                continue
            found += [(flag, p) for p in value.split(",") if p]
    return found


def roster_tokens(line):
    return {t.strip(".-") for t in re.split(r"[^a-z0-9.\-]+", line.lower())} - {""}


def in_roster(profile, roster_lines):
    profile = profile.lower()
    return any(profile in roster_tokens(line) for line in roster_lines)


def guard_reply(camel, reason):
    if camel:
        return {"decision": "deny", "reason": reason}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def cmd_guard(_args):
    """PreToolUse hook: deny a porch launch whose profile the journal's Roster does not name.
    Never blocks on its own errors: those go to stderr with exit 0."""
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
        camel = "sessionId" in event or "toolName" in event
        session = event.get("sessionId" if camel else "session_id")
        agent = event.get("agentId" if camel else "agent_id")
        if (isinstance(agent, str) and agent) or not isinstance(session, str) or not session:
            return
        if event.get("toolName" if camel else "tool_name") != ("run_command" if camel else "Bash"):
            return
        tool_input = event.get("toolInput" if camel else "tool_input")
        if not isinstance(tool_input, dict):
            raise ValueError("tool input is not a JSON object")
        keys = ("CommandLine", "commandLine", "command") if camel else ("command",)
        command = next((tool_input[k] for k in keys if isinstance(tool_input.get(k), str)), None)
        if command is None:
            raise ValueError("no command string in the tool input (looked for %s)" % ", ".join(keys))
        pointer = load_pointer(session)
        if pointer is None:
            return
        launches = porch_launches(command)
    except ValueError as e:
        sys.stderr.write("coordinator-mode guard: %s; not blocking.\n" % e)
        return
    if not launches:
        return
    journal = pointer["journal"]
    lines = journal_lines(journal)
    roster = [l for l in roster_of(lines).splitlines() if l.strip()]
    missing = [(f, p) for f, p in launches if not in_roster(p, roster)]
    if not missing:
        return
    names = ", ".join("%s %s" % fp for fp in missing)
    if lines is None:
        why = "the journal %s cannot be read, so the Roster is unknown." % journal
        step = ("Restore the journal, or run `%s off` if Coordinator Mode is over, then retry."
                % SELF)
    else:
        why = ("the Roster in %s does not name %s.\nRoster:\n%s" % (
            journal, "it" if len(missing) == 1 else "them",
            "\n".join(roster) if roster else "(empty: the journal has no '## Roster' entries)"))
        step = ("Launch the role on the profile the Roster names for it. If this profile is right, "
                "add it to the Roster with the user's words, or mark it as your own choice there, "
                "then retry.")
        if any("$" in p for _, p in missing):
            step += " Name the profile literally, not through a shell variable, so the guard can check it."
    reason = "Coordinator Mode guard: porch launch on %s refused: %s\n%s" % (names, why, step)
    print(json.dumps(guard_reply(camel, reason)))


def main(argv=None):
    parser = argparse.ArgumentParser(prog=SCRIPT, description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    on = sub.add_parser("on", help="activate for this session and print the capsule")
    on.add_argument("--journal")
    on.add_argument("--project")
    on.add_argument("--task")
    on.add_argument("--executors", default=DEFAULT_EXECUTORS)
    on.add_argument("--title")
    on.add_argument("--skill")
    on.add_argument("--predecessor", help="previous journal of the epic; its Roster is copied verbatim")
    for name, helptext in (("off", "deactivate"), ("status", "show state")):
        sub.add_parser(name, help=helptext).add_argument("--session")
    on.add_argument("--session")
    sub.add_parser("hook", help="hook entry: JSON event on stdin")
    sub.add_parser("guard", help="PreToolUse entry: refuse porch launches off the Roster")
    args = parser.parse_args(argv)
    {"on": cmd_on, "off": cmd_off, "status": cmd_status, "hook": cmd_hook,
     "guard": cmd_guard}[args.cmd](args)


if __name__ == "__main__":
    main()
