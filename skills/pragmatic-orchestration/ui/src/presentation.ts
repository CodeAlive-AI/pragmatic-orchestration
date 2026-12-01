import type { OutputEvent, Run } from "./api";

export const terminalStatuses = new Set(["completed", "failed", "quota_exhausted", "cancelled"]);
export type RunFilter = "all" | "active" | "errors" | "finished";

export function status(run: Run) {
  if (run.unreadable) return "unreadable";
  const base = run.effective_status || run.status || "unknown";
  if (base === "failed" && run.error_kind === "quota_exhausted") return "quota_exhausted";
  return base;
}
export function matchesFilter(run: Run, filter: RunFilter) {
  const state = status(run);
  if (filter === "active") return ["starting", "running", "cancelling"].includes(state);
  if (filter === "errors")
    return ["failed", "quota_exhausted", "stale", "unreadable", "unknown"].includes(state);
  if (filter === "finished") return terminalStatuses.has(state);
  return true;
}
export function launcherName(run: Run) {
  const names: Record<string, string> = {
    codex: "Codex",
    claude: "Claude",
    opencode: "OpenCode",
    grok: "Grok",
    devin: "Devin",
    gemini: "Gemini",
    agy: "Antigravity",
    cursor: "Cursor",
    "cursor-agent": "Cursor",
    terminal: "Terminal",
  };
  return names[run.launcher || ""] || "Unknown launcher";
}

export function groupByLauncher(runs: Run[]): [string, Run[]][] {
  const groups = new Map<string, Run[]>();
  for (const run of runs) {
    const name = launcherName(run);
    const group = groups.get(name) || [];
    group.push(run);
    groups.set(name, group);
  }
  return [...groups].sort(([a], [b]) =>
    a === "Unknown launcher" ? 1 : b === "Unknown launcher" ? -1 : a.localeCompare(b),
  );
}

export function statusLabel(run: Run) {
  const state = status(run);
  const labels: Record<string, string> = {
    quota_exhausted: "Quota exhausted",
    stale: "Supervisor stopped",
    unreadable: "Unreadable record",
    unknown: "Unknown status",
  };
  return labels[state] || state;
}

export function runProblem(run: Run) {
  const state = status(run);
  if (state === "quota_exhausted")
    return "The provider reported a quota or rate limit. Check remaining quota (porch quota) or continue with another model/profile instead of retrying the same backend.";
  if (state === "stale")
    return "The supervisor stopped before recording a result. Review the last output before deciding whether to restart the run.";
  if (state === "unreadable")
    return "The run record cannot be read. Check its registry files; this does not prove that the worker has stopped.";
  if (state === "failed")
    return "The run failed. Review the last output for the cause before retrying.";
  if (state === "unknown")
    return "The run status is unavailable. Check the run record before taking action.";
  return "";
}
export function runTitle(run: Run) {
  const prefix = `run_${run.agent_id}-`;
  return (run.run_id.startsWith(prefix) ? run.run_id.slice(prefix.length) : run.run_id).replaceAll(
    "-",
    " ",
  );
}
export function projectName(path: string | null | undefined) {
  return path?.split(/[\\/]/).filter(Boolean).at(-1) || "Unknown project";
}
export function formatSeconds(seconds: number) {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  const whole = Math.floor(seconds);
  if (whole < 60) return `${whole}s`;
  if (whole < 3600) return `${Math.floor(whole / 60)}m ${whole % 60}s`;
  return `${Math.floor(whole / 3600)}h ${Math.floor((whole % 3600) / 60)}m`;
}

export function duration(run: Run) {
  if (!run.started_at) return "—";
  const start = Date.parse(run.started_at);
  const end = run.finished_at ? Date.parse(run.finished_at) : Date.now();
  if (!Number.isFinite(start) || !Number.isFinite(end)) return "—";
  return formatSeconds(Math.max(0, (end - start) / 1000));
}

export type SessionWave = {
  key: string;
  label: string;
  sessionTag: string;
  runs: Run[];
  startMs: number;
  endMs: number;
  activeCount: number;
  completedCount: number;
  errorCount: number;
};

export function groupBySession(runs: Run[], nowMs = Date.now()): SessionWave[] {
  const buckets = new Map<string, { label: string; sessionTag: string; runs: Run[] }>();
  for (const run of runs) {
    const label = launcherName(run);
    const instance = run.launcher_instance || "";
    const key = `${label}::${instance}`;
    const sessionTag = instance ? instance.split(":").at(-1)?.slice(-8) || "" : "";
    const entry = buckets.get(key) || { label, sessionTag, runs: [] };
    entry.runs.push(run);
    buckets.set(key, entry);
  }
  const waves: SessionWave[] = [];
  for (const [key, bucket] of buckets) {
    const ordered = bucket.runs
      .slice()
      .sort((a, b) => (a.started_at || "").localeCompare(b.started_at || ""));
    let startMs = Number.POSITIVE_INFINITY;
    let endMs = Number.NEGATIVE_INFINITY;
    let activeCount = 0;
    let completedCount = 0;
    let errorCount = 0;
    for (const run of ordered) {
      const state = status(run);
      if (["starting", "running", "cancelling"].includes(state)) activeCount += 1;
      else if (state === "completed") completedCount += 1;
      else if (["failed", "quota_exhausted", "stale", "unreadable", "unknown"].includes(state))
        errorCount += 1;
      const s = run.started_at ? Date.parse(run.started_at) : Number.NaN;
      const e = run.finished_at
        ? Date.parse(run.finished_at)
        : terminalStatuses.has(state) && run.updated_at
          ? Date.parse(run.updated_at)
          : nowMs;
      if (Number.isFinite(s)) {
        if (s < startMs) startMs = s;
        const clampedEnd = Number.isFinite(e) ? Math.max(s, e) : s;
        if (clampedEnd > endMs) endMs = clampedEnd;
      }
    }
    if (!Number.isFinite(startMs)) {
      startMs = nowMs;
      endMs = nowMs;
    }
    waves.push({
      key,
      label: bucket.label,
      sessionTag: bucket.sessionTag,
      runs: ordered,
      startMs,
      endMs: Math.max(startMs, endMs),
      activeCount,
      completedCount,
      errorCount,
    });
  }
  waves.sort((a, b) => {
    const activeDiff = Number(b.activeCount > 0) - Number(a.activeCount > 0);
    if (activeDiff !== 0) return activeDiff;
    return b.endMs - a.endMs;
  });
  return waves;
}

export function barGeometry(
  run: Run,
  windowStartMs: number,
  windowEndMs: number,
  nowMs = Date.now(),
): { leftPct: number; widthPct: number } {
  const span = Math.max(1000, windowEndMs - windowStartMs);
  const start = run.started_at ? Date.parse(run.started_at) : windowStartMs;
  const state = status(run);
  const rawEnd = run.finished_at
    ? Date.parse(run.finished_at)
    : terminalStatuses.has(state) && run.updated_at
      ? Date.parse(run.updated_at)
      : nowMs;
  const safeStart = Number.isFinite(start) ? start : windowStartMs;
  const safeEnd = Number.isFinite(rawEnd) ? Math.max(safeStart, rawEnd) : safeStart;
  const leftPct = Math.max(0, Math.min(98, ((safeStart - windowStartMs) / span) * 100));
  const rawWidth = ((safeEnd - safeStart) / span) * 100;
  const widthPct = Math.max(1.8, Math.min(100 - leftPct, rawWidth));
  return { leftPct, widthPct };
}

export function markerPositionPct(ts: string, windowStartMs: number, windowEndMs: number) {
  const at = Date.parse(ts);
  if (!Number.isFinite(at)) return null;
  const span = Math.max(1000, windowEndMs - windowStartMs);
  return Math.max(0, Math.min(100, ((at - windowStartMs) / span) * 100));
}

export type Timeline = { events: OutputEvent[]; omitted: boolean };
export const emptyTimeline: Timeline = { events: [], omitted: false };
const MAX_CHARACTERS = 1_000_000;
const MAX_EVENTS = 500;

export function appendEvents(
  previous: Timeline,
  incoming: OutputEvent[],
  reset: boolean,
): Timeline {
  if (!incoming.length && !reset) return previous;
  const events = reset ? [] : previous.events.slice();
  for (const event of incoming) {
    const last = events.at(-1);
    const coalesce =
      last?.type === event.type &&
      ["answer_delta", "thinking_delta"].includes(event.type) &&
      (last.data?.length || 0) + (event.data?.length || 0) < 64_000;
    if (coalesce && last) {
      events[events.length - 1] = { ...last, data: (last.data || "") + (event.data || "") };
    } else events.push(event);
  }
  let characters = events.reduce((sum, event) => sum + (event.data?.length || 0), 0);
  let omitted = reset ? false : previous.omitted;
  while (events.length > MAX_EVENTS || (characters > MAX_CHARACTERS && events.length > 1)) {
    characters -= events.shift()?.data?.length || 0;
    omitted = true;
  }
  // A single valid event may exceed the display budget. Keep its tail explicitly.
  if (events.length === 1 && characters > MAX_CHARACTERS) {
    events[0] = { ...events[0], data: events[0].data?.slice(-MAX_CHARACTERS) };
    omitted = true;
  }
  return { events, omitted };
}
