"""B.13 ReviewService port (plan v1.7, Phase 1).

`FixtureReviewService` is the P1 implementation: it loads the B.7-shaped JSON in
`dev/fixtures/`, mutates a per-case copy, and persists mutations to `dev/review_state/`
(gitignored) so the checked-in fixtures under `dev/fixtures/` are never overwritten by a
running app. Every mutation is view-level: `correct_role` flips the entity's role and
re-derives whether it should render as substituted, but does not re-run the real
substitute assigner or replacement engine (core/pipeline.py) — that arrives in P2.
`RealReviewService` (P2/P3) replaces this behind the same B.13 contract.

Also holds the presentation helpers used by app.py/templates: `present()` derives the
case-bar and sidebar view from a raw B.7 state, and `render_document_html()` renders the
document pane with entity chips. Both are deterministic transforms over already-decided
data — no judgment, no LLM — so they live in structure, alongside the service.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from markupsafe import Markup, escape

from core.schemas import PRECEDENCE, ReviewService

REPO_ROOT = Path(__file__).resolve().parent
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
STATE_DIR = REPO_ROOT / "dev" / "review_state"

# PRECEDENCE roles at/after this index sit below the BOUNDARY (core/schemas.py) and are
# preserved rather than substituted. Duplicated here only as an index check for
# view-level chip styling — the real policy engine (dominant_role/should_substitute) is
# core/rules.py, a P2 deliverable this module deliberately does not depend on yet.
BOUNDARY_INDEX = PRECEDENCE.index("expert_witness")

ESCALATION_COLORS = {
    "low_confidence": "red",
    "indeterminate_gender": "amber",
    "exhausted_list": "purple",
    "role_not_detected": "gray",
    "unknown_role": "gray",
    "max_turns": "gray",
}

# Appendix C "Type" column (plan v1.7) — the only case metadata not carried in the B.7
# shape itself, so it is pinned here rather than parsed or guessed.
CASE_TYPE_LABELS = {
    "case_01_happy_path": "Happy path",
    "case_02_reproducibility": "Feature",
    "case_03_boundary_self_represented": "Boundary",
    "case_04_boundary_signature": "Boundary",
    "case_05_escalation": "Edge — escalation",
    "case_06_correction": "Edge — correction",
    "case_07_learning_pair_a": "Edge — learning",
    "case_07_learning_pair_b": "Edge — learning",
}

STATUS_LABELS = {"processing": "In progress", "in_review": "To do", "approved": "Done"}


class EntityNotFound(KeyError):
    """Raised when correct_role/undo is asked for a canonical name not in the case."""


def must_substitute(role: str) -> bool:
    """True if `role` sits above the BOUNDARY (must-anonymize side)."""

    return PRECEDENCE.index(role) < BOUNDARY_INDEX


def list_case_ids() -> list[str]:
    """The queue-eligible fixtures: the 8 case_* fixtures (case_07 split a/b)."""

    return sorted(p.stem for p in FIXTURES_DIR.glob("case_*.json"))


def list_all_fixture_ids() -> list[str]:
    """Every fixture, including the hand-authored state_* ones (dev switcher, P1.3)."""

    return sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))


def _sync_root_escalations(state: dict) -> None:
    """Rebuilds B.7's root `escalations[]` from the entities that are still escalated.

    B.7 records each escalation twice — on the entity and in the root list that
    `dev/evaluate.py` (P3) and `dev/runs.csv`'s `autonomous_resolution` read. A clerk
    resolution used to clear only the entity's copy, so the artifact went on reporting
    a resolved escalation as open (2026-07-27 code review). The entities are the single
    source of truth; the root list is derived from them after every mutation, and
    `validate_results_artifact` now rejects any artifact where the two disagree.
    """

    state["escalations"] = [
        {
            "entity": entity.get("entity"),
            "category": (entity.get("escalation") or {}).get("category"),
            "reason": (entity.get("escalation") or {}).get("reason"),
        }
        for entity in state.get("entities", [])
        if entity.get("escalated")
    ]


def _find_entity(state: dict, canonical: str) -> dict:
    for entity in state.get("entities", []):
        if entity.get("entity") == canonical:
            return entity
    raise EntityNotFound(canonical)


class FixtureReviewService(ReviewService):
    """P1 implementation of B.13, backed by dev/fixtures/ + dev/review_state/."""

    def __init__(self, fixtures_dir: Path = FIXTURES_DIR, state_dir: Path = STATE_DIR):
        self._fixtures_dir = fixtures_dir
        self._state_dir = state_dir

    def _seed_path(self, case_id: str) -> Path:
        return self._fixtures_dir / f"{case_id}.json"

    def _state_path(self, case_id: str) -> Path:
        return self._state_dir / f"{case_id}.json"

    def _read(self, case_id: str) -> dict:
        seed_path = self._seed_path(case_id)
        state_path = self._state_path(case_id)
        # Persisted state wins, but only while it is newer than the fixture it
        # was derived from. Regenerating dev/fixtures/ invalidates any state
        # mutated from the previous version: keeping it would silently serve
        # stale content to the app while the tests, which read the fixtures
        # directly, stayed green (2026-07-27 — that is exactly what happened to
        # a July-22 case_01 state that outlived the answer-key corrections).
        if state_path.exists():
            if not seed_path.exists() or state_path.stat().st_mtime >= seed_path.stat().st_mtime:
                return json.loads(state_path.read_text(encoding="utf-8"))
        if not seed_path.exists():
            raise FileNotFoundError(f"no fixture for case_id={case_id!r}")
        return json.loads(seed_path.read_text(encoding="utf-8"))

    def _write(self, case_id: str, state: dict) -> None:
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._state_path(case_id).write_text(
            json.dumps(state, sort_keys=True, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def load(self, case_id: str) -> dict:
        return self._read(case_id)

    def process(self, case_id: str | None, text: str | None) -> dict:
        if case_id is not None:
            return self._read(case_id)
        raise NotImplementedError(
            "processing raw text has no fixture to load from; wired to the live "
            "pipeline in mock mode from Phase 3 onward"
        )

    def correct_role(self, case_id: str, canonical: str, new_role: str) -> dict:
        if new_role not in PRECEDENCE:
            raise ValueError(f"unknown role {new_role!r}, not in PRECEDENCE")
        state = self._read(case_id)
        entity = _find_entity(state, canonical)
        entity["_prev"] = {
            "detected_roles": list(entity["detected_roles"]),
            "substituted": entity["substituted"],
            "escalated": entity["escalated"],
            "escalation": entity["escalation"],
        }
        entity["detected_roles"] = [new_role]
        entity["clerk_action"] = "corrected"
        entity["substituted"] = must_substitute(new_role) and entity.get("substitute") is not None
        # A clerk's role correction resolves any pending escalation on this entity —
        # a human decided, so nothing is left pending (view-level; P2 keeps this rule).
        entity["escalated"] = False
        entity["escalation"] = None
        _sync_root_escalations(state)
        self._write(case_id, state)
        return state

    def undo(self, case_id: str, canonical: str) -> dict:
        state = self._read(case_id)
        entity = _find_entity(state, canonical)
        prev = entity.pop("_prev", None)
        if prev is not None:
            entity["detected_roles"] = prev["detected_roles"]
            entity["substituted"] = prev["substituted"]
            entity["escalated"] = prev["escalated"]
            entity["escalation"] = prev["escalation"]
        entity["clerk_action"] = "undone"
        _sync_root_escalations(state)
        self._write(case_id, state)
        return state

    def add_entity(self, case_id: str, text: str, positions: list[int]) -> dict:
        state = self._read(case_id)
        state.setdefault("entities", []).append(
            {
                "entity": text,
                "detected_roles": [],
                "gender": "not_applicable",
                "structure": {"first_names": 0, "surnames": 0, "married_surname": False},
                "title": None,
                "variants": [],
                "justification": "Clerk-added; pending classification.",
                "confidence": "low",
                "tool_calls": [],
                "turns": 0,
                "escalated": False,
                "escalation": None,
                "positions": list(positions),
                "substitute": None,
                "substituted": False,
                "clerk_action": "added",
            }
        )
        self._write(case_id, state)
        return state

    def approve(self, case_id: str, clerk: str) -> dict:
        state = self._read(case_id)
        state["status"] = "approved"
        state["approved_by"] = clerk
        state["approved_at"] = datetime.now(timezone.utc).isoformat()
        self._write(case_id, state)
        return state


# --- Presentation helpers -----------------------------------------------------------

_TITLE_WORD_RUN = re.compile(r"[A-Z][A-Za-z'.-]*(?: [A-Z][A-Za-z'.-]*)*")


def _entity_bucket(entity: dict) -> str:
    if entity.get("escalated"):
        return "escalated"
    if entity.get("substituted"):
        return "anonymized"
    if not entity.get("detected_roles"):
        return "pending"
    return "kept"


def present(state: dict) -> dict:
    """Derives the case-bar + sidebar view from a raw B.7 state. Does not mutate state."""

    document = state.get("final_document") or ""
    lines = document.split("\n")
    court = lines[0].strip() if len(lines) > 0 and lines[0].strip() else "—"
    case_number = "—"
    if len(lines) > 1 and lines[1].strip():
        case_number = lines[1].strip().removeprefix("CASE NO. ").strip()
    title = state.get("case_id", "")
    if len(lines) > 3 and lines[3].strip():
        title = lines[3].strip()

    buckets: dict[str, list[dict]] = {"anonymized": [], "kept": [], "escalated": [], "pending": []}
    for index, entity in enumerate(state.get("entities", [])):
        view = dict(entity)
        view["_index"] = index
        bucket = _entity_bucket(entity)
        if bucket == "escalated":
            category = (entity.get("escalation") or {}).get("category")
            view["escalation_color"] = ESCALATION_COLORS.get(category, "gray")
        buckets[bucket].append(view)

    return {
        **state,
        "court": court,
        "case_number": case_number,
        "title": title,
        "type_label": CASE_TYPE_LABELS.get(state.get("case_id", ""), "—"),
        "status_label": STATUS_LABELS.get(state.get("status", ""), state.get("status", "")),
        "entities_count": len(state.get("entities", [])),
        "anonymized": buckets["anonymized"],
        "kept": buckets["kept"],
        "escalated": buckets["escalated"],
        "pending": buckets["pending"],
        "document_html": render_document_html(state),
    }


def _substitute_variant_guesses(entity: dict) -> list[str]:
    """Guesses the substitute's surface forms by mirroring the shape of each real
    variant (title+surname, bare surname, full form) onto the substitute's own
    first/last words — the same positional component-swap rule core/substitutes.py
    will implement for real in P2.3, applied here only to find chip boundaries."""

    substitute = entity.get("substitute")
    if not substitute:
        return []
    words = substitute.split()
    last = words[-1]
    guesses = {substitute}
    title = entity.get("title")
    real_forms = [entity.get("entity", ""), *entity.get("variants", [])]
    for form in real_forms:
        form_words = form.split()
        if not form_words:
            continue
        if title and form_words[0].rstrip(".") == title.rstrip("."):
            guesses.add(f"{title} {last}".strip())
        elif len(form_words) == 1:
            guesses.add(last)
    return sorted(guesses, key=len, reverse=True)


def _resolve_span_end(document: str, position: int, candidates: list[str]) -> int:
    for candidate in candidates:
        end = position + len(candidate)
        if document[position:end] == candidate:
            return end
    match = _TITLE_WORD_RUN.match(document, position)
    if match:
        return match.end()
    end = position
    while end < len(document) and not document[end].isspace():
        end += 1
    return max(end, position + 1)


def _entity_spans(state: dict) -> list[dict]:
    document = state.get("final_document") or ""
    spans = []
    for index, entity in enumerate(state.get("entities", [])):
        bucket = _entity_bucket(entity)
        if bucket == "anonymized":
            css = "chip--anonymized"
            candidates = _substitute_variant_guesses(entity)
        elif bucket == "escalated":
            category = (entity.get("escalation") or {}).get("category")
            color = ESCALATION_COLORS.get(category, "gray")
            css = f"chip--escalated chip--{color}"
            candidates = [entity.get("entity", ""), *entity.get("variants", [])]
        elif bucket == "pending":
            css = "chip--pending"
            candidates = [entity.get("entity", ""), *entity.get("variants", [])]
        else:
            css = "chip--kept"
            candidates = [entity.get("entity", ""), *entity.get("variants", [])]
        candidates = sorted({c for c in candidates if c}, key=len, reverse=True)
        for occurrence, position in enumerate(entity.get("positions", [])):
            end = _resolve_span_end(document, position, candidates)
            spans.append(
                {
                    "start": position,
                    "end": end,
                    "entity_index": index,
                    "occurrence": occurrence,
                    "css": css,
                }
            )
    spans.sort(key=lambda span: span["start"])
    return spans


# The three curves are a [DEFAULT]-style pick (plan §2/T.6 name the metrics but not
# which three the P1 chart shows): the two role-dependent rate metrics the CI gate
# (§T.7) watches, plus autonomous_resolution — all three already 0..1 ratios, so they
# share one axis without needing tokens_per_document's separate scale.
METRICS_CURVES = ["leak_role_dep", "over_role_dep", "autonomous_resolution"]
_SVG_WIDTH, _SVG_HEIGHT, _SVG_PAD = 600, 160, 20


def metrics_series(rows: list[dict]) -> dict:
    """Builds SVG polyline point-strings for the three tracked rate curves in
    dev/runs.csv (~40 lines, no charting lib — plan P1.2)."""

    if not rows:
        return {"width": _SVG_WIDTH, "height": _SVG_HEIGHT, "series": {}, "labels": []}

    step = (_SVG_WIDTH - 2 * _SVG_PAD) / max(len(rows) - 1, 1)
    series = {}
    for key in METRICS_CURVES:
        points = []
        for index, row in enumerate(rows):
            try:
                value = float(row.get(key) or 0)
            except ValueError:
                value = 0.0
            value = min(max(value, 0.0), 1.0)
            x = _SVG_PAD + index * step
            y = _SVG_PAD + (1 - value) * (_SVG_HEIGHT - 2 * _SVG_PAD)
            points.append(f"{x:.1f},{y:.1f}")
        series[key] = " ".join(points)

    labels = [(row.get("commit") or "")[:7] for row in rows]
    return {"width": _SVG_WIDTH, "height": _SVG_HEIGHT, "series": series, "labels": labels}


def render_document_html(state: dict) -> Markup:
    """Renders final_document with entity chips, anchored by #entity-{n}-{occurrence}."""

    document = state.get("final_document") or ""
    pieces: list[Markup] = []
    cursor = 0
    for span in _entity_spans(state):
        if span["start"] < cursor:
            continue  # overlapping guess, skip rather than corrupt the render
        pieces.append(escape(document[cursor : span["start"]]))
        chip_text = document[span["start"] : span["end"]]
        anchor_id = f'entity-{span["entity_index"]}-{span["occurrence"]}'
        pieces.append(
            Markup(
                '<span class="chip {css}" id="{anchor_id}" data-entity="{entity_index}">{text}</span>'
            ).format(
                css=span["css"],
                anchor_id=anchor_id,
                entity_index=span["entity_index"],
                text=chip_text,
            )
        )
        cursor = span["end"]
    pieces.append(escape(document[cursor:]))
    return Markup("").join(pieces)
