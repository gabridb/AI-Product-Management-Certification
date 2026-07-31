"""Tests for core/registry.py (plan P2.4 — document registry and trace).

Test-first per CLAUDE.md: written before core/registry.py exists. All L1 (`unit`),
no key. Checklist covered (§T.3, core/registry.py row): `lookup` tolerant to
variants (normalized per §T.6) · TRACE / COST_TRACE append and serialize.
"""

import json

import pytest

from core.registry import CostTrace, DocumentRegistry, Trace, normalize


@pytest.fixture
def registry():
    reg = DocumentRegistry()
    reg.register(
        "ELIZABETH CARTER BENNETT",
        substitute="MARGARET SULLIVAN BRADFORD",
        role="plaintiff",
        justification="identified as plaintiff in the header",
        confidence="high",
        variants=["ELIZABETH CARTER", "Mrs. Carter"],
    )
    return reg


# ── normalization (§T.6) ────────────────────────────────────────────────────


@pytest.mark.unit
def test_normalize_casefolds_strips_accents_and_collapses_whitespace():
    assert normalize("  Mrs.\tCARTER   Bennett ") == "mrs. carter bennett"
    assert normalize("José IBÁÑEZ") == normalize("jose ibanez")


@pytest.mark.unit
def test_normalize_is_idempotent():
    once = normalize("  ÉLENA   VOSS ")
    assert normalize(once) == once


# ── registry ────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_lookup_by_canonical(registry):
    record = registry.lookup("ELIZABETH CARTER BENNETT")
    assert record.substitute == "MARGARET SULLIVAN BRADFORD"
    assert record.role == "plaintiff"


@pytest.mark.unit
def test_lookup_by_variant(registry):
    """`lookup_registry` (P4.2) hands the agent whatever surface form it found in
    the text; the registry has to recognize the variants, not just the canonical."""

    assert registry.lookup("Mrs. Carter").canonical == "ELIZABETH CARTER BENNETT"
    assert registry.lookup("ELIZABETH CARTER").role == "plaintiff"


@pytest.mark.unit
def test_lookup_is_normalization_tolerant(registry):
    assert registry.lookup("mrs.   carter") is not None
    assert registry.lookup("elizabeth carter bennett").confidence == "high"


@pytest.mark.unit
def test_lookup_unknown_returns_none(registry):
    assert registry.lookup("GORDON WHITLOCK") is None


@pytest.mark.unit
def test_contains_and_iteration(registry):
    assert "Mrs. Carter" in registry
    assert [record.canonical for record in registry] == ["ELIZABETH CARTER BENNETT"]
    assert len(registry) == 1


@pytest.mark.unit
def test_re_registering_a_canonical_replaces_the_record(registry):
    """One document, one decision per entity: a re-classification overwrites,
    it does not stack a second record the next lookup might win."""

    registry.register(
        "ELIZABETH CARTER BENNETT",
        substitute=None,
        role="lawyer",
        justification="corrected by the clerk",
        confidence="high",
        variants=["Mrs. Carter"],
    )
    assert len(registry) == 1
    assert registry.lookup("Mrs. Carter").role == "lawyer"
    assert registry.lookup("Mrs. Carter").substitute is None


@pytest.mark.unit
def test_registry_is_json_serializable(registry):
    """The registry is part of the audit story, so it has to survive a round-trip
    to disk with no custom encoder."""

    payload = json.loads(json.dumps(registry.as_dict()))
    assert payload["ELIZABETH CARTER BENNETT"]["substitute"] == "MARGARET SULLIVAN BRADFORD"


# ── TRACE / COST_TRACE ──────────────────────────────────────────────────────


@pytest.mark.unit
def test_trace_appends_and_serializes():
    trace = Trace()
    trace.append("agent2_turn", entity="ELIZABETH CARTER BENNETT", turn=1, tool="search_in_document")
    trace.append("agent2_turn", entity="ELIZABETH CARTER BENNETT", turn=2, tool="emit_classification")
    events = trace.as_list()
    assert [e["event"] for e in events] == ["agent2_turn", "agent2_turn"]
    assert events[1]["turn"] == 2
    assert json.loads(json.dumps(events)) == events


@pytest.mark.unit
def test_trace_as_list_is_a_copy():
    trace = Trace()
    trace.append("agent1_call")
    trace.as_list().append({"event": "forged"})
    assert len(trace) == 1


@pytest.mark.unit
def test_trace_reset_clears_between_documents():
    trace = Trace()
    trace.append("agent1_call")
    trace.reset()
    assert trace.as_list() == []


@pytest.mark.unit
def test_cost_trace_totals_by_agent_and_entity():
    """B.11 keys cost by agent / entity / document; the templates render the sum,
    so the sum is what has to be right."""

    costs = CostTrace()
    costs.append(agent="agent1", entity=None, input_tokens=1200, output_tokens=300, cost_usd=0.004)
    costs.append(agent="agent2", entity="KATIA", input_tokens=800, output_tokens=150, cost_usd=0.003)
    costs.append(agent="agent2", entity="KATIA", input_tokens=400, output_tokens=90, cost_usd=0.002)

    assert costs.total_tokens() == 1200 + 300 + 800 + 150 + 400 + 90
    assert costs.total_cost_usd() == pytest.approx(0.009)
    assert costs.tokens_by_entity() == {"KATIA": 800 + 150 + 400 + 90}
    assert costs.tokens_by_agent()["agent1"] == 1500


@pytest.mark.unit
def test_cost_trace_of_an_empty_run_is_zero_not_an_error():
    costs = CostTrace()
    assert costs.total_tokens() == 0
    assert costs.total_cost_usd() == 0.0
    assert costs.tokens_by_entity() == {}


@pytest.mark.unit
def test_cost_trace_dollar_totals_by_agent_and_entity():
    """P8's cost table needs $ per agent/entity, not just tokens — `cost_usd` is
    already computed and stored per event, so this is a sum, the same shape as
    `tokens_by_agent`/`tokens_by_entity`."""

    costs = CostTrace()
    costs.append(agent="agent1", entity=None, input_tokens=1200, output_tokens=300, cost_usd=0.004)
    costs.append(agent="agent2", entity="KATIA", input_tokens=800, output_tokens=150, cost_usd=0.003)
    costs.append(agent="agent2", entity="KATIA", input_tokens=400, output_tokens=90, cost_usd=0.002)

    assert costs.cost_by_agent() == {"agent1": pytest.approx(0.004), "agent2": pytest.approx(0.005)}
    assert costs.cost_by_entity() == {"KATIA": pytest.approx(0.005)}
