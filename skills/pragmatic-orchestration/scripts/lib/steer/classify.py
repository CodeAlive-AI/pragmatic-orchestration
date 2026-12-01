"""Deterministic failure classification for steerable delegate runs.

Maps recorded adapter/supervisor error strings into a small, closed set of
actionable kinds without guessing on ambiguous failures.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

QUOTA_EXHAUSTED = "quota_exhausted"
PERMISSION_REQUIRED = "permission_required"
INPUT_REQUIRED = "input_required"
SUPERVISOR_DEAD = "supervisor_dead"

KNOWN_ERROR_KINDS = frozenset(
    {
        QUOTA_EXHAUSTED,
        PERMISSION_REQUIRED,
        INPUT_REQUIRED,
        SUPERVISOR_DEAD,
    }
)

# High-precision provider quota / rate-limit signals across Codex, Claude Code,
# Antigravity (agy), Grok Build, OpenCode, Devin, and Cursor.
_QUOTA_PATTERNS = re.compile(
    r"(?i)("
    r"\bresource[_\s-]?exhausted\b"
    r"|\bquota[_\s-]?exceeded\b"
    r"|\binsufficient[_\s-]?quota\b"
    r"|\bout of quota\b"
    r"|\brate[_\s-]?limit(?:ed|s|_exceeded|_error)?\b"
    r"|\busage[_\s-]?limit(?:_exceeded|\s+exceeded|\s+reached)?\b"
    r"|\bhit your (?:usage |session |weekly |5-hour )?limit\b"
    r"|\btoo many requests\b"
    r"|\bhttp(?:\s+status)?\s*429\b"
    r"|\bstatus(?:\s+code)?[:=\s]+429\b"
    r"|\bcredit balance is too low\b"
    r"|\bbilling hard limit\b"
    r")"
)


def classify_failure(
    error: Optional[str],
    *,
    meta: Optional[Mapping[str, Any]] = None,
) -> Optional[str]:
    """Return a normalized failure kind when the error is unambiguous, else None."""
    if meta is not None:
        recorded = meta.get("error_kind")
        if isinstance(recorded, str) and recorded in KNOWN_ERROR_KINDS:
            return recorded
    text = str(error or "").strip()
    if not text:
        return None
    lower = text.lower()
    if lower == SUPERVISOR_DEAD or lower.startswith("supervisor died"):
        return SUPERVISOR_DEAD
    if PERMISSION_REQUIRED in lower:
        return PERMISSION_REQUIRED
    if INPUT_REQUIRED in lower:
        return INPUT_REQUIRED
    if _QUOTA_PATTERNS.search(text):
        return QUOTA_EXHAUSTED
    return None
