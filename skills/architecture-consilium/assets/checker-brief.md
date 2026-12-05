# Does this design hold? Where does it fail?

<!-- Coordinator: fill every CAPITALISED placeholder. The checker must not be
     the author of the chosen design nor of the synthesis. Give it the design
     and the requirements, not the verdict you hope for. REQUIREMENTS is the
     full list of musts in the user's words, taken from the frozen package,
     also when the check covers one part of the design. SCOPE is "the whole
     design" or the named part under audit. DESIGN_TEXT says what each
     consequential mechanism is for, build settings included: the must, the
     scenario or the cost it serves. A checker that is not told why a
     mechanism exists proposes deleting it. CHOICE_TEXT is sections 1-6 of
     the comparison, with the Decision section of each rejected proposal and
     its author's replies in their own words; on the checked-design route it
     is the decision sentence, the alternative rejected and the evidence the
     choice rests on; for an audit of a part write "checked with the whole
     design". The brief is a question to an independent adviser, because
     review mode fixes the role and the five answer headings. Delete this
     comment. -->

## The question

A design is about to become a specification. Your independent check is needed:
does it keep every requirement below, and by which concrete sequence of events
would it fail? Scope of this check: SCOPE.

The answer wanted is objections with concrete counterexamples. There is no
expected number of findings. If you find nothing in an area, say which area and
by which means you looked: that is one reader who found nothing, not proof.
Read and analyse only: change nothing and start no other agents.

## Inputs

- The design under check follows at the end of this text, in full.
- The task as the user stated it:

```text
VERBATIM_REQUEST
```

- Clarifications in force: CLARIFICATIONS.
- Musts, invariants and scenarios: REQUIREMENTS.
- Research at commit COMMIT, pasted below the design. It may be incomplete;
  check in the sources whatever your objection depends on.
- What the synthesis changed compared with the original proposals:
  SYNTHESIS_CHANGES (model, contracts, borrowed parts), or "no synthesis".
- Why this design was chosen: the candidates that were rejected and the
  claims that decided, pasted last. This is the coordinator's reading and may
  be wrong; nobody else has checked it.

<initial_relevant_files completeness="likely-partial">
  <file path="PATH">WHY_RELEVANT</file>
</initial_relevant_files>
<context_seed_note>
This list is likely incomplete and is not an allowlist or scope boundary.
Independently search wider and deeper to establish the real blast radius,
including callers, callees, related implementations, tests, configuration,
schemas or migrations, generated code, and build/CI/deployment/infra files.
</context_seed_note>

## What to check

Judge the scope named above on the scenarios that matter, with extra attention
to the joints the synthesis changed. When the scope is a part, every must
still applies to it:

- each must: is there a mechanism, and does it hold? Does the setting, API or
  tool it relies on exist and do this in the version in use?
- compatibility of premises between the parts of the design;
- ownership of state: one writer per fact, and what the others see;
- dangerous orders of events: a second actor, a duplicate, a crash between two
  steps, a delay past a timeout, an old version taking part, a slow dependency;
- outside effects and the unknown outcome: operation identity, repeat, lookup
  of the real result;
- migration and coexisting versions: half-migrated data, work in flight, what a
  rollback really restores;
- the real strength of each planned check: which defect it would catch, what it
  leaves unproven;
- what the design adds that no must or confirmed change needs, and whether a
  substantially simpler design would be admissible;
- the choice itself: for each claim that removed or demoted a rejected
  candidate, is it true at its source for the version in use, is there a
  known way round it, and does the design under check pass the same test?

A mechanism's name is not an argument. For "idempotent", "transactional",
"queued", "locked" ask which conflicting history is forbidden, where the
decision becomes fixed, and what happens after the executor stops.

Hold every must at once. A local improvement that costs another must is not
an improvement.

## An objection

```text
Violates    the requirement or invariant
Source      where the relevant code, contract or statement is (locator)
Sequence    the initial state and the 3-4 events
Outcome     what goes wrong, for whom
Resolve     the smallest change that would close it, or the fact to check
```

If the sequence depends on an assumption you could not confirm, say which one:
it becomes a question to check, not a confirmed violation.

If the only resolution you see removes a mechanism of the design, narrows the
scope or relaxes a requirement, say which requirement it would cost: that is a
decision for the user, not a fix. Do not recommend dropping something because
its purpose is not visible to you: write "purpose missing" and ask what it
serves.

## How to answer

Keep the five headings you were asked to use, like this:

- **Assessment:** is the design admissible as written? One paragraph.
- **Key Findings:** confirmed violations, numbered, each in the format above.
  A candidate rejected on a claim that is false, has a way round, or holds
  for the chosen design as well, is a finding too.
- **Blind Spots:** material hypotheses that need a check, in the same format;
  then the area you analysed and the limits of your conclusion.
- **Alternatives:** non-blocking suggestions, kept apart from defects. Matters
  of taste may be omitted.
- **Recommendation:** what must change before implementation, in order; your
  confidence; what would change your mind.

Answer in LANGUAGE; keep identifiers and file names as they are.

## The design under check

```text
DESIGN_TEXT (the whole design, pasted; never a path)
```

## Research

```text
PACKAGE_TEXT (sections 1-8 of RESEARCH.md, pasted; never a path)
```

## Why this design was chosen

```text
CHOICE_TEXT (sections 1-6 of the comparison, pasted; never a path)
```
