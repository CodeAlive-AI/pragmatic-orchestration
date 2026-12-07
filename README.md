# pragmatic-orchestration

`pragmatic-orchestration` is a field-tested system for orchestrating coding agents across vendors. Its cross-agent skill turns any skill-capable harness into an orchestrator: Codex, Claude Code, Cursor, OpenCode, and others can call external agents through the `porch` CLI.

[![Watch Codex delegate to Devin, spot a mistake, and steer the running agent](assets/guest-checkout-steer.gif)](https://github.com/CodeAlive-AI/pragmatic-orchestration/raw/refs/heads/main/assets/guest-checkout-steer.mp4)

*Click the demo to watch the MP4. Illustrative workflow: Codex spots a deviation and redirects Devin while the task is running.*

In field use, frontier models such as Astra and Fable cover roughly 2–10× more work with practically no loss of quality when they orchestrate and cheaper executors implement. The best fit is autonomous work lasting hours or days, producing tens to hundreds of thousands of lines of code.

The repo ships five skills in the Agent Skills layout: `pragmatic-orchestration`, `coordinator-mode`, `stale-data-cleanup`, `architecture-consilium` and `remote-agents`. `porch` provides five modes:

- **review** — independent opinions or multi-depth code review from several model families at once (read-only).
- **delegate** — hand a task to one exact agent: steerable by default, detachable, with `wait` / `wait-any --stall-seconds` / `watch` / `events` / `list` / `board` to supervise long-running work, durable Codex & Claude Code continuation with `--model`/`--effort` hot-swap, and normalized `quota_exhausted` failure classification (full-access runtime).
- **sessions** — search and navigate local coding-agent session histories. Its
  format research draws on [Agent Sessions](https://github.com/jazzyalex/agent-sessions);
  see the [supported formats and evidence](skills/pragmatic-orchestration/references/session-compatibility.md).
- **media** — transcribe and describe audio/video (Antigravity) and generate, edit, combine, animate (GIF) or describe images (Codex, Antigravity; description also Claude Code), read-only, with results collected into your output directory.
- **quota** — read remaining Codex / Grok subscription quota.

Supported worker harnesses: Codex CLI, Claude Code, OpenCode, Grok Build, Devin CLI, Antigravity CLI (`agy`), Cursor CLI (`cursor-agent`), and Gemini CLI (review only).

The repo also ships **`remote-agents`**: a companion skill for operating dedicated remote Linux/Windows hosts that run these agents — secure VM/OS provisioning, SSH-over-SSM access with no public ingress, the WireGuard/SMB work bridge, `porch` on the remote host, a headless Windows desktop, bounded visual QA, durable worker daemons, and Codex Remote threads. See [skills/remote-agents/SKILL.md](skills/remote-agents/SKILL.md).

Full documentation: [skills/pragmatic-orchestration/README.md](skills/pragmatic-orchestration/README.md) and [SKILL.md](skills/pragmatic-orchestration/SKILL.md).

## Optional live UI

For an optional live view of existing delegates, see [Porch UI](skills/pragmatic-orchestration/ui/README.md).
After its one-time build, `porch ui --desktop` opens an Electron window with run
discovery, filters, streaming output, a read-only session **Timeline** view
(parallel waves with steer/delivery markers), and saved final answers. Closing
it leaves agents running. `porch ui` instead prints a local URL without opening
a browser, and `porch delegate board [--all] [--watch]` gives a lightweight
terminal overview over SSH.

## Recommended combinations

These combinations come from field use.

| Priority | Orchestrator → executor | Tradeoff |
|---|---|---|
| Best quality | Astra Light or Fable Low → Sol low or Opus low | Very high quality. Quotas still get consumed, but several times slower than using frontier models end-to-end. Opus low lasts longest as executor. |
| Quality/quota balance | Sol medium → Devin SWE 2.0, with Astra as planner | Devin SWE 2.0 is free on the $20 subscription until October 15, 2026. |

For planning, use Astra medium+ or Fable, guided by the `code-that-fits-in-your-head` skill (`~/.claude/skills/code-that-fits-in-your-head/SKILL.md`). Having the orchestrator and planner consult each other works well.

## Coordinator Mode

`coordinator-mode` turns a session into a long-lived coordinator: a frontier model that plans, derives invariants, designs verification, hands implementation to cheaper executors and accepts their results on evidence. It is built to stay in that role for days or weeks.

- **Two roles.** The coordinator owns the engineering quality of the codebase; an executor owns one assignment. `porch delegate` tells every worker so, which keeps "you own this codebase" passages in `AGENTS.md` from widening a worker's scope.
- **Judgment, not prohibitions.** Delegation is the default because of cost and focus. Nothing is forbidden: the coordinator steps in itself when that is plainly better for the project.
- **A journal.** Goal, decisions, verification plan, workers and the next action live in one Markdown file outside the project, or inside the plan file when you ask for that.
- **Compaction-proof.** After every context compaction the coordinator rereads the skill and the journal. An optional hook puts the reminder back automatically.
- **Verification by design.** The coordinator checks that a fast, deterministic feedback loop exists before scaling out, decides which scenarios are checked and at which level, and can offload first-pass diff/test auditing on parallel waves to a dedicated read-only verifier while keeping final acceptance.
- **Workflow & dev-infra improvement.** When recurring dev-infra, environment, verification or tooling friction slows the team, the coordinator diagnoses it and proposes a bounded fix to the user for approval rather than working around it repeatedly.

Turn it on explicitly: `/coordinator-mode` in Claude Code, `$coordinator-mode` in Codex. Antigravity is not compatible as the coordinator's harness (no compaction hook, and its summaries and plan mode lose the role); it remains available as an executor through `porch`. See [skills/coordinator-mode/SKILL.md](skills/coordinator-mode/SKILL.md).

## Stale Data Cleanup

`stale-data-cleanup` is Coordinator Mode applied to a full disk. On a machine where many agents work, the space is rarely old junk: it is finished workspaces nobody closed, caches, and a remainder only the owner can judge. The skill tells the three apart by evidence and returns verdicts, not a checklist.

- **Verdicts, not checkboxes.** Every candidate ends as removed, kept with a one-line reason, or asked. Questions are rare, batched, and put through the harness's interactive question tool with a recommendation.
- **Evidence, not age.** Work may go when it is preserved elsewhere, its task is closed, it is idle and nobody is in it. Data may go when it is regenerable or a proven duplicate. The evidence comes from the filesystem, processes, git and jj, task records, project documents and agent session histories (`porch sessions`).
- **A strong coordinator, cheap researchers.** One scan per volume is shared by parallel read-only researchers; narrower passes run until every sizeable candidate is clear. Executors then act on written verdict rules, one track per exclusive path prefix.
- **A gate for removals.** Plain paths go only through `apply_removals.py`, which re-checks containment, version-control state, recency and live processes, and writes a manifest. A second scan must reconcile with the manifests.
- **A playbook for conflicts and for finishing:** what to do when signals, rules, numbers or workers disagree; when to stop; the report; the cause of the growth and the fix.
- **An observer between cleanups.** A read-only run every couple of days: `disk_map.py trend` shows which stocks (workspaces, caches, session history, data awaiting a decision) grow, how soon the volume is full and who can empty each. It removes nothing. `observe.py` runs it from the machine's scheduler for several machines, with no model: a report per machine, and a message only when free space is under the target, under the floor, or the scan keeps failing.

Start it with `/stale-data-cleanup` in Claude Code or `$stale-data-cleanup` in Codex, or just say the disk is full. See [skills/stale-data-cleanup/SKILL.md](skills/stale-data-cleanup/SKILL.md).

## Architecture Consilium

`architecture-consilium` is Coordinator Mode applied to designing a large or risky change before anyone implements it. A consilium is the council that doctors convene on a hard case: independent specialists examine it themselves, and the physician in charge decides. Here the specialists are architect models and the coordinator is in charge. Such a change usually has several workable designs, and the expensive mistakes come from what nobody looked at: a second writer, a hidden consumer, a guarantee that held by accident. The skill ends with a specification and a status, never with code.

- **Research by questions.** Cheap read-only researchers answer bounded questions about the code, its history, the tracker and the documentation; the coordinator rereads the decisive claims at the source and looks for what the list is missing.
- **Independent designs.** Three of the strongest models from different families (two, if that is what is configured) design the change separately and freely, each in a fresh session, on the same brief and the same frozen research package. An architect reads the code itself and may start its own read-only researchers on cheap models within a stated budget; the coordinator verifies the facts they find and sends them to every architect, and each returns its complete updated design.
- **A choice by evidence.** Musts first, then a table of consequences on the same scenarios, never a score or a vote. Agreement between models is a signal, not evidence. Every fact that removes a candidate or separates the leaders is listed and weighed before it decides: read at its source by the coordinator, held against the requirement as written, checked for a way round, sorted into a limit of the outside world or something the project can change, and put to every other candidate, the leader first. A synthesis is a new candidate.
- **A check by a model that did not write the design**, of the design and of the grounds of the choice, with concrete counterexamples. Every objection ends as fixed, tested, accepted, rejected or escalated, with a reason and with what the resolution gives up: relaxing a must, narrowing the scope or dropping a protection is the user's decision, never a fix.
- **An honest status:** `READY_FOR_IMPLEMENTATION`, `NEEDS_EVIDENCE`, `NEEDS_USER_DECISION` or `DRAFT`. Running out of budget never raises it.
- **Requirements that cannot be reworded on the way.** The specification copies the frozen requirements row for row, and `scripts/check_requirements.py` compares the two tables: it names every requirement that is missing, reworded or turned from a must into a preference without a dated decision of the user.
- **The route is chosen after the first look,** before any multi-agent work starts. A clear design is sent back to direct design; a clear construction with an uncertain guarantee or a costly mistake gets research and one independent check; only a real choice between constructions gets the full workflow.
- **The user is asked at the forks that are theirs,** and always at two points: after the research is checked, and after the comparison, before the choice. Architects that chose different bases are such a fork unless a fact the coordinator verified settles it.

The design criteria come from the `pragmatic-architecture` skill in [ai-driven-development](https://github.com/CodeAlive-AI/ai-driven-development); the architect brief carries a condensed copy, because an architect's harness is not certain to have that skill. Install it as well: the coordinator works by the full method.

Architects run read-only through `porch review ask --researcher <cheap-profile> --assignment`: review mode keeps its read-only means, the architect may start read-only researchers and nothing else, and the brief sets the role and the sections of the answer. `porch` refuses the flag for a backend that cannot keep researchers read-only; such an architect runs through `porch delegate`, a full-access runtime where the read-only limit is a contract in the brief, or works alone and returns research requests. The coordinator compares the repository status before and after every run. Where a guarantee by mechanism is required, architects run on the backends with a read-only sandbox (Codex CLI, Grok Build).

Start it with `/architecture-consilium` in Claude Code or `$architecture-consilium` in Codex. See [skills/architecture-consilium/SKILL.md](skills/architecture-consilium/SKILL.md).

The workflow is an engineering synthesis; no direct comparison shows that it beats one strong architect with access to the sources and one targeted check. Before relying on it widely, compare the two on comparable real tasks: requirements met, material omissions, rework during implementation, cost and time to an accepted result. Plant plausible defects (a missed second writer, an outdated constraint, stored data that a feature flag does not roll back) and see whether the checker finds them.

## Delegation discipline

[references/delegate.md](skills/pragmatic-orchestration/references/delegate.md) collects the practices that address common subagent delegation failures:

- Write a precise task contract: purpose, exact working root, scope, compatibility constraints, anticipated pitfalls, acceptance criteria, and required checks.
- Every delegated worker is an executor. `porch delegate` prefixes each new task with a short contract: the assignment sets the scope, out-of-scope findings go into the report, and checks are not weakened.
- Check long, risky or less capable workers within their first minute or two; review a short task's result when it completes. Inspect actual actions and findings, then adapt supervision to risk and progress; 5–15 minutes is the suggested follow-up interval. In Claude Code, wait with a background `porch delegate wait` instead of polling.
- Require a deviation journal when delegating to a less capable model. Record unexpected findings, evidence, actions, and unresolved risks. Read-only workers return it in their final answer.
- Do not retry blindly. Inspect events and partial work, send only new guidance, and confirm a writer has stopped before assigning overlapping work to a replacement.
- The parent owns verification. Inspect the diff and surrounding code, verify the checks, then reconcile the entire deviation journal. A worker's summary or successful exit is not enough.

## Orchestration tips

- For long work, turn on `coordinator-mode`: the orchestrator keeps its plan and progress in a journal, so context compaction cannot erase them.
- In Codex, use a cron reminder every 15–30 minutes. `goal` consumes quota quickly.
- Periodically ask whether enough work is running in parallel. Put that question in the cron description or install a hook to prompt it.
- With Claude Code as orchestrator, cap context at about 300k tokens with `/autocompact 300000` to limit context rot. Keep updating the progress file.
- Use Jujutsu (`jj`) for parallel work. Its flexible conflict, rebase, and commit-moving semantics let conflicts accumulate for the orchestrator to resolve later in one pass.
- Regularly have a strong model analyze session transcripts to assess subagent effectiveness and the orchestration flow.
- If workers spend hours without progress and the orchestrator cannot redirect them, stop all work and intervene. Continuing the same loop makes it worse.

## Install

```bash
npx skills add CodeAlive-AI/pragmatic-orchestration@pragmatic-orchestration
npx skills add CodeAlive-AI/pragmatic-orchestration@coordinator-mode
npx skills add CodeAlive-AI/pragmatic-orchestration@stale-data-cleanup
npx skills add CodeAlive-AI/pragmatic-orchestration@architecture-consilium
npx skills add CodeAlive-AI/ai-driven-development@pragmatic-architecture   # the design method architecture-consilium uses
claude plugin marketplace add CodeAlive-AI/pragmatic-orchestration && claude plugin install pragmatic-orchestration@pragmatic-orchestration
```

## Platform support

The system is fully field-tested on macOS. Linux and Windows 11 support is experimental: both are covered by CI but have less field use. CI runs on Ubuntu, macOS, and Windows.

Windows 11 requires Git Bash/MSYS2 and native Python 3.11+. `porch.cmd` runs `sessions` and `quota` natively; `review` and `delegate` run from Git Bash.

## License

MIT — see [LICENSE](LICENSE).
