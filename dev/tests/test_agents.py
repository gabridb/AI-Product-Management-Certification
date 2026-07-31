"""Tests for ai/agent.py — the agent contracts and their mock implementations (P3).

All L1 (`unit`), no key. `MockAgent1`/`MockAgent2` are derived from the answer keys
("the mock *is* the spec, so it can't drift" — plan P3), so everything here is about
*derivation*: what the key says must be what the mock reports. Nothing in this file
touches a model, a prompt or a token. Both Claude implementations exist now (P5/P6) and
are tested in `test_claude_agent1.py` / `test_claude_agent2.py`; the mocks stay, because
`MockAgent2` still passing is what makes an L2 failure an orchestration bug rather than
a model one.

Written before ai/agent.py existed, per CLAUDE.md's test-first rule.
"""

import json
from pathlib import Path

import pytest

from ai.agent import (
    Agent1,
    Agent2,
    MockAgent1,
    MockAgent2,
    UnknownEntity,
    agents_for_mode,
    declared_escalations,
)
from core.schemas import CONFIDENCES, GENDERS, PRECEDENCE, Entity

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES_DIR = REPO_ROOT / "dev" / "cases"


def load_key(case_id: str) -> dict:
    return json.loads((CASES_DIR / case_id / "answer_key.json").read_text(encoding="utf-8"))


def load_document(case_id: str, name: str = "document.txt") -> str:
    return (CASES_DIR / case_id / name).read_text(encoding="utf-8")


def entity_for(key: dict, canonical: str) -> Entity:
    declared = next(e for e in key["entities"] if e["canonical"] == canonical)
    return Entity(canonical=canonical, variants=list(declared["variants"]), positions=[0])


# --- MockAgent1 (B.2 report_names) --------------------------------------------------


@pytest.mark.unit
def test_mock_agent1_reports_every_entity_the_key_declares():
    key = load_key("case_01_happy_path")
    document = load_document("case_01_happy_path")

    payload = MockAgent1(key).report_names(document)

    assert set(payload) == {"entities"}
    reported = [item["canonical_name"] for item in payload["entities"]]
    assert reported == [e["canonical"] for e in key["entities"]]
    for item in payload["entities"]:
        assert set(item) == {"canonical_name", "variants", "positions"}
        assert isinstance(item["variants"], list)


@pytest.mark.unit
def test_mock_agent1_positions_point_at_a_real_mention():
    """Positions are located in the document, not invented: B.1 says they are char
    offsets of every located mention, and positions[0] is what seeds
    `surrounding_paragraph` in P4."""

    key = load_key("case_06_correction")
    document = load_document("case_06_correction")

    for item in MockAgent1(key).report_names(document)["entities"]:
        forms = [item["canonical_name"], *item["variants"]]
        assert item["positions"], f"{item['canonical_name']} has no located mention"
        assert item["positions"] == sorted(item["positions"])
        for position in item["positions"]:
            assert any(document.startswith(form, position) for form in forms)


@pytest.mark.unit
def test_mock_agent1_filters_by_document_tag_on_the_learning_pair():
    """case_07's two documents share one key; each Agent 1 run sees only its own."""

    key = load_key("case_07_learning_pair")
    document_a = load_document("case_07_learning_pair", "document_a.txt")

    reported = [
        item["canonical_name"]
        for item in MockAgent1(key, document_tag="a").report_names(document_a)["entities"]
    ]

    assert reported == [e["canonical"] for e in key["entities"] if e["document"] == "a"]
    assert "NADIA WEXFORD" not in reported  # document b's plaintiff


# --- MockAgent2 (B.3/B.4 emit_classification) ---------------------------------------


@pytest.mark.unit
def test_mock_agent2_reads_the_grammar_fields_instead_of_inferring_them():
    """P0's rationale for putting gender/structure/title in the key: unisex names
    make inference underdetermined, so the mock *reads* rather than guesses."""

    key = load_key("case_01_happy_path")
    document = load_document("case_01_happy_path")
    declared = next(e for e in key["entities"] if e["canonical"] == "MICHAEL ANTHONY REYES")

    result = MockAgent2(key).classify(entity_for(key, "MICHAEL ANTHONY REYES"), document)

    assert result.entity == "MICHAEL ANTHONY REYES"
    assert result.detected_roles == [declared["role"]]
    assert result.gender == declared["gender"]
    assert result.structure == declared["structure"]
    assert result.title == declared["title"]
    assert result.variants == declared["variants"]
    assert result.confidence == "high"
    assert result.escalated is False
    assert result.turns == 1


@pytest.mark.unit
def test_mock_agent2_makes_exactly_the_tool_calls_the_case_requires():
    """The honest minimum. Since 2026-07-29 the key states what a case *cannot be
    solved without* rather than an exact set, so the mock does that and nothing more —
    which satisfies `required_tool_calls` and trips no `forbidden_tool_calls` by
    construction, on every case."""

    key = load_key("case_04_boundary_signature")
    document = load_document("case_04_boundary_signature")

    result = MockAgent2(key).classify(entity_for(key, "MALCOLM HARTLEY"), document)

    behavior = key["expected_behavior"]
    assert set(result.tool_calls) == set(behavior["required_tool_calls"])
    assert not set(result.tool_calls) & set(behavior["forbidden_tool_calls"])


@pytest.mark.unit
def test_mock_agent2_returns_low_confidence_on_the_escalation_case():
    """§T.4.5: case 5's mock returns confidence "low" so the *real* escalation branch
    runs. The mock must not pre-bake the escalation — that would test nothing."""

    key = load_key("case_05_escalation")
    document = load_document("case_05_escalation")

    result = MockAgent2(key).classify(entity_for(key, "ADAEZE OKONKWO"), document)

    assert result.confidence == "low"
    assert result.escalated is False
    assert result.escalation is None


@pytest.mark.unit
def test_mock_agent2_is_deterministic():
    """temperature=0 on every agent call (§2) has a mock-mode equivalent: same input,
    same output, byte for byte — case 2's reproducibility property starts here."""

    key = load_key("case_02_reproducibility")
    document = load_document("case_02_reproducibility")
    agent = MockAgent2(key)
    entity = entity_for(key, "PETER PAUL GUALTIERI")

    assert agent.classify(entity, document) == agent.classify(entity, document)


@pytest.mark.unit
def test_mock_agent2_rejects_an_entity_the_key_does_not_list():
    """Keys are exhaustive over named entities (B.6, 2026-07-27). In mock mode the key
    *is* the spec, so a name outside it is a caller bug, not noise to absorb — silently
    returning "no role" would hide it behind a plausible-looking escalation."""

    key = load_key("case_02_reproducibility")
    document = load_document("case_02_reproducibility")

    with pytest.raises(UnknownEntity):
        MockAgent2(key).classify(Entity(canonical="NOBODY AT ALL"), document)


@pytest.mark.unit
def test_mock_agent2_matches_entities_through_t6_normalization():
    key = load_key("case_02_reproducibility")
    document = load_document("case_02_reproducibility")

    result = MockAgent2(key).classify(Entity(canonical="peter  paul gualtieri"), document)

    assert result.entity == "PETER PAUL GUALTIERI"


@pytest.mark.unit
def test_every_mock_classification_is_contract_shaped():
    """Across all 7 keys: roles in PRECEDENCE, confidence in the enum, and the
    legal_entity/institution shape of B.3 (gender not_applicable, no name parts)."""

    for case_dir in sorted(p for p in CASES_DIR.iterdir() if p.is_dir()):
        key = load_key(case_dir.name)
        multi = (case_dir / "document_a.txt").exists()
        for tag in ("a", "b") if multi else (None,):
            name = f"document_{tag}.txt" if tag else "document.txt"
            document = load_document(case_dir.name, name)
            agent = MockAgent2(key, document_tag=tag)
            for declared in key["entities"]:
                if tag and declared.get("document") != tag:
                    continue
                result = agent.classify(entity_for(key, declared["canonical"]), document)
                assert all(role in PRECEDENCE for role in result.detected_roles)
                assert result.confidence in CONFIDENCES
                assert result.gender in GENDERS
                if declared["role"] in ("legal_entity", "institution"):
                    assert result.gender == "not_applicable"
                    assert result.structure == {
                        "first_names": 0, "surnames": 0, "married_surname": False
                    }
                    assert result.title is None


# --- Escalation derivation ----------------------------------------------------------


@pytest.mark.unit
def test_declared_escalations_reads_the_key_not_the_case_id():
    key = load_key("case_05_escalation")

    declared = declared_escalations(key["expected_behavior"], key["entities"])

    assert declared == {"KATIA": "low_confidence", "ADAEZE OKONKWO": "low_confidence"}


@pytest.mark.unit
def test_an_entity_can_name_its_own_escalation_instead_of_taking_it_by_position():
    """B.6 extension, 2026-07-29. Positional attribution — the first N entities take
    the N declared categories — only works while the escalating entity happens to be
    the first one mentioned. Case 5's is not: KATIA opens the order and the entity
    whose role is genuinely open appears halfway down it. `escalates` says which."""

    behavior = {
        "grading": "role_not_graded_when_escalated",
        "escalations": 1,
        "escalation_categories": ["low_confidence"],
    }
    entities = [
        {"canonical": "FIRST MENTIONED"},
        {"canonical": "THE OPEN ONE", "escalates": "low_confidence"},
    ]

    assert declared_escalations(behavior, entities) == {"THE OPEN ONE": "low_confidence"}


@pytest.mark.unit
def test_position_still_attributes_when_no_entity_claims_an_escalation():
    """The old rule stays for keys that do not use the new field."""

    behavior = {
        "grading": "role_not_graded_when_escalated",
        "escalations": 1,
        "escalation_categories": ["low_confidence"],
    }
    entities = [{"canonical": "FIRST MENTIONED"}, {"canonical": "SECOND"}]

    assert declared_escalations(behavior, entities) == {"FIRST MENTIONED": "low_confidence"}


@pytest.mark.unit
def test_explicit_escalations_must_agree_with_the_declared_categories():
    """A key that names two escalating entities while declaring one escalation is
    incoherent, and guessing which it meant is how a grader starts lying."""

    behavior = {
        "grading": "role_not_graded_when_escalated",
        "escalations": 1,
        "escalation_categories": ["low_confidence"],
    }
    entities = [
        {"canonical": "ONE", "escalates": "low_confidence"},
        {"canonical": "TWO", "escalates": "low_confidence"},
    ]

    with pytest.raises(ValueError):
        declared_escalations(behavior, entities)


@pytest.mark.unit
def test_declared_escalations_is_empty_without_the_grading_rule():
    key = load_key("case_01_happy_path")

    assert declared_escalations(key["expected_behavior"], key["entities"]) == {}


@pytest.mark.unit
def test_declared_escalations_refuses_an_incoherent_key():
    """More escalations declared than entities to attribute them to: the mock cannot
    know which entity escalates, so it stops rather than picking one."""

    behavior = {"grading": "role_not_graded_when_escalated", "escalations": 3,
                "escalation_categories": ["low_confidence", "max_turns", "unknown_role"]}

    with pytest.raises(ValueError):
        declared_escalations(behavior, [{"canonical": "ONLY ONE"}])


# --- The startup mode switch --------------------------------------------------------


@pytest.mark.unit
def test_agents_for_mode_mock_returns_the_mock_pair():
    key = load_key("case_01_happy_path")

    agent1, agent2 = agents_for_mode("mock", answer_key=key)

    assert isinstance(agent1, Agent1) and isinstance(agent1, MockAgent1)
    assert isinstance(agent2, Agent2) and isinstance(agent2, MockAgent2)


@pytest.mark.unit
def test_no_mode_can_quietly_return_a_mock_where_a_model_was_asked_for():
    """The half-live trap, restated for P6. Through P5 this was a refusal, because
    returning `ClaudeAgent1` + `MockAgent2` would have run, looked fine, and put a green
    evaluation against roles no model decided. Both halves are real now, so the guard
    becomes a positive assertion instead of an exception — but the property it protects
    is the same one, and it is the reason neither mode falls back.

    (The mode switch's own behavior is covered in `test_claude_agent2.py`; this test
    lives here because it is a statement about the *mocks*.)"""

    from ai.agent import ClaudeAgent1, ClaudeAgent2

    agent1, agent2 = agents_for_mode("live", client=object())

    assert not isinstance(agent1, (MockAgent1, MockAgent2))
    assert not isinstance(agent2, (MockAgent1, MockAgent2))
    assert isinstance(agent1, ClaudeAgent1) and isinstance(agent2, ClaudeAgent2)


@pytest.mark.unit
def test_agents_for_mode_rejects_an_unknown_mode():
    with pytest.raises(ValueError):
        agents_for_mode("turbo")


@pytest.mark.unit
def test_agents_for_mode_builds_the_right_client_for_the_requested_model(monkeypatch):
    """`agents_for_mode` never picks a client itself — `build_client_for(model)` does,
    so a non-`anthropic/*` model gets `OpenRouterChatClient` instead of the Anthropic
    SDK client without this function needing to know the difference (2026-07-31)."""

    import ai.agent as agent_module

    calls = []

    def fake_build_client_for(model, api_key=None):
        calls.append(model)
        return object()

    monkeypatch.setattr(agent_module, "build_client_for", fake_build_client_for)
    agents_for_mode("live", model="qwen/qwen3.7-flash")
    assert calls == ["qwen/qwen3.7-flash"]
