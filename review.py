"""B.13 ReviewService port (plan v1.7, Phases 1–2).

Two implementations behind one contract, split the way the plan builds backwards:

* `FixtureReviewService` — the **read** half. Loads the B.7-shaped JSON in
  `dev/fixtures/` and persists per-case mutations to `dev/review_state/` (gitignored)
  so the checked-in fixtures are never overwritten by a running app. `load`/`process`
  still come from fixtures after Phase 2; the live pipeline replaces them in P3. It
  leaves the four mutations abstract, so it cannot be instantiated on its own.
* `RealReviewService` (P2.5) — the **mutation** half, for real. `correct_role` runs
  `dominant_role` -> `should_substitute` -> assign-or-release -> **replacement engine
  over the whole document**, so correcting one role flips every mention of that name
  and touches nothing else. `undo` reverses one entity through the same path.

Phase 1's view-level mutations are gone. They could change an entity's verdict but
not the document, which meant resolving case 5's escalation left a minor's real name
in `final_document` while the card read "Kept visible" — the two `xfail(strict=True)`
acceptance tests the pre-Phase-2 code review left behind (dev/tests/test_review_service.py).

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

from core.replace import (
    apply_replacements,
    build_mapping,
    entity_forms,
    find_entity_positions,
    restore_original,
)
from core.rules import dominant_role, should_substitute
from core.schemas import PRECEDENCE, ReviewService
from core.substitutes import IndeterminateGender, ListExhausted, SubstituteAssigner, load_names

REPO_ROOT = Path(__file__).resolve().parent
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
STATE_DIR = REPO_ROOT / "dev" / "review_state"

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


def _escalate(entity: dict, category: str, reason: str) -> None:
    entity["escalated"] = True
    entity["escalation"] = {"category": category, "reason": reason}
    entity["substituted"] = False


def rebuild_state(state: dict, original_document: str | None = None) -> dict:
    """Re-derives the whole document from the entity list. Mutates `state` in place.

    This is P2's core composition (plan P2.5): policy -> assignment -> replacement,
    over every entity at once rather than the one the clerk touched. Doing the
    whole document is not overkill — it is the only way the "correct one role, all
    five mentions flip" exit criterion can hold without the caller tracking which
    spans belong to whom.

    `original_document` is the pre-substitution text. Callers that have already
    mutated the entity list **must** pass it, computed with `restore_original`
    *before* the mutation: releasing a substitution clears the entity's mapping, so
    a restore attempted afterwards would find nothing to undo and leave the
    substitute standing in the text. It is derived here only when the state is
    still self-consistent (the fixture generators' case).

    Substitution rule, in one place so the pipeline (P3) and the service agree:
    an entity is substituted iff it has a known dominant role, that role sits above
    the BOUNDARY, **and** it is not escalated. The escalation clause is what keeps
    case 5 honest — an entity waiting on a human is not quietly anonymized on a
    provisional role, and it is also why applying this function to an untouched
    fixture is a no-op.
    """

    entities = state.get("entities") or []
    document = state.get("final_document") or ""
    if original_document is None:
        original_document = restore_original(document, entities)

    assigner = SubstituteAssigner(
        load_names(), used=[e.get("substitute") for e in entities if e.get("substitute")]
    )

    for entity in entities:
        role = dominant_role(entity.get("detected_roles") or [])
        wants = role is not None and should_substitute(role) and not entity.get("escalated")
        if wants and not entity.get("substitute"):
            try:
                entity["substitute"] = assigner.assign(
                    gender=entity.get("gender") or "", structure=entity.get("structure") or {}
                )
            except ListExhausted:
                _escalate(entity, "exhausted_list", "names.json substitute list exhausted for this document")
                wants = False
            except IndeterminateGender:
                _escalate(entity, "indeterminate_gender", f"gender {entity.get('gender')!r} gives no first-name pool to draw from")
                wants = False
            except ValueError:
                # A natural person the classifier gave no name components at all
                # ({0 first names, 0 surnames}). B.5 has no "unsubstitutable shape"
                # category and is a closed enum; `low_confidence` is the honest
                # nearest — the structured output is not trustworthy enough to act on.
                _escalate(entity, "low_confidence", "reported name structure has no first names and no surnames to mirror")
                wants = False
        # A released substitute is not returned to the pool: the name stays reserved
        # to this entity, so re-tagging it back restores the same substitute instead
        # of burning a second one.
        entity["substituted"] = bool(wants and entity.get("substitute"))

    state["final_document"] = apply_replacements(original_document, build_mapping(entities))
    for entity in entities:
        entity["positions"] = find_entity_positions(state["final_document"], entity_forms(entity))
    _sync_root_escalations(state)
    return state


class FixtureReviewService(ReviewService):
    """The read half of B.13: dev/fixtures/ + dev/review_state/ persistence.

    Abstract on its own — the four mutations arrive with `RealReviewService` (P2.5).
    """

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


# Fields `undo` restores. Held in a sidecar file, not on the entity: an `_prev` key
# inside the entity is not a B.7 field and survived validation only because unknown
# keys are tolerated — flagged as contract drift by the 2026-07-27 review, and closed
# here now that the mutation half is being rewritten anyway.
UNDO_FIELDS = ("detected_roles", "substitute", "substituted", "escalated", "escalation", "clerk_action")


class RealReviewService(FixtureReviewService):
    """P2.5 — the mutation half, running on the deterministic document core."""

    def _undo_path(self, case_id: str) -> Path:
        return self._state_dir / f"{case_id}.undo.json"

    def _read_undo(self, case_id: str) -> list[dict]:
        path = self._undo_path(case_id)
        if not path.exists():
            return []
        # Same freshness rule as _read: history taken against a fixture that has
        # since been regenerated would restore fields that no longer describe
        # anything in the document.
        seed = self._seed_path(case_id)
        if seed.exists() and path.stat().st_mtime < seed.stat().st_mtime:
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_undo(self, case_id: str, stack: list[dict]) -> None:
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._undo_path(case_id).write_text(
            json.dumps(stack, sort_keys=True, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _push_undo(self, case_id: str, canonical: str, entity: dict) -> None:
        stack = self._read_undo(case_id)
        stack.append(
            {
                "canonical": canonical,
                "fields": {field: entity.get(field) for field in UNDO_FIELDS},
            }
        )
        self._write_undo(case_id, stack)

    def _pop_undo(self, case_id: str, canonical: str) -> dict | None:
        stack = self._read_undo(case_id)
        for index in range(len(stack) - 1, -1, -1):
            if stack[index]["canonical"] == canonical:
                snapshot = stack.pop(index)
                self._write_undo(case_id, stack)
                return snapshot["fields"]
        return None

    def _apply(self, case_id: str, mutate) -> dict:
        """Read -> capture the pre-substitution document -> mutate -> rebuild -> persist.

        The order is load-bearing: `restore_original` reads each entity's *current*
        substitution to invert it, so it has to run before `mutate` touches them.
        """

        state = self._read(case_id)
        original = restore_original(state.get("final_document") or "", state.get("entities") or [])
        mutate(state)
        rebuild_state(state, original)
        self._write(case_id, state)
        return state

    def correct_role(self, case_id: str, canonical: str, new_role: str) -> dict:
        if new_role not in PRECEDENCE:
            raise ValueError(f"unknown role {new_role!r}, not in PRECEDENCE")

        def mutate(state: dict) -> None:
            entity = _find_entity(state, canonical)
            self._push_undo(case_id, canonical, entity)
            entity["detected_roles"] = [new_role]
            entity["clerk_action"] = "corrected"
            # A clerk's role correction resolves any pending escalation on this
            # entity — a human decided, so nothing is left pending.
            entity["escalated"] = False
            entity["escalation"] = None

        # _find_entity has to raise before anything is written, so probe first.
        _find_entity(self._read(case_id), canonical)
        return self._apply(case_id, mutate)

    def undo(self, case_id: str, canonical: str) -> dict:
        def mutate(state: dict) -> None:
            entity = _find_entity(state, canonical)
            previous = self._pop_undo(case_id, canonical)
            if previous is not None:
                entity.update(previous)
            entity["clerk_action"] = "undone"

        _find_entity(self._read(case_id), canonical)
        return self._apply(case_id, mutate)

    def add_entity(self, case_id: str, text: str, positions: list[int]) -> dict:
        """Enqueues the clerk's selection as an unclassified entity.

        No rebuild: an entity with no role changes no substitution, and the offsets
        come from the browser's selection math over the rendered document — they are
        more precise than re-searching for the text would be.
        """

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
        elif bucket == "escalated":
            category = (entity.get("escalation") or {}).get("category")
            color = ESCALATION_COLORS.get(category, "gray")
            css = f"chip--escalated chip--{color}"
        elif bucket == "pending":
            css = "chip--pending"
        else:
            css = "chip--kept"
        # The exact surface forms the entity wears in final_document — substitute
        # forms when substituted, real ones otherwise. Until P2 these were guessed
        # from the substitute's first/last words, because B.7 stores only a start
        # offset per mention and the P0 generator's heuristic was not isomorphic to
        # anything core/ could recompute. core/substitutes.py now derives them, so
        # the chip end is read, not inferred.
        candidates = entity_forms(entity)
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
