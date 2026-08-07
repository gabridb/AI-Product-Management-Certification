"""B.13 ReviewService port (plan v1.7, Phases 1–7).

Four implementations behind one contract, split the way the plan builds backwards —
each phase replaces one more mocked layer without the UI noticing:

* `FixtureReviewService` — the **read** half. Loads the B.7-shaped JSON in
  `dev/fixtures/` and persists per-case mutations to `dev/review_state/` (gitignored)
  so the checked-in fixtures are never overwritten by a running app. It leaves the
  four mutations abstract, so it cannot be instantiated on its own.
* `RealReviewService` (P2.5) — the **mutation** half, for real. `correct_role` runs
  `dominant_role` -> `should_substitute` -> assign-or-release -> **replacement engine
  over the whole document**, so correcting one role flips every mention of that name
  and touches nothing else. `undo` reverses one entity through the same path. From
  P4.5 a role correction also feeds the learning cycle (B.9): the clerk's fix becomes
  a depersonalized pattern, via an injected `PatternGenerator`.
* `MockPipelineReviewService` (P3) — the **initial state**, for real. The un-reviewed
  state is produced by `core.pipeline.process` on the mock agents instead of read from
  a fixture; the fixtures become an *output* of that same code path rather than its
  source.
* `LiveReviewService` (P7) — the initial state, for *real* real: `core.pipeline.process`
  on `ClaudeAgent1`/`ClaudeAgent2`, over a document from `dev/cases/` with no
  answer_key.json anywhere in the path, and `ClaudePatternGenerator` behind
  `correct_role`'s learning cycle. Computed once and persisted before the caller ever
  sees it — real tokens are not free — and invalidated only when a *different*
  document's correction has taught a pattern this one was classified without, never
  when a clerk has already acted on this one.

All four are selected by `service_for_mode`, which `app.py` calls at startup.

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

from core.pipeline import process_corpus, rebuild_state
from core.replace import entity_forms, restore_original
from core.rules import dominant_role
from core.schemas import PRECEDENCE, ReviewService

REPO_ROOT = Path(__file__).resolve().parent
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
STATE_DIR = REPO_ROOT / "dev" / "review_state"
LEARNING_PATH = REPO_ROOT / "learning.json"
# Part I's UI runs directly on dev/ by design (CLAUDE.md): on dev/fixtures/ in
# fixture mode, and from P3 on dev/cases/ in mock mode, where the initial state is
# computed by the real pipeline instead of read from a file. From P7, live mode reads
# the same dev/cases/ documents — never the answer_key.json beside them — through
# ClaudeAgent1/ClaudeAgent2 instead of the mocks. A generic upload with no case_id at
# all is not built (LiveReviewService.process names the gap); today's live path is
# case_id-based, which is what the demo needs.
CASES_DIR = REPO_ROOT / "dev" / "cases"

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

_CASE_ID = re.compile(r"^case_(\d+)_(.+)$")


def case_index(case_id: str) -> str:
    """The `dev/cases/` folder number a queue row came from: `case_01_happy_path` -> "01".

    Derived from the id rather than stored on the state, so it cannot disagree with the
    folder the document was actually read from — the same reasoning that keeps B.1's
    offsets searched for instead of written into the answer keys.

    Two shapes it has to survive. The learning pair is one folder and two rows
    (`list_case_ids` splits it `_a`/`_b`), so the tag rides along — `07a`, `07b` —
    because two rows both reading `07` would be indistinguishable in the queue. And the
    hand-authored `state_*` UI fixtures have no case folder behind them at all, so they
    get the same em dash `type_label` already falls back to rather than an invented
    number.
    """

    match = _CASE_ID.match(case_id or "")
    if match is None:
        return "—"
    number, rest = match.group(1), match.group(2)
    tag = rest[-1] if rest[-2:] in ("_a", "_b") else ""
    return f"{number}{tag}"


class EntityNotFound(KeyError):
    """Raised when correct_role/undo is asked for a canonical name not in the case."""


class UnresolvedEscalations(ValueError):
    """Raised by approve() when the state still carries an open escalation.

    A clerk signs off on the document, not just on the entities the agent already
    resolved by itself — publishing over a pending escalation would ship a role the
    system itself flagged as undecided. Checked against the root `escalations` list
    (B.7), which `sync_root_escalations` keeps in lockstep with each entity's own
    `escalated` flag, so there is one place to ask.
    """


def list_case_ids() -> list[str]:
    """The queue-eligible documents: the 7 cases, with the learning pair split a/b.

    Read from `dev/cases/` rather than from `dev/fixtures/` since P3 — the corpus is
    what the queue browses, and in mock mode the fixtures are an *output* of it, not
    its source. A case whose fixture has not been regenerated still appears.
    """

    ids = []
    for case_dir in sorted(p for p in CASES_DIR.iterdir() if p.is_dir()):
        if (case_dir / "document.txt").exists():
            ids.append(case_dir.name)
        else:
            ids.extend(f"{case_dir.name}_{tag}" for tag in ("a", "b"))
    return sorted(ids)


def list_all_fixture_ids() -> list[str]:
    """Every fixture, including the hand-authored state_* ones (dev switcher, P1.3)."""

    return sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))


def _find_entity(state: dict, canonical: str) -> dict:
    for entity in state.get("entities", []):
        if entity.get("entity") == canonical:
            return entity
    raise EntityNotFound(canonical)


def _case_document_files(cases_dir: Path, case_id: str) -> list[Path]:
    """The source file(s) a case_id derives from, for a staleness check.

    `[document.txt, answer_key.json]` for a single-document case, `[document_a.txt,
    answer_key.json]` for one half of a tagged pair; `[]` for anything else — a
    hand-authored `state_*` fixture, say, which has no case behind it at all. Shared
    by `MockPipelineReviewService` and `LiveReviewService`: both derive their initial
    state from `dev/cases/` rather than a fixture, and both need to know what to
    watch for edits.
    """

    direct = Path(cases_dir) / case_id
    if (direct / "document.txt").exists():
        return [direct / "document.txt", direct / "answer_key.json"]
    if case_id[-2:] in ("_a", "_b"):
        parent = Path(cases_dir) / case_id[:-2]
        document = parent / f"document_{case_id[-1]}.txt"
        if document.exists():
            return [document, parent / "answer_key.json"]
    return []


def load_corpus(cases_dir: Path = CASES_DIR) -> list[tuple[str, str, dict, str | None]]:
    """`(case_id, document_text, answer_key, document_tag)` for each case document.

    One entry per *document*, not per case: the learning pair is two documents behind
    one key, and the pipeline runs over documents.
    """

    corpus = []
    for case_dir in sorted(p for p in Path(cases_dir).iterdir() if p.is_dir()):
        key = json.loads((case_dir / "answer_key.json").read_text(encoding="utf-8"))
        if (case_dir / "document.txt").exists():
            corpus.append(
                (case_dir.name, (case_dir / "document.txt").read_text(encoding="utf-8"), key, None)
            )
        else:
            for tag in ("a", "b"):
                corpus.append(
                    (
                        f"{case_dir.name}_{tag}",
                        (case_dir / f"document_{tag}.txt").read_text(encoding="utf-8"),
                        key,
                        tag,
                    )
                )
    return corpus


def _resolve_model(mode: str, requested: str | None) -> str:
    """Which model a corpus run actually uses (P8).

    Only `live` can honor an override — `dev/evaluate.py --model` is what needs this,
    to grade with `MODEL_EVAL` (Sonnet) instead of the P5/P6 default. `replay` stays
    pinned to `MODEL_ITERATE` regardless of what is asked for: the committed
    recordings were made against that model, `model` is part of the request body, and
    `ReplayClient`'s hash check would simply fail on a request built with a different
    one — so a caller cannot even accidentally replay under the wrong model.
    """

    from ai.agent import MODEL_ITERATE

    if mode == "live" and requested:
        return requested
    return MODEL_ITERATE


def run_corpus(
    cases_dir: Path = CASES_DIR,
    mode: str = "mock",
    *,
    client=None,
    patterns: list[dict] | None = None,
    cost_trace=None,
    recordings_dir: Path | None = None,
    record: bool = True,
    model: str | None = None,
    **meta,
) -> dict[str, dict]:
    """Every case document through the real pipeline, on whichever agents `mode` selects.

    One shared `SubstituteAssigner` across the pass, so no two cases in the demo queue
    wear the same fictitious name — see `core.pipeline.process_corpus`. This is the
    function `dev/generate_fixtures.py`, the mock-mode review service and
    `dev/evaluate.py` all call, which is what makes the P3 exit criterion ("live state
    pixel-equivalent to the derived fixture") true by construction rather than by
    coincidence — and what makes a live run differ from a mock one in *what the agents
    decide* and in nothing else.

    In `live` mode one client is built and shared, then wrapped per case in its own
    `Recorder`: the recordings are filed under the case they belong to (that is what
    tier L3 replays), and building a client per document would re-read `.env` eight
    times for nothing.

    `model` is P8's addition, for grading with `MODEL_EVAL` instead of P5/P6's
    `MODEL_ITERATE` default — see `_resolve_model` for why only `live` can use it.
    """

    from ai.agent import agents_for_mode, agent2_prompt_version, build_client_for

    resolved_model = _resolve_model(mode, model) if mode in ("live", "replay") else None
    if mode == "live" and client is None:
        client = build_client_for(resolved_model)
    if mode in ("live", "replay"):
        from core.learning import load_patterns

        patterns = load_patterns() if patterns is None else patterns
        meta.setdefault("model", resolved_model)
        meta.setdefault("prompt_version", agent2_prompt_version(patterns))

    items = []
    for case_id, document, key, tag in load_corpus(cases_dir):
        if mode == "mock":
            agent1, agent2 = agents_for_mode("mock", answer_key=key, document_tag=tag)
        else:
            agent1, agent2 = agents_for_mode(
                mode,
                client=client,
                case_id=case_id,
                patterns=patterns,
                cost_trace=cost_trace,
                recordings_dir=recordings_dir,
                record=record,
                model=resolved_model,
            )
        items.append((case_id, document, agent1, agent2))
    return process_corpus(items, mode=mode, cost_trace=cost_trace, **meta)


def run_mock_corpus(cases_dir: Path = CASES_DIR, **meta) -> dict[str, dict]:
    """`run_corpus` in mock mode. Kept as its own name because it is what the fixture
    generator and the mock review service mean, and neither should read as if it might
    reach a model."""

    return run_corpus(cases_dir, mode="mock", **meta)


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

    def _seed(self, case_id: str) -> dict:
        """The initial, un-reviewed state for a case. Overridden in mock mode, where
        it is computed by the pipeline instead of read from a fixture file."""

        seed_path = self._seed_path(case_id)
        if not seed_path.exists():
            raise FileNotFoundError(f"no fixture for case_id={case_id!r}")
        return json.loads(seed_path.read_text(encoding="utf-8"))

    def _seed_mtime(self, case_id: str) -> float | None:
        seed_path = self._seed_path(case_id)
        return seed_path.stat().st_mtime if seed_path.exists() else None

    def _read(self, case_id: str) -> dict:
        state_path = self._state_path(case_id)
        # Persisted state wins, but only while it is newer than the seed it was
        # derived from. Regenerating dev/fixtures/ — or editing a case document —
        # invalidates any state mutated from the previous version: keeping it would
        # silently serve stale content to the app while the tests, which read the
        # fixtures directly, stayed green (2026-07-27 — that is exactly what happened
        # to a July-22 case_01 state that outlived the answer-key corrections).
        if state_path.exists():
            seed_mtime = self._seed_mtime(case_id)
            if seed_mtime is None or state_path.stat().st_mtime >= seed_mtime:
                return json.loads(state_path.read_text(encoding="utf-8"))
        return self._seed(case_id)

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
    """P2.5 — the mutation half, running on the deterministic document core.

    From P4.5 a role correction also feeds the learning cycle (B.13): the clerk's fix
    becomes a depersonalized pattern in `learning.json`, injected into Agent 2's prompt
    on later runs. The generator is injected so P7 can swap the stub for a real one.
    """

    def __init__(self, *args, learning_path: Path | None = None, pattern_generator=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._learning_path = Path(learning_path) if learning_path else LEARNING_PATH
        self._pattern_generator = pattern_generator

    def _generator(self):
        if self._pattern_generator is None:
            from ai.agent import StubPatternGenerator

            self._pattern_generator = StubPatternGenerator()
        return self._pattern_generator

    def _learn_from_correction(
        self, state: dict, canonical: str, previous_role: str | None, new_role: str
    ) -> None:
        """One clerk correction -> one stored pattern (P4.5).

        Two deliberate quiet exits. A correction with no previous role (a
        clerk-added entity being classified for the first time) teaches nothing —
        there was no misreading. And a pattern the §T.8 guard refuses is dropped
        rather than raised: the clerk's correction is the operation that matters and
        it has already succeeded; failing it because the *optional* learning step
        produced an unusable sentence would trade the important thing for the
        incidental one. The guard still does its job — nothing is written.
        """

        if not previous_role or previous_role == new_role:
            return
        entity = _find_entity(state, canonical)
        positions = entity.get("positions") or [0]

        from ai.agent import surrounding_paragraph
        from core.learning import PatternLeak, register_correction, registry_from_state

        try:
            register_correction(
                wrong_role=previous_role,
                correct_role=new_role,
                # The *substituted* document: the generator sees fictitious names, not
                # real ones, so even a leak would be of a name nobody is protected by.
                paragraph=surrounding_paragraph(state.get("final_document") or "", positions[0]),
                generator=self._generator(),
                registry=registry_from_state(state),
                path=self._learning_path,
            )
        except PatternLeak:
            pass

    def _undo_path(self, case_id: str) -> Path:
        return self._state_dir / f"{case_id}.undo.json"

    def _read_undo(self, case_id: str) -> list[dict]:
        path = self._undo_path(case_id)
        if not path.exists():
            return []
        # Same freshness rule as _read: history taken against a fixture that has
        # since been regenerated would restore fields that no longer describe
        # anything in the document.
        seed_mtime = self._seed_mtime(case_id)
        if seed_mtime is not None and path.stat().st_mtime < seed_mtime:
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

    def undoable(self, case_id: str) -> list[str]:
        """B.13's read side of the history: which entities have something to revert.

        A list of names, not of frames — the sidebar asks a yes/no question per card,
        and a name corrected twice is still one button. Order follows the stack, so
        it is deterministic for a template to iterate.
        """

        names: list[str] = []
        for frame in self._read_undo(case_id):
            if frame["canonical"] not in names:
                names.append(frame["canonical"])
        return names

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

        corrected: dict = {}

        def mutate(state: dict) -> None:
            entity = _find_entity(state, canonical)
            # Captured before the overwrite: what the agent got wrong is half of the
            # pattern the learning cycle stores.
            corrected["previous_role"] = dominant_role(entity.get("detected_roles") or [])
            self._push_undo(case_id, canonical, entity)
            entity["detected_roles"] = [new_role]
            entity["clerk_action"] = "corrected"
            # A clerk's role correction resolves any pending escalation on this
            # entity — a human decided, so nothing is left pending.
            entity["escalated"] = False
            entity["escalation"] = None

        # _find_entity has to raise before anything is written, so probe first.
        _find_entity(self._read(case_id), canonical)
        state = self._apply(case_id, mutate)
        self._learn_from_correction(state, canonical, corrected.get("previous_role"), new_role)
        return state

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
        if state.get("escalations"):
            raise UnresolvedEscalations(
                f"{case_id}: {len(state['escalations'])} escalation(s) still open"
            )
        state["status"] = "approved"
        state["approved_by"] = clerk
        state["approved_at"] = datetime.now(timezone.utc).isoformat()
        self._write(case_id, state)
        return state


class MockPipelineReviewService(RealReviewService):
    """P3 — the initial state stops being a file and becomes a pipeline run.

    Same class as `RealReviewService` in every other respect: the four mutations, the
    persistence and the staleness rule are unchanged. What changes is where an
    un-reviewed case comes from — `core.pipeline.process` over `dev/cases/` with the
    mock agents, rather than `dev/fixtures/<case_id>.json`. Delete every case fixture
    and this service still serves the queue; that is the difference the P3 exit
    criterion is asking about.

    The `state_*` fixtures have no case behind them (they are invented documents for
    UI states the keys cannot express), so those still load from `dev/fixtures/` —
    which is what keeps the /dev/states switcher working.
    """

    def __init__(self, *args, cases_dir: Path = CASES_DIR, **kwargs):
        super().__init__(*args, **kwargs)
        self._cases_dir = Path(cases_dir)
        self._corpus_cache: dict[str, dict] | None = None
        self._corpus_stamp: float | None = None

    def _cases_stamp(self) -> float:
        return max(
            (p.stat().st_mtime for p in self._cases_dir.rglob("*") if p.is_file()), default=0.0
        )

    def _corpus(self) -> dict[str, dict]:
        """The whole corpus, computed once and re-computed when a case file changes.

        Every case, not just the one asked for, because the substitutes come off one
        assigner shared across the corpus (see `run_mock_corpus`) — asking for case 3
        alone would hand it case 1's names.
        """

        stamp = self._cases_stamp()
        if self._corpus_cache is None or stamp != self._corpus_stamp:
            self._corpus_cache = run_mock_corpus(self._cases_dir)
            self._corpus_stamp = stamp
        return self._corpus_cache

    def _case_files(self, case_id: str) -> list[Path]:
        """The source files a case's state is derived from, for the staleness rule."""

        return _case_document_files(self._cases_dir, case_id)

    def _seed(self, case_id: str) -> dict:
        corpus = self._corpus()
        if case_id in corpus:
            # A copy: the caller mutates the state it is handed, and the corpus cache
            # is shared by every subsequent load.
            return json.loads(json.dumps(corpus[case_id]))
        return super()._seed(case_id)

    def _seed_mtime(self, case_id: str) -> float | None:
        files = [path for path in self._case_files(case_id) if path.exists()]
        if files:
            return max(path.stat().st_mtime for path in files)
        return super()._seed_mtime(case_id)

    def process(self, case_id: str | None, text: str | None) -> dict:
        if case_id is not None:
            return self._read(case_id)
        raise NotImplementedError(
            "mock mode cannot process an arbitrary document: MockAgent1 reports the "
            "names an answer key declares, and an uploaded file has no key. Finding "
            "names in unseen text is ClaudeAgent1's job (P5)."
        )


class LiveReviewService(RealReviewService):
    """P7 — the UI-side live path: real `ClaudeAgent1`/`ClaudeAgent2` over a document,
    with no answer key anywhere in it.

    Unlike `MockPipelineReviewService`, this class never opens `answer_key.json` to
    build the agents — only the document text. The key stays on disk for later grading
    (`dev/evaluate.py`), exactly as the module docstring's "no answer key behind it"
    puts it. Each document gets its **own** `SubstituteAssigner` (`core.pipeline.process`
    with no shared one passed in), because a live upload has no fixed corpus to share a
    map with — that is `process_corpus`'s job, not this one's.

    A state is computed **once** — real tokens are not free — and persisted the moment
    it is computed, inside `_seed`, so the artifact exists on disk before the caller
    that triggered the run ever sees it. Every later `load()` of the same case reads
    that file back, with one exception: a *different* document's correction can teach
    Agent 2 a pattern this one was classified without, and `_read` below is what
    notices and forces a fresh run — while a document a clerk has already acted on
    (a correction, or a plain approval) is never reprocessed regardless, because
    silently overriding a human's decision would be worse than serving a stale prompt
    version ever could be.
    """

    def __init__(
        self,
        *args,
        cases_dir: Path = CASES_DIR,
        model: str | None = None,
        client=None,
        cost_trace=None,
        recordings_dir: Path | None = None,
        record: bool = False,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._cases_dir = Path(cases_dir)
        self._client = client
        self._cost_trace = cost_trace
        self._recordings_dir = recordings_dir
        # Off by default: dev/recordings/<case_id>/ is what the L3 replay suite
        # replays, seeded from dev/evaluate.py's corpus runs. A clerk clicking through
        # a live demo must not silently overwrite those files with a UI-driven
        # exchange in a different order — recording here would be exactly that.
        self._record = record
        from ai.agent import MODEL_ITERATE

        self._model = model or MODEL_ITERATE

    def _client_instance(self):
        """Built on first use, not at construction — so standing the service up (at
        Flask startup, `app.py:create_app`) never requires a key that a case which is
        never opened would not have needed anyway."""

        if self._client is None:
            from ai.agent import build_client_for

            self._client = build_client_for(self._model)
        return self._client

    def _generator(self):
        """Overrides `RealReviewService`'s stub default with the real one (P7),
        built lazily for the same reason `_client_instance` is: no key is spent
        standing up the service, only classifying and correcting for real."""

        if self._pattern_generator is None:
            from ai.agent import ClaudePatternGenerator

            self._pattern_generator = ClaudePatternGenerator(
                self._client_instance(), model=self._model, cost_trace=self._cost_trace,
            )
        return self._pattern_generator

    def _case_document_path(self, case_id: str) -> Path:
        files = _case_document_files(self._cases_dir, case_id)
        if not files:
            raise FileNotFoundError(f"no case document for case_id={case_id!r}")
        return files[0]

    def _run_pipeline(self, case_id: str) -> dict:
        from ai.agent import agent2_prompt_version, agents_for_mode
        from core.learning import load_patterns
        from core.pipeline import process

        document = self._case_document_path(case_id).read_text(encoding="utf-8")
        patterns = load_patterns(self._learning_path)
        agent1, agent2 = agents_for_mode(
            "live",
            client=self._client_instance(),
            case_id=case_id,
            patterns=patterns,
            cost_trace=self._cost_trace,
            recordings_dir=self._recordings_dir,
            record=self._record,
            model=self._model,
        )
        return process(
            document, case_id=case_id, agent1=agent1, agent2=agent2, mode="live",
            model=self._model, prompt_version=agent2_prompt_version(patterns),
            cost_trace=self._cost_trace,
        )

    def _seed(self, case_id: str) -> dict:
        """The first-ever state for a case: run live and persisted immediately, not
        read from the mock fixture `dev/fixtures/<case_id>.json` already ships (that
        fixture is `MockAgent1`/`MockAgent2`'s output, not a real classification —
        serving it here would show mock data under a `mode: "live"` banner). Falls
        back to the base fixture lookup only for a case_id with no document behind
        it at all — a hand-authored `state_*` fixture, which /dev/states still needs."""

        try:
            artifact = self._run_pipeline(case_id)
        except FileNotFoundError:
            return super()._seed(case_id)
        self._write(case_id, artifact)
        return artifact

    def _read(self, case_id: str) -> dict:
        """The base staleness rule, plus one more that only applies to a live case:
        a state computed with fewer learned patterns than exist right now is stale
        even though the document file itself never changed — a correction on a
        *different* document just taught Agent 2 something this one was classified
        without.

        Never for a case a clerk has already touched, or approved: once a human has
        acted, this class must not second-guess it by quietly re-running the model
        and overwriting the decision — the learning cycle is supposed to help the
        *next* document, not retroactively edit this one.
        """

        state = super()._read(case_id)
        if state.get("mode") != "live":
            return state
        if state.get("status") == "approved" or any(
            e.get("clerk_action") for e in state.get("entities") or []
        ):
            return state

        from ai.agent import agent2_prompt_version
        from core.learning import load_patterns

        current_version = agent2_prompt_version(load_patterns(self._learning_path))
        if state.get("prompt_version") == current_version:
            return state
        artifact = self._run_pipeline(case_id)
        self._write(case_id, artifact)
        return artifact

    def _seed_mtime(self, case_id: str) -> float | None:
        files = [p for p in _case_document_files(self._cases_dir, case_id) if p.exists()]
        if files:
            return max(p.stat().st_mtime for p in files)
        return super()._seed_mtime(case_id)

    def process(self, case_id: str | None, text: str | None) -> dict:
        if case_id is not None:
            return self._read(case_id)
        raise NotImplementedError(
            "uploading raw text with no case_id has no place to persist a state yet — "
            "the demo drives this path by case_id, through dev/cases/. A generic "
            "upload route is future work, tracked in PROGRESS.md, not part of P7's "
            "exit criterion."
        )


SERVICES = {"fixture": RealReviewService, "mock": MockPipelineReviewService}


def service_for_mode(mode: str, **kwargs) -> ReviewService:
    """The startup switch on the UI side, mirroring `ai.agent.agents_for_mode`.

    `fixture` keeps Part I's behavior (initial state read from `dev/fixtures/`) and is
    what the hand-authored UI-state catalog needs; `mock` generates it live; `live`
    (P7) runs the real agents, no answer key anywhere in the path.
    """

    if mode in SERVICES:
        return SERVICES[mode](**kwargs)
    if mode == "live":
        return LiveReviewService(**kwargs)
    if mode == "replay":
        # dev/evaluate.py --mode replay is the reproducibility check (§T.1's L3
        # tier); the clerk-facing UI has no use for it, so there is no
        # ReviewService behind it and none is planned.
        raise NotImplementedError(
            "'replay' mode has no ReviewService: it is dev/evaluate.py's "
            "reproducibility check, not something the clerk-facing UI drives. Use "
            "`python dev/evaluate.py --mode replay` directly."
        )
    raise ValueError(f"unknown mode {mode!r}: expected one of {sorted(SERVICES)} plus 'live'")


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


def present(state: dict, undoable: object = ()) -> dict:
    """Derives the case-bar + sidebar view from a raw B.7 state. Does not mutate state.

    `undoable` is the service's `undoable(case_id)` — the canonical names with a
    correction still on the undo stack. It is a parameter rather than something read
    from `state` because the history is a sidecar the service owns, and `present` is a
    pure transform over the artifact. Defaulting to empty means a caller that cannot
    answer (the queue page, which has no undo controls) draws no button, instead of
    drawing one that would pop nothing.

    A card's position must never change, including its own when a clerk corrects it
    (reported 2026-08-06 against case 5: resolving KATIA's escalation bumped
    ADAEZE OKONKWO's card down a slot; a later fix stopped that but the *edited*
    card still visibly jumped between sections, which is the part Gabriel actually
    objected to). `entities_count` buckets (`anonymized`/`kept`/`escalated`/`pending`)
    are still returned, unchanged, for their counts — but the sidebar renders
    `all_entities` instead: one list, ordered by document index, which is the one
    thing about an entity that is permanently fixed (`state["entities"]` is
    append-only — nothing ever reorders or removes from it). A status change moves an
    entity between buckets; it can never move it within `all_entities`, so no card's
    slot depends on any other entity's state, its own included.
    """

    undoable_names = set(undoable or ())
    document = state.get("final_document") or ""
    lines = document.split("\n")
    court = lines[0].strip() if len(lines) > 0 and lines[0].strip() else "—"
    case_number = "—"
    if len(lines) > 1 and lines[1].strip():
        case_number = lines[1].strip().removeprefix("CASE NO. ").strip()
    # The queue's Ruling column identifies the case by its real caption (e.g. "STATE
    # v. MICHAEL ANTHONY REYES"), not the anonymized one — a clerk picking a case off
    # the queue needs to recognize it, and `final_document` already has substitutes
    # standing in for the parties' names by this point.
    original_document = restore_original(document, state.get("entities") or [])
    original_lines = original_document.split("\n")
    title = state.get("case_id", "")
    if len(original_lines) > 3 and original_lines[3].strip():
        title = original_lines[3].strip()

    buckets: dict[str, list[dict]] = {"anonymized": [], "kept": [], "escalated": [], "pending": []}
    all_entities: list[dict] = []
    for index, entity in enumerate(state.get("entities", [])):
        view = dict(entity)
        view["_index"] = index
        view["undoable"] = entity.get("entity") in undoable_names
        bucket = _entity_bucket(entity)
        view["bucket"] = bucket
        if bucket == "escalated":
            category = (entity.get("escalation") or {}).get("category")
            view["escalation_color"] = ESCALATION_COLORS.get(category, "gray")
        buckets[bucket].append(view)
        all_entities.append(view)

    return {
        **state,
        "court": court,
        "case_number": case_number,
        "title": title,
        "case_index": case_index(state.get("case_id", "")),
        "type_label": CASE_TYPE_LABELS.get(state.get("case_id", ""), "—"),
        "status_label": STATUS_LABELS.get(state.get("status", ""), state.get("status", "")),
        "entities_count": len(state.get("entities", [])),
        "all_entities": all_entities,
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
METRICS_CURVES = ["leak_role_dep", "over_role_dep"]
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
