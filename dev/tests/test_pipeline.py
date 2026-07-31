"""Tests for core/pipeline.py — entity assembly and the per-document orchestrator (P3).

Two blocks:

* **Entity assembly (B.1)** — hand-written `report_names` payloads, per §T.3. This is
  the seam where a real Agent 1's output meets the deterministic core in P5, so the
  dedup rule (§T.6 normalization: a detected name equal to an existing canonical *or*
  variant folds into that entity) is tested on payloads, not on cases.
* **The orchestrator** — classification -> `dominant_role` -> escalation triggers ->
  `should_substitute` -> assigner -> registry -> replacement -> B.7 artifact. The
  escalation branches are driven by stub agents rather than by cases, because five of
  the six B.5 categories have no case that produces them.

All L1 (`unit`), no key. The end-to-end mock run over the 7 cases is L2 and lives in
test_evaluate.py. Written before core/pipeline.py existed, per CLAUDE.md.
"""

import json
from pathlib import Path

import pytest

from core.pipeline import (
    RUN_METADATA_FIELDS,
    assemble_entities,
    comparable,
    process,
    process_corpus,
    rebuild_state,
    write_artifact,
)
from core.registry import DocumentRegistry, Trace
from core.schemas import ClassificationResult, Entity, validate_results_artifact

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES_DIR = REPO_ROOT / "dev" / "cases"


def load_case(case_id: str, document: str = "document.txt") -> tuple[dict, str]:
    key = json.loads((CASES_DIR / case_id / "answer_key.json").read_text(encoding="utf-8"))
    return key, (CASES_DIR / case_id / document).read_text(encoding="utf-8")


def mock_agents(key: dict, document_tag: str | None = None):
    from ai.agent import agents_for_mode

    return agents_for_mode("mock", answer_key=key, document_tag=document_tag)


def find(state: dict, canonical: str) -> dict:
    return next(e for e in state["entities"] if e["entity"] == canonical)


class StubAgent1:
    """Reports a fixed payload, whatever the document says."""

    def __init__(self, payload: dict):
        self._payload = payload

    def report_names(self, document: str) -> dict:
        return self._payload


class StubAgent2:
    """Returns a canned ClassificationResult per canonical."""

    def __init__(self, results: dict):
        self._results = results

    def classify(self, entity, document, registry=None):
        return self._results[entity.canonical]


def classification(canonical: str, **overrides) -> ClassificationResult:
    fields = {
        "entity": canonical,
        "detected_roles": ["defendant"],
        "gender": "male",
        "structure": {"first_names": 1, "surnames": 1, "married_surname": False},
        "title": None,
        "variants": [],
        "justification": "stub",
        "confidence": "high",
        "tool_calls": [],
        "turns": 1,
    }
    fields.update(overrides)
    return ClassificationResult(**fields)


# --- Entity assembly (B.1 / §T.6) ---------------------------------------------------


@pytest.mark.unit
def test_assemble_entities_maps_the_b2_payload_onto_b1_entities():
    payload = {"entities": [{"canonical_name": "JANE DOE", "variants": ["Ms. Doe"], "positions": [10, 40]}]}

    entities = assemble_entities(payload)

    assert entities == [Entity(canonical="JANE DOE", variants=["Ms. Doe"], positions=[10, 40])]


@pytest.mark.unit
def test_assemble_entities_folds_a_repeat_of_the_same_canonical():
    payload = {
        "entities": [
            {"canonical_name": "JANE DOE", "variants": ["Ms. Doe"], "positions": [10]},
            {"canonical_name": "JANE DOE", "variants": ["Doe"], "positions": [40]},
        ]
    }

    entities = assemble_entities(payload)

    assert len(entities) == 1
    assert entities[0].positions == [10, 40]
    assert entities[0].variants == ["Ms. Doe", "Doe"]


@pytest.mark.unit
def test_assemble_entities_folds_a_name_that_matches_an_existing_variant():
    """B.1's dedup rule: equal to an existing canonical **or** variant."""

    payload = {
        "entities": [
            {"canonical_name": "JANE DOE", "variants": ["Ms. Doe"], "positions": [10]},
            {"canonical_name": "Ms. Doe", "variants": [], "positions": [55]},
        ]
    }

    entities = assemble_entities(payload)

    assert len(entities) == 1
    assert entities[0].canonical == "JANE DOE"
    assert entities[0].positions == [10, 55]


@pytest.mark.unit
def test_assemble_entities_normalizes_case_and_accents_before_comparing():
    payload = {
        "entities": [
            {"canonical_name": "JOSÉ MARTÍNEZ", "variants": [], "positions": [3]},
            {"canonical_name": "jose  martinez", "variants": [], "positions": [90]},
        ]
    }

    entities = assemble_entities(payload)

    assert len(entities) == 1
    assert entities[0].canonical == "JOSÉ MARTÍNEZ"
    assert entities[0].positions == [3, 90]


@pytest.mark.unit
def test_assemble_entities_promotes_the_longer_form_to_canonical():
    """B.1: canonical is the "longest / fullest form". If Agent 1 reports the short
    form first and the full one later, the entity keeps the full one and the short
    form becomes a variant — otherwise the replacement engine has no long key to
    order first (core/replace.py's descending-length trap)."""

    payload = {
        "entities": [
            {"canonical_name": "Ms. Doe", "variants": [], "positions": [55]},
            {"canonical_name": "JANE ELIZABETH DOE", "variants": ["Ms. Doe"], "positions": [10]},
        ]
    }

    entities = assemble_entities(payload)

    assert len(entities) == 1
    assert entities[0].canonical == "JANE ELIZABETH DOE"
    assert "Ms. Doe" in entities[0].variants
    assert entities[0].canonical not in entities[0].variants


@pytest.mark.unit
def test_a_title_bearing_variant_never_becomes_the_canonical():
    """P6's live finding, and the one that made a1.0's failure *look* like it was back.

    Agent 1's prompt is explicit that a canonical carries no honorific or job title,
    and on the first full corpus run it obeyed for all six entities of case 1. The
    pipeline then handed four of them back their titles, because "the longest surface
    form wins" was applied to every entity and not only to a fold — and "Officer
    MARCUS KOWALSKI" is longer than "MARCUS KOWALSKI" while being less of a name.
    """

    payload = {
        "entities": [
            {
                "canonical_name": "MARCUS KOWALSKI",
                "variants": ["Officer MARCUS KOWALSKI", "Officer Kowalski"],
                "positions": [10],
            },
            {
                "canonical_name": "ELENA VOSS",
                "variants": ["Assistant District Attorney ELENA VOSS"],
                "positions": [40],
            },
        ]
    }

    entities = assemble_entities(payload)

    assert [e.canonical for e in entities] == ["MARCUS KOWALSKI", "ELENA VOSS"]
    # And nothing is lost: the title-bearing forms still have to be replaced.
    assert "Officer MARCUS KOWALSKI" in entities[0].variants
    assert "Officer Kowalski" in entities[0].variants


@pytest.mark.unit
def test_a_fold_prefers_the_fuller_name_over_the_merely_longer_string():
    """The fold rule survives, measured in name words rather than characters.

    Two reported entities that turn out to be one still need a canonical chosen for
    them — B.1 wants the fullest form, and `core/replace` needs the long key present
    to order it ahead of the short one. What changes is the yardstick: a title adds
    characters and no name.
    """

    payload = {
        "entities": [
            {
                "canonical_name": "Judge RENATA IBARRA",
                "variants": ["RENATA IBARRA"],
                "positions": [55],
            },
            {"canonical_name": "RENATA IBARRA", "variants": [], "positions": [10]},
        ]
    }

    entities = assemble_entities(payload)

    assert len(entities) == 1
    assert entities[0].canonical == "RENATA IBARRA"
    assert "Judge RENATA IBARRA" in entities[0].variants


@pytest.mark.unit
def test_assemble_entities_orders_by_first_appearance():
    """The order entities are assembled in is the order substitutes are handed out
    (core/substitutes.py walks the approved list "in order of appearance"), so it
    cannot be left to whatever order an agent happened to emit."""

    payload = {
        "entities": [
            {"canonical_name": "SECOND PERSON", "variants": [], "positions": [900]},
            {"canonical_name": "FIRST PERSON", "variants": [], "positions": [12]},
        ]
    }

    assert [e.canonical for e in assemble_entities(payload)] == ["FIRST PERSON", "SECOND PERSON"]


@pytest.mark.unit
def test_assemble_entities_locates_positions_when_the_payload_omits_them():
    document = "In the matter of JANE DOE, the court finds that Ms. Doe appeared."
    payload = {"entities": [{"canonical_name": "JANE DOE", "variants": ["Ms. Doe"], "positions": []}]}

    entities = assemble_entities(payload, document)

    assert entities[0].positions == [document.index("JANE DOE"), document.index("Ms. Doe")]


@pytest.mark.unit
def test_assemble_entities_drops_a_nameless_item():
    payload = {"entities": [{"canonical_name": "  ", "variants": [], "positions": [1]}]}

    assert assemble_entities(payload) == []


# --- The orchestrator ---------------------------------------------------------------


@pytest.mark.unit
def test_process_produces_a_valid_b7_artifact():
    key, document = load_case("case_01_happy_path")
    agent1, agent2 = mock_agents(key)

    artifact = process(document, case_id="case_01_happy_path", agent1=agent1, agent2=agent2)

    assert validate_results_artifact(artifact) == []
    assert artifact["case_id"] == "case_01_happy_path"
    assert artifact["mode"] == "mock"
    assert artifact["status"] == "in_review"


@pytest.mark.unit
def test_process_substitutes_above_the_boundary_and_preserves_below_it():
    key, document = load_case("case_01_happy_path")
    agent1, agent2 = mock_agents(key)

    artifact = process(document, case_id="case_01_happy_path", agent1=agent1, agent2=agent2)

    defendant = find(artifact, "MICHAEL ANTHONY REYES")
    judge = find(artifact, "RENATA IBARRA")
    assert defendant["substituted"] is True
    assert "MICHAEL ANTHONY REYES" not in artifact["final_document"]
    assert defendant["substitute"] in artifact["final_document"]
    assert judge["substituted"] is False and judge["substitute"] is None
    assert "RENATA IBARRA" in artifact["final_document"]


@pytest.mark.unit
def test_process_positions_index_the_final_document():
    key, document = load_case("case_06_correction")
    agent1, agent2 = mock_agents(key)

    artifact = process(document, case_id="case_06_correction", agent1=agent1, agent2=agent2)

    from core.replace import entity_forms

    for entity in artifact["entities"]:
        forms = entity_forms(entity)
        assert entity["positions"], f"{entity['entity']} has no position"
        for position in entity["positions"]:
            assert any(artifact["final_document"].startswith(f, position) for f in forms)


@pytest.mark.unit
def test_process_is_reproducible():
    """Case 2's property, at the pipeline level: run twice, byte-identical output
    once the per-run metadata (run_id, timestamp) is set aside."""

    key, document = load_case("case_02_reproducibility")

    first = process(document, case_id="c", agent1=mock_agents(key)[0], agent2=mock_agents(key)[1])
    second = process(document, case_id="c", agent1=mock_agents(key)[0], agent2=mock_agents(key)[1])

    assert comparable(first) == comparable(second)
    assert set(first) - set(comparable(first)) == set(RUN_METADATA_FIELDS)


@pytest.mark.unit
def test_process_registers_every_entity_and_traces_the_run():
    key, document = load_case("case_01_happy_path")
    agent1, agent2 = mock_agents(key)
    registry, trace = DocumentRegistry(), Trace()

    artifact = process(
        document, case_id="case_01_happy_path", agent1=agent1, agent2=agent2,
        registry=registry, trace=trace,
    )

    assert len(registry) == len(artifact["entities"])
    record = registry.lookup("Dr. Foss")  # a variant, not the canonical
    assert record is not None and record.role == "expert_witness"
    assert record.substitute is None  # below the BOUNDARY: nothing was assigned
    assert registry.lookup("Mr. Reyes").substitute == find(artifact, "MICHAEL ANTHONY REYES")["substitute"]
    assert len(trace) >= len(artifact["entities"])


# --- Tokens (B.7's `tokens` field) ---------------------------------------------------
#
# The field existed since P3 with a comment claiming it was "filled by call_with_cost
# (B.11) from P4.3" — nothing ever did that. Every live artifact ever produced reported
# zero tokens; `dev/evaluate.py`'s tokens_per_document metric (P8) exposed it the first
# time it was pointed at a real live run. `process()` now snapshots a passed-in
# `CostTrace` before and after its own agent calls, so only this document's own events
# land in the artifact — the same trace instance is what `agents_for_mode` hands to
# the real agents, so their `call_with_cost` events show up in it for real.


class _CostingAgent1:
    """Reports a fixed payload, and spends tokens doing it — the shape a real
    `ClaudeAgent1` has, without needing a client."""

    def __init__(self, payload: dict, cost_trace):
        self._payload = payload
        self._cost_trace = cost_trace

    def report_names(self, document: str) -> dict:
        self._cost_trace.append(
            agent="agent1", entity=None, input_tokens=100, output_tokens=20, cost_usd=0.001
        )
        return self._payload


class _CostingAgent2:
    def __init__(self, results: dict, cost_trace):
        self._results = results
        self._cost_trace = cost_trace

    def classify(self, entity, document, registry=None):
        self._cost_trace.append(
            agent="agent2", entity=entity.canonical,
            input_tokens=200, output_tokens=50, cost_usd=0.002,
        )
        return self._results[entity.canonical]


@pytest.mark.unit
def test_process_populates_tokens_from_a_passed_in_cost_trace():
    from core.registry import CostTrace

    cost_trace = CostTrace()
    # An event already in the trace before this document is processed — proves the
    # snapshot isolates *this* document's own calls rather than reporting the trace's
    # running total (which a corpus run shares across every document).
    cost_trace.append(agent="agent1", entity=None, input_tokens=9999, output_tokens=9999, cost_usd=1.0)

    payload = {"entities": [{"canonical_name": "JANE DOE", "variants": []}]}
    results = {"JANE DOE": classification("JANE DOE", gender="female")}

    artifact = process(
        "JANE DOE was here.",
        case_id="test_case",
        agent1=_CostingAgent1(payload, cost_trace),
        agent2=_CostingAgent2(results, cost_trace),
        cost_trace=cost_trace,
    )

    assert artifact["tokens"] == {
        "agent1": 120,
        "agent2_by_entity": {"JANE DOE": 250},
        "total": 370,
    }


@pytest.mark.unit
def test_process_tokens_default_to_zero_without_a_cost_trace():
    """The pre-existing, honest-by-omission default: no `cost_trace` means no claim
    about tokens, not a guess. Deliberately not defaulted to the shared module-level
    `core.registry.COST_TRACE` — this repo has hit exactly that class of test-pollution
    bug five times before (PROGRESS.md), and a global here would make every test that
    doesn't pass its own trace silently share one."""

    key, document = load_case("case_01_happy_path")
    agent1, agent2 = mock_agents(key)

    artifact = process(document, case_id="case_01_happy_path", agent1=agent1, agent2=agent2)

    assert artifact["tokens"] == {"agent1": 0, "agent2_by_entity": {}, "total": 0}


# --- Escalation branches (B.5) ------------------------------------------------------


@pytest.mark.unit
def test_low_confidence_escalates_and_is_not_substituted():
    """§T.4.5 — the branch case 5 exercises. An entity waiting on a human is not
    quietly anonymized on a provisional role, so her real name is still in the
    document: that is not a leak, it is an unpublished document in review.

    The escalating entity moved from KATIA to ADAEZE OKONKWO on 2026-07-29, and the
    move is what gives this assertion teeth. KATIA's open question was her age, and
    both readings of her *role* sit above the boundary, so she was going to be
    substituted either way. OKONKWO is either a guardian ad litem or appointed
    counsel — opposite sides — so whether her real name is published is exactly what
    the clerk is being asked."""

    key, document = load_case("case_05_escalation")
    agent1, agent2 = mock_agents(key)

    artifact = process(document, case_id="case_05_escalation", agent1=agent1, agent2=agent2)

    okonkwo = find(artifact, "ADAEZE OKONKWO")
    assert okonkwo["escalated"] is True
    assert okonkwo["escalation"]["category"] == "low_confidence"
    assert okonkwo["substituted"] is False
    assert [e["entity"] for e in artifact["escalations"]] == ["KATIA", "ADAEZE OKONKWO"]
    assert "ADAEZE OKONKWO" in artifact["final_document"]
    # Both are waiting on a clerk, and only one of the two decisions can change the
    # document: KATIA is substituted whichever way her role resolves, OKONKWO is not.
    # The key records that asymmetry; nothing in the pipeline can see it, because the
    # agent reports the role it settled on and not the alternatives it weighed.
    assert find(artifact, "KATIA")["substituted"] is False


@pytest.mark.unit
def test_no_detected_role_escalates_as_role_not_detected():
    document = "The court heard from SOMEBODY UNNAMED today."
    payload = {"entities": [{"canonical_name": "SOMEBODY UNNAMED", "variants": [], "positions": []}]}
    agent2 = StubAgent2({"SOMEBODY UNNAMED": classification("SOMEBODY UNNAMED", detected_roles=[])})

    artifact = process(document, case_id="stub", agent1=StubAgent1(payload), agent2=agent2)

    entity = find(artifact, "SOMEBODY UNNAMED")
    assert entity["escalation"]["category"] == "role_not_detected"
    assert entity["substituted"] is False
    assert validate_results_artifact(artifact) == []


@pytest.mark.unit
def test_a_label_outside_precedence_escalates_as_unknown_role():
    """And the label does not reach the artifact: B.7 only admits PRECEDENCE roles,
    so an invented one is reported in the escalation reason and dropped from
    `detected_roles` rather than persisted into a contract that forbids it."""

    document = "The court heard from SOMEBODY UNNAMED today."
    payload = {"entities": [{"canonical_name": "SOMEBODY UNNAMED", "variants": [], "positions": []}]}
    agent2 = StubAgent2(
        {"SOMEBODY UNNAMED": classification("SOMEBODY UNNAMED", detected_roles=["bailiff"])}
    )

    artifact = process(document, case_id="stub", agent1=StubAgent1(payload), agent2=agent2)

    entity = find(artifact, "SOMEBODY UNNAMED")
    assert entity["escalation"]["category"] == "unknown_role"
    assert "bailiff" in entity["escalation"]["reason"]
    assert entity["detected_roles"] == []
    assert validate_results_artifact(artifact) == []


@pytest.mark.unit
def test_an_unresolvable_gender_above_the_boundary_escalates_as_indeterminate_gender():
    """The assigner refuses to pick a first-name pool by coin flip (B.5)."""

    document = "The plaintiff CASEY MORGAN filed suit."
    payload = {"entities": [{"canonical_name": "CASEY MORGAN", "variants": [], "positions": []}]}
    agent2 = StubAgent2(
        {"CASEY MORGAN": classification("CASEY MORGAN", detected_roles=["plaintiff"], gender="not_applicable")}
    )

    artifact = process(document, case_id="stub", agent1=StubAgent1(payload), agent2=agent2)

    entity = find(artifact, "CASEY MORGAN")
    assert entity["escalation"]["category"] == "indeterminate_gender"
    assert entity["substituted"] is False
    assert "CASEY MORGAN" in artifact["final_document"]


@pytest.mark.unit
def test_an_agent_escalation_is_carried_through_untouched():
    """`escalate_to_human` (P4.2) ends processing for that entity; the orchestrator
    records the agent's own category rather than re-deriving one."""

    document = "The witness PAT QUINN testified."
    payload = {"entities": [{"canonical_name": "PAT QUINN", "variants": [], "positions": []}]}
    agent2 = StubAgent2(
        {
            "PAT QUINN": classification(
                "PAT QUINN", detected_roles=["witness"], escalated=True,
                escalation={"category": "max_turns", "reason": "no resolution after MAX_TURNS turns"},
            )
        }
    )

    artifact = process(document, case_id="stub", agent1=StubAgent1(payload), agent2=agent2)

    entity = find(artifact, "PAT QUINN")
    assert entity["escalation"] == {"category": "max_turns", "reason": "no resolution after MAX_TURNS turns"}
    assert entity["substituted"] is False


@pytest.mark.unit
def test_an_exhausted_name_list_escalates_rather_than_reusing_a_name():
    """`names.json` is a jurist-approved artifact; running off the end is B.5's
    `exhausted_list`, never a wraparound."""

    from core.substitutes import SubstituteAssigner

    document = "Plaintiffs ALPHA ONE and BETA TWO filed suit."
    payload = {
        "entities": [
            {"canonical_name": "ALPHA ONE", "variants": [], "positions": []},
            {"canonical_name": "BETA TWO", "variants": [], "positions": []},
        ]
    }
    agent2 = StubAgent2(
        {
            "ALPHA ONE": classification("ALPHA ONE", detected_roles=["plaintiff"]),
            "BETA TWO": classification("BETA TWO", detected_roles=["plaintiff"]),
        }
    )
    tiny = SubstituteAssigner({"male_first_names": ["Peter"], "female_first_names": [], "surnames": ["Blake"]})

    artifact = process(
        document, case_id="stub", agent1=StubAgent1(payload), agent2=agent2, assigner=tiny
    )

    assert find(artifact, "ALPHA ONE")["substituted"] is True
    assert find(artifact, "BETA TWO")["escalation"]["category"] == "exhausted_list"
    assert validate_results_artifact(artifact) == []


# --- Corpus runs and artifact writing -----------------------------------------------


@pytest.mark.unit
def test_process_corpus_shares_one_assigner_so_no_two_documents_collide():
    """Cross-document collisions do not corrupt anything — each document's map only
    has to be injective within itself — but two cases wearing the same fictitious
    name read as a bug to anyone comparing them side by side (Appendix G.3)."""

    items = []
    for case_id in ("case_01_happy_path", "case_02_reproducibility", "case_03_boundary_self_represented"):
        key, document = load_case(case_id)
        agent1, agent2 = mock_agents(key)
        items.append((case_id, document, agent1, agent2))

    artifacts = process_corpus(items)

    substitutes = [
        entity["substitute"]
        for artifact in artifacts.values()
        for entity in artifact["entities"]
        if entity["substitute"]
    ]
    assert len(substitutes) == len(set(substitutes))


@pytest.mark.unit
def test_write_artifact_lands_under_its_run_id(tmp_path):
    """B.7: written to runs_raw/<run_id>/<case_id>.json."""

    artifact = {"run_id": "mock-0001", "case_id": "case_02_reproducibility", "entities": []}

    path = write_artifact(artifact, tmp_path)

    assert path == tmp_path / "mock-0001" / "case_02_reproducibility.json"
    assert json.loads(path.read_text(encoding="utf-8")) == artifact


# --- The shared substitution rule ---------------------------------------------------


@pytest.mark.unit
def test_rebuild_state_is_the_one_shared_rule():
    """Phase 2 put the substitution rule in `review.rebuild_state`; P3 moved it into
    core/ so the pipeline and the review service share the definition instead of
    restating it. review.rebuild_state must still be that same function — the P3 exit
    criterion (a live run being pixel-equivalent to the derived fixture) cannot hold
    if the two paths can drift apart."""

    import review

    assert review.rebuild_state is rebuild_state


@pytest.mark.unit
def test_rebuild_state_over_a_pipeline_artifact_is_a_no_op():
    key, document = load_case("case_01_happy_path")
    agent1, agent2 = mock_agents(key)
    artifact = process(document, case_id="case_01_happy_path", agent1=agent1, agent2=agent2)
    before = json.dumps(artifact, sort_keys=True)

    rebuild_state(artifact)

    assert json.dumps(artifact, sort_keys=True) == before
