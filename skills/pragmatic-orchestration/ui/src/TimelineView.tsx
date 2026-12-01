import { useMemo } from "react";
import type { Run, RunTimelineMarkers } from "./api";
import {
  barGeometry,
  duration,
  formatSeconds,
  groupBySession,
  markerPositionPct,
  projectName,
  runTitle,
  status,
} from "./presentation";
import { RunStatus } from "./RunStatus";

function shortTime(ms: number) {
  return new Date(ms).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function TimelineView({
  runs,
  markers,
  selectedId,
  onSelect,
}: {
  runs: Run[];
  markers: Record<string, RunTimelineMarkers>;
  selectedId: string;
  onSelect: (runId: string) => void;
}) {
  const nowMs = Date.now();
  const waves = useMemo(() => groupBySession(runs, nowMs), [runs, nowMs]);

  return (
    <main className="timeline-view" aria-label="Session timeline">
      <header className="timeline-heading">
        <div>
          <div className="breadcrumb">Read-only wave view</div>
          <div className="detail-title">
            <h2>Session timeline</h2>
            <span className="count">
              {runs.length} {runs.length === 1 ? "run" : "runs"} · {waves.length}{" "}
              {waves.length === 1 ? "group" : "groups"}
            </span>
          </div>
        </div>
        <div className="timeline-legend">
          <span className="legend-item">
            <i className="legend-dot steer" aria-hidden="true" /> Steer
          </span>
          <span className="legend-item">
            <i className="legend-dot delivery" aria-hidden="true" /> Delivered
          </span>
          <span className="legend-item">
            <i className="legend-dot quota" aria-hidden="true" /> Quota
          </span>
        </div>
      </header>
      <div className="timeline-scroll">
        {!waves.length ? (
          <div className="output-empty">
            <h3>No runs match the current filters</h3>
            <p>Adjust the sidebar filters or launch a named delegate to inspect waves here.</p>
          </div>
        ) : (
          waves.map((wave) => (
            <section className="wave-card" key={wave.key} aria-label={wave.label}>
              <header className="wave-header">
                <div className="wave-title">
                  <h3>{wave.label}</h3>
                  {wave.sessionTag && (
                    <span
                      className="session-tag"
                      title="Opaque caller session identifier (never raw session ID)"
                    >
                      session {wave.sessionTag}
                    </span>
                  )}
                </div>
                <div className="wave-stats">
                  {wave.activeCount > 0 && (
                    <span className="stat active">{wave.activeCount} active</span>
                  )}
                  {wave.completedCount > 0 && (
                    <span className="stat">{wave.completedCount} done</span>
                  )}
                  {wave.errorCount > 0 && (
                    <span className="stat error">{wave.errorCount} error</span>
                  )}
                  <span className="wave-span">
                    {shortTime(wave.startMs)} – {shortTime(wave.endMs)} ·{" "}
                    {formatSeconds((wave.endMs - wave.startMs) / 1000)}
                  </span>
                </div>
              </header>
              <div className="wave-lanes">
                {wave.runs.map((run) => {
                  const state = status(run);
                  const { leftPct, widthPct } = barGeometry(run, wave.startMs, wave.endMs, nowMs);
                  const runMarkers = markers[run.run_id];
                  const quietSec = runMarkers?.idle_seconds;
                  return (
                    <button
                      type="button"
                      key={run.run_id}
                      className={`swimlane ${selectedId === run.run_id ? "selected" : ""}`}
                      onClick={() => onSelect(run.run_id)}
                    >
                      <div className="swimlane-meta">
                        <div className="swimlane-title-row">
                          <span className="run-title">{runTitle(run)}</span>
                          <RunStatus run={run} />
                        </div>
                        <div className="swimlane-sub">
                          <span>{run.agent_id || "Unknown agent"}</span>
                          {run.model && <span>· {run.model}</span>}
                          {run.effort && <span>/ {run.effort}</span>}
                          <span>· {projectName(run.cwd)}</span>
                        </div>
                        {(run.continued_from ||
                          run.switched_from ||
                          (quietSec != null && quietSec >= 120)) && (
                          <div className="swimlane-chips">
                            {run.continued_from && (
                              <span
                                className="lineage-chip"
                                title={`Continued from ${run.continued_from}`}
                              >
                                ↳ continued
                              </span>
                            )}
                            {run.switched_from && (
                              <span
                                className="lineage-chip swap"
                                title={`Switched from ${run.switched_from.model || "—"}/${run.switched_from.effort || "—"}`}
                              >
                                model swap
                              </span>
                            )}
                            {quietSec != null && quietSec >= 120 && (
                              <span
                                className="lineage-chip quiet"
                                title="Time since the newest recorded normalized event (silence does not prove idle)"
                              >
                                quiet {formatSeconds(quietSec)}
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                      <div className="swimlane-track" aria-hidden="true">
                        <div
                          className={`swimlane-bar ${state}`}
                          style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        />
                        {(runMarkers?.steers || []).map((steer) => {
                          const pos = markerPositionPct(steer.ts, wave.startMs, wave.endMs);
                          if (pos === null) return null;
                          return (
                            <span
                              key={`s-${steer.client_id}`}
                              className="track-marker steer"
                              style={{ left: `${pos}%` }}
                              title={`Steer (${steer.status || "recorded"}) at ${steer.ts}`}
                            />
                          );
                        })}
                        {(runMarkers?.deliveries || []).map((delivery) => {
                          const pos = markerPositionPct(delivery.ts, wave.startMs, wave.endMs);
                          if (pos === null) return null;
                          return (
                            <span
                              key={`d-${delivery.ts}-${delivery.via}-${delivery.format}`}
                              className="track-marker delivery"
                              style={{ left: `${pos}%` }}
                              title={`Answer delivered (${delivery.via}) at ${delivery.ts}`}
                            />
                          );
                        })}
                      </div>
                      <div className="swimlane-right">
                        <span className="elapsed">{duration(run)}</span>
                        {run.turn_count != null && (
                          <span className="lane-turns">
                            {run.turn_count} {run.turn_count === 1 ? "turn" : "turns"}
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          ))
        )}
      </div>
    </main>
  );
}
