"""Appendix A of the plan — the precedence policy (Phase 2.1).

Two deliberate departures from the appendix's literal listing, both recorded here
so the difference from the printed module is visible rather than silent:

1. **PRECEDENCE and BOUNDARY are imported, not restated.** They already live in
   core/schemas.py, which has needed them since P0 to validate answer keys. A
   second copy of a list whose *order is the policy* — a legal artifact a jurist
   reads and approves (CLAUDE.md) — is exactly the kind of thing that drifts. The
   names are re-exported here so callers can read `rules.PRECEDENCE` and get the
   one list; `dev/tests/test_rules.py` asserts it is the same object.

2. **`should_substitute` raises on an unknown role** instead of letting
   `list.index` raise a bare ValueError with no context. The appendix's version
   would also raise; this one says why. Answering `False` for an unrecognized
   label would preserve a party's real name, so it must never be the default.

Identifiers translated per Appendix D (`PRECEDENCIA` -> `PRECEDENCE`,
`FRONTERA` -> `BOUNDARY`, `rol_dominante()` -> `dominant_role()`).
"""

from __future__ import annotations

from core.schemas import BOUNDARY, PRECEDENCE

__all__ = ["PRECEDENCE", "BOUNDARY", "dominant_role", "should_substitute"]


def dominant_role(detected_roles: list[str]) -> str | None:
    """The most protective role among those detected, or None if none is known.

    None is not an error here: it is the signal the orchestrator turns into a
    `role_not_detected` / `unknown_role` escalation (B.5). Labels outside
    PRECEDENCE are dropped rather than fatal, so one hallucinated role alongside a
    real one still classifies.
    """

    known = [role for role in detected_roles if role in PRECEDENCE]
    return min(known, key=PRECEDENCE.index) if known else None


def should_substitute(role: str) -> bool:
    """True if `role` sits above the BOUNDARY, i.e. the name must be substituted."""

    if role not in PRECEDENCE:
        raise ValueError(
            f"unknown role {role!r}: not in PRECEDENCE. dominant_role() returns None "
            f"for an unrecognized label — escalate, do not ask the boundary."
        )
    return PRECEDENCE.index(role) < BOUNDARY
