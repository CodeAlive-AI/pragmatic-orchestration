"""Projection of existing runs. No mailbox, provider, process, or registry writes."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from steer.classify import classify_failure
from steer.registry import Registry, RegistryError, TERMINAL_STATUSES
from steer.waiter import idle_seconds, last_activity_epoch
from .artifacts import ObservationError, read_events, read_final

RUN_FIELDS = ("run_id", "agent_id", "backend", "model", "effort", "cwd", "status",
              "effective_status", "started_at", "updated_at", "finished_at",
              "exit_code", "error", "error_kind", "unreadable", "continued_from",
              "switched_from", "launcher", "launcher_source", "launcher_instance",
              "turn_count", "native_session_id")
MAX_TIMELINE_RUNS = 50
MAX_MARKERS_PER_RUN = 50


def _project_run(record):
    projected = {k: record[k] for k in RUN_FIELDS if k in record}
    if not record.get("unreadable") and (
        record.get("effective_status") == "failed" or record.get("status") == "failed"
    ):
        kind = classify_failure(record.get("error"), meta=record)
        if kind:
            projected["error_kind"] = kind
    return projected


class Observer:
    def __init__(self, registry: Registry):
        self.registry = registry

    def runs(self):
        records = self.registry.list_runs()
        # started_at has one-second precision; preserve the actual launch order
        # when the same agent creates several runs within that second.
        records.sort(key=lambda m: (str(m.get("started_at") or ""),
                                    str(m.get("created_at_ns") or "")), reverse=True)
        # Keep active and problematic runs visible even with extensive history.
        records.sort(key=lambda m: m.get("status") in TERMINAL_STATUSES)
        return {"runs": [_project_run(m) for m in records[:1000]],
                "total": len(records), "registry": str(self.registry.root)}

    def timeline(self, run_ids):
        """Read-only steer, delivery, and activity markers for up to 50 visible runs."""
        if not self.registry.runs_dir.is_dir():
            return {"markers": {}}
        markers = {}
        for rid in list(dict.fromkeys(run_ids))[:MAX_TIMELINE_RUNS]:
            if not rid:
                continue
            try:
                meta = self.meta(rid)
                run_dir = self.registry.run_path(rid)
            except (RegistryError, ObservationError):
                continue
            steers = []
            active_tools_count = 0
            try:
                state = self.registry.load_state(rid)
                raw_steers = state.get("steers") if isinstance(state.get("steers"), dict) else {}
                for client_id, info in sorted(
                    raw_steers.items(),
                    key=lambda item: int(item[1].get("seq") or 0) if isinstance(item[1], dict) else 0,
                )[:MAX_MARKERS_PER_RUN]:
                    if not isinstance(info, dict):
                        continue
                    steers.append({
                        "client_id": str(client_id),
                        "status": str(info.get("status") or ""),
                        "delivery_class": str(info.get("delivery_class") or ""),
                        "ts": str(info.get("updated_at") or ""),
                    })
                raw_tools = state.get("active_tools")
                if isinstance(raw_tools, dict):
                    active_tools_count = len(raw_tools)
            except RegistryError:
                pass

            deliveries = []
            deliv_path = run_dir / "deliveries.jsonl"
            if deliv_path.is_file() and not deliv_path.is_symlink():
                try:
                    for line in deliv_path.read_text(encoding="utf-8", errors="replace").splitlines():
                        if len(deliveries) >= MAX_MARKERS_PER_RUN:
                            break
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            rec = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(rec, dict) and rec.get("ts"):
                            deliveries.append({
                                "ts": str(rec.get("ts") or ""),
                                "via": str(rec.get("via") or ""),
                                "format": str(rec.get("format") or ""),
                            })
                except OSError:
                    pass

            last_epoch = last_activity_epoch(meta)
            last_event_at = (
                datetime.fromtimestamp(last_epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if last_epoch is not None
                else None
            )
            markers[rid] = {
                "steers": steers,
                "deliveries": deliveries,
                "active_tools_count": active_tools_count,
                "idle_seconds": idle_seconds(meta),
                "last_event_at": last_event_at,
            }
        return {"markers": markers}

    def meta(self, run_id):
        # Unlike Registry.run_path, an observer must not create a missing root.
        if not self.registry.runs_dir.is_dir():
            raise ObservationError("Registry is not available")
        return self.registry.load_meta(run_id)

    def artifact_paths(self, run_id, kind):
        meta = self.meta(run_id)
        agent = str(meta.get("agent_id") or "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", agent):
            raise ObservationError("Invalid artifact agent id")
        base = Path(str(meta.get("artifacts_dir") or ""))
        if not base.is_absolute() or base.is_symlink():
            raise ObservationError("Artifact directory must be an absolute, non-symlink path")
        if kind == "events":
            return [base / "normalized" / f"{agent}.jsonl"]
        return [self.registry.run_path(run_id) / "final.txt", base / "final.txt",
                base / "final" / f"{agent}.txt"]

    def events(self, run_id, cursor):
        return read_events(self.artifact_paths(run_id, "events")[0], cursor)

    def final(self, run_id):
        return read_final(self.artifact_paths(run_id, "final"))
