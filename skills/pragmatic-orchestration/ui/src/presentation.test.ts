import { describe, expect, it } from "vitest";
import type { OutputEvent, Run } from "./api";
import {
  appendEvents,
  barGeometry,
  emptyTimeline,
  groupBySession,
  markerPositionPct,
  matchesFilter,
  runProblem,
  runTitle,
  status,
  statusLabel,
} from "./presentation";

const event = (id: string, data: string, type = "answer_delta"): OutputEvent => ({
  id,
  data,
  type,
});
describe("output projection", () => {
  it("keeps the same display on an empty poll so reading does not trigger scrolling", () => {
    expect(appendEvents(emptyTimeline, [], false)).toBe(emptyTimeline);
  });
  it("preserves delta text across pages and keeps authoritative results separate", () => {
    const first = appendEvents(emptyTimeline, [event("1", "Hello ")], false);
    const next = appendEvents(
      first,
      [event("2", "世界"), event("3", "Hello 世界", "result")],
      false,
    );
    expect(next.events.map((row) => row.data)).toEqual(["Hello 世界", "Hello 世界"]);
    expect(next.events.map((row) => row.type)).toEqual(["answer_delta", "result"]);
    expect(first.events[0].data).toBe("Hello ");
  });
  it("clears old output on journal replacement", () => {
    const first = appendEvents(emptyTimeline, [event("1", "old")], false);
    expect(appendEvents(first, [event("2", "new")], true).events).toEqual([event("2", "new")]);
  });
  it("bounds long sessions and makes omitted output observable", () => {
    const rows = Array.from({ length: 600 }, (_, n) =>
      event(String(n), "x".repeat(4000), "tool_started"),
    );
    const result = appendEvents(emptyTimeline, rows, false);
    expect(result.omitted).toBe(true);
    expect(result.events.at(-1)?.id).toBe("599");
    expect(
      result.events.reduce((sum, row) => sum + (row.data?.length || 0), 0),
    ).toBeLessThanOrEqual(1_000_000);
  });
  it("caps a single giant event with an explicit omission flag", () => {
    const result = appendEvents(emptyTimeline, [event("1", "x".repeat(2_000_000))], false);
    expect(result.events[0].data?.length).toBe(1_000_000);
    expect(result.omitted).toBe(true);
  });
});
describe("run discovery", () => {
  const run: Run = { run_id: "run_codex-check-ui", agent_id: "codex", status: "running" };
  it("does not mistake a stale supervisor for a working agent", () => {
    const stale = { ...run, effective_status: "stale" };
    expect(status(stale)).toBe("stale");
    expect(matchesFilter(stale, "active")).toBe(false);
    expect(matchesFilter(stale, "errors")).toBe(true);
  });
  it("keeps unreadable entries visible under errors", () => {
    expect(matchesFilter({ run_id: "broken", unreadable: "Invalid metadata" }, "errors")).toBe(
      true,
    );
  });
  it("uses the semantic run name without inventing a task or hierarchy", () => {
    expect(runTitle(run)).toBe("check ui");
    expect(runTitle({ run_id: "legacy-id" })).toBe("legacy id");
  });
  it("classifies quota_exhausted distinctly under errors and finished", () => {
    const quotaRun: Run = {
      run_id: "run_codex-quota",
      agent_id: "codex",
      status: "failed",
      effective_status: "failed",
      error_kind: "quota_exhausted",
    };
    expect(status(quotaRun)).toBe("quota_exhausted");
    expect(statusLabel(quotaRun)).toBe("Quota exhausted");
    expect(matchesFilter(quotaRun, "errors")).toBe(true);
    expect(matchesFilter(quotaRun, "finished")).toBe(true);
    expect(matchesFilter(quotaRun, "active")).toBe(false);
    expect(runProblem(quotaRun)).toContain("porch quota");
  });
});

describe("session timeline", () => {
  it("groups runs honestly by launcher session and orders waves chronologically", () => {
    const runs: Run[] = [
      {
        run_id: "run_codex-b",
        launcher: "claude",
        launcher_instance: "claude:1111222233334444",
        status: "running",
        started_at: "2026-12-01T10:05:00Z",
      },
      {
        run_id: "run_codex-a",
        launcher: "claude",
        launcher_instance: "claude:1111222233334444",
        status: "completed",
        started_at: "2026-12-01T10:00:00Z",
        finished_at: "2026-12-01T10:04:00Z",
      },
      {
        run_id: "run_grok-c",
        launcher: "codex",
        launcher_instance: "codex:aaaabbbbccccdddd",
        status: "completed",
        started_at: "2026-12-01T09:00:00Z",
        finished_at: "2026-12-01T09:10:00Z",
      },
    ];
    const now = Date.parse("2026-12-01T10:10:00Z");
    const waves = groupBySession(runs, now);
    expect(waves).toHaveLength(2);
    // Active wave sorts first; runs inside are chronological.
    expect(waves[0].label).toBe("Claude");
    expect(waves[0].sessionTag).toBe("33334444");
    expect(waves[0].runs.map((r) => r.run_id)).toEqual(["run_codex-a", "run_codex-b"]);
    expect(waves[0].activeCount).toBe(1);
    expect(waves[0].completedCount).toBe(1);
    const geom = barGeometry(waves[0].runs[0], waves[0].startMs, waves[0].endMs, now);
    expect(geom.leftPct).toBeCloseTo(0, 1);
    expect(geom.widthPct).toBeCloseTo(40, 1);
    expect(markerPositionPct("2026-12-01T10:05:00Z", waves[0].startMs, waves[0].endMs)).toBeCloseTo(
      50,
      1,
    );
  });
});
