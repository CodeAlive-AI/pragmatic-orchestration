# Testing

The default suite uses fake backend CLIs, is offline, and spends no model tokens:

```bash
scripts/tests/run.sh
```

It covers backend argv safety, exact profile selection, model/effort resolution, stdout/stderr separation, artifacts, Grok streaming success/failure, live progress, credential redaction, prompt purity, all review progress styles, invocation-specific keys, human-readable ids, steerable adapters/mailbox lifecycle, concurrent Grok queue/sendNow behavior, a Devin ACP fake covering one-shot and steerable paths (same-turn merge, cancel), an Antigravity fake covering headless stream-json (review deny rules, failed/interrupted results) and `agy acp` (same-turn injection, cancel-and-send, rejected model, background commands: continuation after `end_turn`, a stalled continuation failing the run, interrupt during the wait, daemon tools, pre-1.5.10 versions, `session/close` on cancel; the tests shorten the settle/idle windows with `PORCH_ACP_BACKGROUND_SETTLE_S` / `PORCH_ACP_BACKGROUND_IDLE_S`), cancel/idempotency/cleanup, shared runtime contracts, and `porch media` (`scripts/tests/media_test.py`: fake ffmpeg/ffprobe segmenting, transcript rendering and failure codes, image collection from fake Codex/agy session stores, spritesheet-to-GIF assembly, input limits, and read-only argv).

Input regressions keep an inherited stdin pipe open while exercising review,
delegate, steering, backend launchers, and both prompt builders. They cover
empty/whitespace explicit sources, conflicting sources, empty file-option
values, stdin-only questions, explicit `--context-stdin` context, and EOF on
unused stdin for file-based backends. Literal `-` filenames are checked in
prompt transports and single-profile code review.
Large file prompts guard against slow shell whitespace validation.
Run them alone with `python3 scripts/tests/review_input_test.py -v` from the skill
directory. `scripts/tests/review_researchers_test.py` covers `review ask
--researcher` and `--assignment`: the three-valued subagent capability, the
researcher plan and its refusals per backend, the contract text of each variant
(the default contract stays byte-identical), the argv and environment handed to
the Codex, Claude, OpenCode, Grok and agy fakes, the nested-porch guard, and
the Claude stream lines that used to be counted as protocol drift.
Current-model checks cover the explicit `codex-gpt-6.1-terra`, `codex-gpt-6.2-sol` and `codex-gpt-6.2-astra` profiles
in both review and delegate argv, and the shipped catalog keeps no superseded
profile (`run.sh` and `opencode_go_test.py`).

Quota parsing is tested offline for Codex multi-bucket limits, Grok `/usage`
fields, fail-closed display drift, shell-safe remote paths, and one bounded retry
after a transient Grok transport failure. Fake Codex RPC tests verify that a
partial response line obeys the quota timeout and stderr is drained concurrently.

The shared-runtime checks include the closed event schema and protocol-drift rejection, backend capability resolution, declarative workflow plans and concurrency defaults, prompt-layer purity, fail-closed mode policy, and debug tape bounds.

Orchestration regressions also cover observer timeouts and interruption without
worker cancellation, wait-any readiness and dead-process handling, failed-abort
replacement rejection, durable Codex native resume, preserved original records,
profile/root mismatches, concurrent continuations, and no replay after failure.
Run this focused suite with `PYTHONPATH=scripts/lib python3
scripts/tests/steer/test_orchestration.py` from the skill directory.

Group-wait checks cover retained acknowledged statuses without repeated wakeups,
elapsed times, unrelated-run exclusion, and rejection of invalid acknowledgements.
Backend environment checks ensure nested delegation cannot inherit the parent's
artifact destination while preserving registry and output-root routing.

Edge cases include backend startup failure beside a healthy peer, simultaneous
success/failure/cancellation, lock contention during dead-supervisor observation,
structured results without final text, Codex active-turn status, and streamed
message completion without duplicate progress text.

`scripts/tests/steer/test_opencode_resilience.py` covers the OpenCode 2 event-stream
recovery (mid-run drop with no duplicate or lost text/tool events, server gone,
repeated drops, completion missed during the outage) and the web-search consent
policy (declined by default, explicit opt-in, other forms still failing fast)
against `fake-opencode-steer`.

OpenCode regressions exercise a permission-blocked fake server through detached
launch and wait-any, retained failure details, tool command visibility, nested
foreign-session filtering, and SSE lines larger than 64 KiB with Unicode content.
An additional local-model integration exercises the actual OpenCode 2 binary,
including one-shot review, steering, interrupts, history and simultaneous server
startup against the same cold and warm database. It uses a loopback fixture and
isolated data directories; it does not use provider credentials or spend tokens:

```bash
PORCH_REAL_OPENCODE_BIN=/path/to/opencode python3 scripts/tests/opencode_v2_real_test.py -v
```

Opt-in real smoke tests spend tokens:

```bash
PORCH_STEER_SMOKE=1 bash scripts/tests/steer/smoke_real.sh -a grok
PORCH_STEER_SMOKE=1 bash scripts/tests/steer/smoke_real.sh -a agy-gemini-4-hydrogen-low
```

## Cross-platform checks

Run `python scripts/tests/platform_test.py -v` from the skill directory with
native Python (3.11+). These tests spend no model tokens and cover all steer
imports, non-destructive PID probes, locks shared by two processes, nonblocking
wait deadlines, exclusive session claims/no replay, process-tree cleanup,
process cleanup, and native supervisor Codex continuation. Windows also
checks Python/shell/batch launcher argument handling. Steering guidance after
options is tested on Python 3.11 as well as newer runtimes. Symlink rejection is
checked where the OS permits creating symlinks.

GitHub Actions runs these checks on Windows, Linux, and macOS, plus LF-only
config output and CLI help. The full existing shell suite runs on Linux/macOS;
its POSIX path and executable assumptions are not a Windows gate yet.
