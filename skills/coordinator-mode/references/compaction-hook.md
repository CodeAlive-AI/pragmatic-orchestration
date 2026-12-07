# Automatic reminder after compaction

The capsule in the summary and the journal on disk already carry the mode across
a compaction. The hook makes that independent of how well the summary was
written: after every compaction the harness itself puts the capsule back into
context.

It is worth installing for work that runs for days. Claude Code restores invoked
skills after compaction only within a budget (5,000 tokens per skill, 25,000 in
total, oldest dropped first), and a mode entered last week is the oldest skill in
the session.

## What it does

`scripts/coordinator_mode.py hook` reads the hook event from stdin and looks up
the event's `session_id` among the sessions recorded by `coordinator_mode.py on`.

| Event | Output when the session is a coordinator |
| --- | --- |
| `SessionStart` (after compaction, resume) | The capsule, the instruction to reread the skill and the journal, and the journal's `Roster` section (up to 3,000 characters). The harness adds it to context. |
| `PreCompact` (Claude Code) | An instruction for the summary to keep the capsule and the roster verbatim. |

For every other session it prints nothing, so it can be registered globally:
ordinary sessions and delegated workers are unaffected. Events from subagents
(`agent_id` set) are ignored. The hook does no task work, starts no workers and
schedules nothing. On a malformed event or a corrupt record it prints nothing,
explains on stderr and exits 1, which a harness treats as a non-blocking error.

## Installing

This changes the user's harness configuration. Do it only when the user agrees,
and merge the entries into the existing hooks instead of replacing them (use the
harness's hook-management tooling when there is one). Use absolute paths.

Claude Code, `~/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [
      { "hooks": [ { "type": "command", "command": "python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py hook", "timeout": 5 } ] }
    ],
    "PreCompact": [
      { "hooks": [ { "type": "command", "command": "python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py hook", "timeout": 5 } ] }
    ]
  }
}
```

Codex, `~/.codex/hooks.json`: the same `SessionStart` entry. Codex runs a new or
edited hook only after the user reviews and trusts it in `/hooks`.

## Checking

With the mode on, this prints the capsule (use `$CODEX_THREAD_ID` in Codex):

```bash
python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py status
printf '{"hook_event_name":"SessionStart","session_id":"%s"}' "$CLAUDE_CODE_SESSION_ID" \
  | python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py hook
```

## Guard

A summary can drop the roster where no hook restores it (Antigravity has no
compaction event, which is one reason it is not supported as the coordinator's
harness), and shorthand such as "DeepSeek reviewer" can then lead to a
different profile. The guard enforces the roster at the one point every launch
passes through: `scripts/coordinator_mode.py guard` runs as a PreToolUse hook on
shell commands.

It reads the event from stdin (Claude Code: `session_id`, `tool_name` `Bash`,
`tool_input.command`; Antigravity: `sessionId`, `toolName` `run_command`,
`toolInput.CommandLine`) and looks up the session like the hook. For a session
that is not a coordinator, a subagent event (`agent_id`) or any other tool it
prints nothing. In a coordinator session it finds porch launches in the command
(`porch delegate`, `porch review ask`, `porch review code`, also through
`"$PORCH"`, an absolute path, `bash -c` or after `&&`), takes every
`-a`/`--agent` and `--researcher` profile, and checks that each appears as a
token in some line of the journal's `## Roster` (case ignored). `devin` counts
when the roster names Devin. The roster is the only source; `porch
--list-agents` is not consulted.

A profile missing from the roster is refused: Claude Code gets
`{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision":
"deny", "permissionDecisionReason": ...}}`, Antigravity `{"decision": "deny",
"reason": ...}`. The reason names the profile, quotes the roster lines and the
next step: launch the role on the profile the roster names, or, if the profile is
right, add it to the Roster with the user's words or mark it as your own choice
there, then retry. A profile given through a shell variable cannot be checked
and is refused too; name it literally. If the journal cannot be read, launches
are refused until it is restored or the mode is turned off.

A malformed event, a missing command or a corrupt session record never blocks:
the guard explains on stderr and exits 0.

Installing changes the user's harness configuration; do it only when the user
agrees, merge into the existing hooks, and use absolute paths.

Claude Code, `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash",
        "hooks": [ { "type": "command", "command": "python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py guard", "timeout": 5 } ] }
    ]
  }
}
```

Antigravity, `~/.gemini/config/hooks.json` (a map of named hooks):

```json
{
  "coordinator-mode-guard": {
    "enabled": true,
    "PreToolUse": [
      { "matcher": "run_command",
        "hooks": [ { "type": "command", "command": "python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py guard", "timeout": 5 } ] }
    ]
  }
}
```

The Antigravity field names `sessionId`, `toolName` and `toolInput` come from
its hook reference; the tool name `run_command` is its documented matcher; the
key `CommandLine` inside `toolInput` is assumed (the guard also accepts
`commandLine` and `command`). So is the equality of `sessionId` and the
conversation id given to `coordinator_mode.py on --session`. Check one real event
before relying on the guard there.

Checking, with the mode on (a refusal prints JSON; an allowed launch prints
nothing):

```bash
printf '{"session_id":"%s","tool_name":"Bash","tool_input":{"command":"porch delegate -a not-in-roster t"}}' "$CLAUDE_CODE_SESSION_ID" \
  | python3 /ABSOLUTE/coordinator-mode/scripts/coordinator_mode.py guard
```

## Limits

- The record is keyed by the session id the harness gives to shell commands
  (`CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`) and matched against `session_id`
  in the hook event. For Codex the equality of the two is assumed, not verified.
  If no reminder appears after a compaction there, the ids differ and the hook
  adds nothing; the capsule and the journal still carry the mode.
- A cleared or forked session gets a new id. Turn the mode on again there with
  the same `--journal`.
- The harness caps injected hook output (about 10,000 characters in Claude Code);
  the capsule and the truncated roster stay far below that.
- Antigravity's hook events (`SessionStart`, `PreInvocation`, `PostInvocation`,
  `Stop`, `PreToolUse`, `PostToolUse`) include no compaction event, so this hook
  cannot restore the mode there. The capsule in the summary carries it, and
  `coordinator_mode.py status --session <conversation id>` prints the capsule and
  the roster. Once a summary drops the capsule, nothing brings it back until the
  user invokes the skill again. The guard still refuses launches on profiles
  the journal's Roster does not name.

## Removing

Delete the two entries, and the guard's PreToolUse entry if installed.
`coordinator_mode.py off` removes the session record; journals are never deleted
by the script.
