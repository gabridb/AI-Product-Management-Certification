"""Tests for the Agent 1 boundary: context, tools, cost, replay, the loop (plan P4).

The §T.3 `ai/agent.py` block, in the plan's order — bounded context and zone labels
(4.1), the three tools (4.2), `call_with_cost` and the recorder/replay round trip
(4.3), the output validator and every loop scenario (4.4).

All L1 (`unit`), no key, no network. `ScriptedClient` (conftest, §T.2) is what stands
where the model will be: it answers with prepared turns and records what it was sent,
so the loop's control flow is tested without a prompt existing yet. That is the whole
point of the phase — after this, the only missing piece is the prompt itself.

Written before the implementation, per CLAUDE.md's test-first rule.
"""

import json

import pytest

from ai.agent import (
    CONTEXT_CHARS,
    EMIT_CLASSIFICATION,
    MAX_TURNS,
    TOOLS,
    Message,
    Recorder,
    ReplayClient,
    ReplayExhausted,
    ReplayHashMismatch,
    ToolBox,
    UnknownModelPrice,
    Usage,
    call_with_cost,
    classify,
    load_prices,
    price_of,
    request_hash,
    surrounding_paragraph,
    validate_classification_output,
    zone_label,
)
from conftest import ScriptedClient, sdk_reply, text_reply, tool_reply, valid_classification
from core.registry import CostTrace, DocumentRegistry, Trace
from core.schemas import Entity

pytestmark = pytest.mark.unit


def entity(canonical="DOROTHY MAE PRESTON", variants=("Ms. Preston",), positions=(0,)) -> Entity:
    return Entity(canonical=canonical, variants=list(variants), positions=list(positions))


def emit(payload=None, **overrides):
    return tool_reply("emit_classification", payload or valid_classification(**overrides))


# --- 4.1 Bounded context -------------------------------------------------------------


def test_surrounding_paragraph_returns_the_containing_paragraph():
    document = "First paragraph.\n\nSecond paragraph mentions JANE DOE here.\n\nThird paragraph."

    context = surrounding_paragraph(document, document.index("JANE DOE"))

    assert "JANE DOE" in context
    assert "First paragraph." in context  # a neighbour that fits in the window
    assert context.strip() == context


def test_surrounding_paragraph_respects_the_document_edges():
    document = "Only one paragraph, and the name JANE DOE is in it."

    assert surrounding_paragraph(document, 0) == document
    assert surrounding_paragraph(document, len(document) - 1) == document
    assert surrounding_paragraph("", 0) == ""


def test_surrounding_paragraph_is_bounded_on_a_long_document():
    """§T.8's anti-theater guard, at its source: on any document longer than
    2 x CONTEXT_CHARS the agent must be handed less than the whole file, or
    `search_in_document` is theater and the trace proves nothing."""

    document = ("Filler sentence about nothing in particular. " * 200) + "\n\nJANE DOE appears here."
    assert len(document) > 2 * CONTEXT_CHARS

    context = surrounding_paragraph(document, document.index("JANE DOE"))

    assert len(context) < len(document)
    assert "JANE DOE" in context


def test_surrounding_paragraph_clips_a_paragraph_longer_than_the_window():
    document = "x" * 5000 + " JANE DOE " + "y" * 5000

    context = surrounding_paragraph(document, document.index("JANE DOE"))

    assert len(context) <= 2 * CONTEXT_CHARS + len("JANE DOE")
    assert "JANE DOE" in context


@pytest.mark.parametrize(
    "position, length, expected",
    [
        (0, 1000, "header"),
        (99, 1000, "header"),
        (100, 1000, "body"),      # exactly 10% is body — the threshold is exclusive
        (850, 1000, "body"),      # exactly 85% is body, likewise
        (851, 1000, "signatures"),
        (999, 1000, "signatures"),
    ],
)
def test_zone_label_thresholds_on_both_sides(position, length, expected):
    assert zone_label(position, length) == expected


def test_zone_label_survives_an_empty_document():
    assert zone_label(0, 0) == "body"


# --- 4.2 The three tools -------------------------------------------------------------


def test_search_in_document_returns_every_hit_with_zone_and_paragraph():
    document = "CASE CAPTION: STATE v. JANE DOE\n\n" + ("Body text. " * 50) + "\n\nSigned, JANE DOE"
    box = ToolBox(document)

    result = box.search_in_document("JANE DOE")

    assert result["count"] == 2
    assert [hit["zone"] for hit in result["hits"]] == ["header", "signatures"]
    for hit in result["hits"]:
        assert "JANE DOE" in hit["paragraph"]


def test_search_returns_each_paragraph_once_however_often_the_name_appears():
    """The tool used to answer per *occurrence*, repeating a whole paragraph for each
    mention inside it — and that is what broke case 5.

    KATIA is named 20 times in a 4,000-character order, mostly in clusters, so the
    search came back as **15,167 characters** of the same few paragraphs repeated
    three and four times running. The paragraph the case turns on — the Court
    expressly declining to find her age — was in there, buried in its own echoes, and
    the agent answered from the framing it had already seen. Handing back three copies
    of a paragraph is not more evidence than one, and it undoes the bounded window the
    whole design rests on.
    """

    document = (
        "CASE CAPTION: STATE v. JANE DOE\n\n"
        "JANE DOE testified. JANE DOE was present. Counsel for JANE DOE objected.\n\n"
        + ("Body text. " * 50)
        + "\n\nSigned, JANE DOE"
    )

    result = ToolBox(document).search_in_document("JANE DOE")

    assert result["count"] == 5, "every occurrence is still counted"
    paragraphs = [hit["paragraph"] for hit in result["hits"]]
    assert len(paragraphs) == len(set(paragraphs)) == 3, paragraphs
    # And the one carrying three mentions says so, rather than appearing three times.
    crowded = next(hit for hit in result["hits"] if hit["mentions"] == 3)
    assert crowded["positions"] == sorted(crowded["positions"])
    assert len(crowded["positions"]) == 3


def test_search_in_document_reports_a_name_that_is_not_there():
    result = ToolBox("A document without that name.").search_in_document("JANE DOE")

    assert result == {"name": "JANE DOE", "hits": [], "count": 0}


def test_lookup_registry_is_tolerant_to_variants():
    """The agent hands over whatever surface form it found, not the canonical — this
    is the tool case 7's registry mechanic rests on, and the only place it is
    exercised (no dedicated eval case covers it, §T.3)."""

    registry = DocumentRegistry()
    registry.register(
        "DOROTHY MAE PRESTON", substitute="Eleanor Susan Winslow", role="witness",
        justification="testifies", confidence="high", variants=["Ms. Preston"],
    )

    found = ToolBox("doc", registry).lookup_registry("ms.  preston")

    assert found["found"] is True
    assert found["canonical"] == "DOROTHY MAE PRESTON"
    assert found["role"] == "witness"


def test_lookup_registry_reports_an_unknown_name_rather_than_guessing():
    assert ToolBox("doc", DocumentRegistry()).lookup_registry("NOBODY") == {
        "name": "NOBODY", "found": False
    }


def test_the_tool_list_matches_the_documented_three():
    from core.schemas import ESCALATION_CATEGORIES

    assert [tool["name"] for tool in TOOLS] == [
        "search_in_document", "lookup_registry", "escalate_to_human"
    ]
    categories = TOOLS[2]["input_schema"]["properties"]["category"]["enum"]
    assert set(categories) == ESCALATION_CATEGORIES  # B.5's canonical enum, not a copy


# --- 4.3 Cost, recorder, replay ------------------------------------------------------


def test_call_with_cost_accumulates_tokens_and_dollars():
    client = ScriptedClient([text_reply("hi", tokens=(1_000_000, 1_000_000))])
    costs = CostTrace()
    prices = {"models": {"m": {"input_per_mtok": 3.0, "output_per_mtok": 15.0}}}

    call_with_cost(
        client, agent="agent2", entity="JANE DOE", cost_trace=costs, prices=prices,
        model="m", max_tokens=10, messages=[],
    )

    assert costs.total_tokens() == 2_000_000
    assert costs.total_cost_usd() == pytest.approx(18.0)
    assert costs.tokens_by_agent() == {"agent2": 2_000_000}
    assert costs.tokens_by_entity() == {"JANE DOE": 2_000_000}


def test_call_with_cost_keys_by_agent_and_entity_across_calls():
    client = ScriptedClient([text_reply("a", tokens=(10, 1)), text_reply("b", tokens=(20, 2))])
    costs = CostTrace()
    prices = {"models": {"m": {"input_per_mtok": 1.0, "output_per_mtok": 1.0}}}

    call_with_cost(client, agent="agent1", cost_trace=costs, prices=prices, model="m", messages=[])
    call_with_cost(
        client, agent="agent2", entity="X", cost_trace=costs, prices=prices, model="m", messages=[]
    )

    assert costs.tokens_by_agent() == {"agent1": 11, "agent2": 22}
    assert costs.tokens_by_entity() == {"X": 22}  # the agent-1 call is document-wide


def test_pricing_an_unlisted_model_raises_rather_than_reporting_zero():
    """A run that quietly reports $0 is worse than one that stops: the number ends up
    in dev/runs.csv and is believed."""

    with pytest.raises(UnknownModelPrice):
        price_of("claude-not-in-the-file", 100, 100)


def test_the_pinned_models_are_priced():
    from ai.agent import MODEL_EVAL, MODEL_ITERATE

    prices = load_prices()
    assert set(prices["models"]) >= {MODEL_ITERATE, MODEL_EVAL}
    assert price_of(MODEL_ITERATE, 1_000_000, 0) > 0


def test_recorder_replay_round_trip_is_identical(tmp_path):
    """B.8: record an exchange, replay it, get the same results — the regression net
    that catches orchestration changes against real-shaped output at zero token cost."""

    scripted = [tool_reply("lookup_registry", {"name": "X"}), emit()]
    recorder = Recorder(ScriptedClient(list(scripted)), tmp_path, agent="agent2")
    live = classify(entity(), "Ms. Preston testified.", client=recorder, registry=DocumentRegistry())

    replayed = classify(
        entity(), "Ms. Preston testified.",
        client=ReplayClient(tmp_path, agent="agent2"), registry=DocumentRegistry(),
    )

    assert replayed == live


def test_a_recorded_sdk_turn_replays_to_the_same_request(tmp_path):
    """The regression test for P6's replay bug, and the one shape the round-trip test
    above cannot see.

    `test_recorder_replay_round_trip_is_identical` records `ai.agent.Message` objects
    and replays them into the same dataclasses, so both sides agree by construction.
    Live, the blocks are `anthropic.types` models — a different class, with extra
    fields and a different `str()`. The loop put those objects straight into its
    message history, so **every turn after the first** hashed differently on replay
    than it had live, and the whole corpus was unreplayable (2026-07-29).

    Two turns is the minimum that shows it: turn 2 is the first request whose history
    contains an assistant block.
    """

    scripted = [
        sdk_reply([("text", "Let me check."), ("tool_use", "lookup_registry", {"name": "X"}, "toolu_a")]),
        sdk_reply([("tool_use", "emit_classification", valid_classification(), "toolu_b")]),
    ]
    recorder = Recorder(ScriptedClient(scripted), tmp_path, agent="agent2")
    live = classify(entity(), "Ms. Preston testified.", client=recorder, registry=DocumentRegistry())

    replayed = classify(
        entity(), "Ms. Preston testified.",
        client=ReplayClient(tmp_path, agent="agent2"), registry=DocumentRegistry(),
    )

    assert replayed == live
    assert live.turns == 2


def test_the_message_history_carries_wire_form_blocks_not_client_objects(tmp_path):
    """Why the test above passes: what the loop appends is JSON, whatever came back.

    Pinned directly as well as through replay, because the round trip only proves the
    two sides *agree* — this proves what they agree on is the API's own wire form, so
    a third client shape (a future SDK version, a different provider skin) lands in
    the same place instead of quietly starting a fourth.
    """

    client = ScriptedClient(
        [
            sdk_reply([("tool_use", "lookup_registry", {"name": "X"}, "toolu_a")]),
            sdk_reply([("tool_use", "emit_classification", valid_classification(), "toolu_b")]),
        ]
    )
    classify(entity(), "Ms. Preston testified.", client=client, registry=DocumentRegistry())

    history = client.requests[-1]["messages"]
    assistant = [message for message in history if message["role"] == "assistant"]
    assert assistant, "the second request must carry the first turn's assistant message"
    assert assistant[0]["content"] == [
        {"type": "tool_use", "id": "toolu_a", "name": "lookup_registry", "input": {"name": "X"}}
    ]
    # And the whole request is plain JSON, which is what makes its hash stable.
    json.dumps(client.requests[-1])


def test_request_hash_refuses_to_fingerprint_a_non_json_request():
    """A stringified object is a hash that *looks* stable and is not.

    `default=str` used to swallow exactly the objects that caused the bug above, so a
    mismatch surfaced as an unexplained replay failure rather than at the point the
    unhashable thing entered the request.
    """

    with pytest.raises(TypeError):
        request_hash({"model": "m", "messages": [{"role": "assistant", "content": object()}]})


def test_replay_raises_when_the_recording_runs_out(tmp_path):
    recorder = Recorder(ScriptedClient([text_reply("hello")]), tmp_path, agent="agent2")
    recorder.messages.create(model="m", messages=[])
    replay = ReplayClient(tmp_path, agent="agent2")
    replay.messages.create(model="m", messages=[])

    with pytest.raises(ReplayExhausted):
        replay.messages.create(model="m", messages=[])


def test_replay_raises_on_a_request_it_did_not_record(tmp_path):
    """A response served against a request it never answered reproduces nothing."""

    recorder = Recorder(ScriptedClient([text_reply("hello")]), tmp_path, agent="agent2")
    recorder.messages.create(model="m", messages=[{"role": "user", "content": "one"}])

    replay = ReplayClient(tmp_path, agent="agent2")
    with pytest.raises(ReplayHashMismatch):
        replay.messages.create(model="m", messages=[{"role": "user", "content": "TWO"}])


def test_recordings_land_per_agent_in_call_order(tmp_path):
    recorder = Recorder(ScriptedClient([text_reply("a"), text_reply("b")]), tmp_path, agent="agent1")
    recorder.messages.create(model="m", messages=[])
    recorder.messages.create(model="m", messages=[])

    written = sorted(p.name for p in (tmp_path / "agent1").glob("*.json"))
    assert written == ["000.json", "001.json"]
    body = json.loads((tmp_path / "agent1" / "000.json").read_text(encoding="utf-8"))
    assert set(body) == {"request_hash", "response"}


# --- 4.4 The output validator --------------------------------------------------------


def test_a_valid_payload_has_no_errors():
    assert validate_classification_output(valid_classification()) == []


@pytest.mark.parametrize(
    "overrides, expected_field",
    [
        ({"detected_roles": ["bailiff"]}, "detected_roles"),
        ({"confidence": 0.98}, "confidence"),
        ({"gender": "purple"}, "gender"),
        # A natural person with no first name: the assigner has nothing to mirror.
        ({"structure": {"first_names": 0, "surnames": 1, "married_surname": False}}, "structure"),
        # `not_applicable` on a plaintiff — an organization's shape on a person.
        ({"detected_roles": ["plaintiff"], "gender": "not_applicable"}, "gender"),
        ({"structure": {"first_names": 1, "surnames": 0, "married_surname": True}}, "structure"),
        ({"justification": ""}, "justification"),
        ({"variants": "Ms. Preston"}, "variants"),
    ],
)
def test_each_invalid_field_is_reported(overrides, expected_field):
    errors = validate_classification_output(valid_classification(**overrides))

    assert errors, f"{overrides} should not validate"
    assert any(error.startswith(expected_field) for error in errors), errors


def test_an_organization_must_carry_the_organization_shape():
    errors = validate_classification_output(
        valid_classification(
            detected_roles=["legal_entity"], gender="female",
            structure={"first_names": 1, "surnames": 1, "married_surname": False},
        )
    )

    assert any(e.startswith("gender") for e in errors)
    assert any(e.startswith("structure") for e in errors)


# --- 4.4 Loop scenarios (§T.3) -------------------------------------------------------


def test_emit_on_turn_one():
    client = ScriptedClient([emit()])

    result = classify(entity(), "Ms. Preston testified.", client=client)

    assert result.escalated is False
    assert result.detected_roles == ["witness"]
    assert result.turns == 1
    assert result.tool_calls == []
    assert client.call_count == 1


def test_tool_then_emit():
    client = ScriptedClient([tool_reply("search_in_document", {"name": "Ms. Preston"}), emit()])

    result = classify(entity(), "Ms. Preston testified at the hearing.", client=client)

    assert result.tool_calls == ["search_in_document"]
    assert result.turns == 2
    # The tool observation went back as a tool_result, keyed to the call it answers.
    second_request = client.requests[1]
    tool_result = second_request["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "toolu_1"
    assert json.loads(tool_result["content"])["count"] == 1


def test_invalid_then_retry_then_valid():
    client = ScriptedClient([emit(detected_roles=["bailiff"]), emit()])

    result = classify(entity(), "Ms. Preston testified.", client=client)

    assert result.escalated is False
    assert result.turns == 2
    # The validation errors were handed back as feedback rather than silently fixed.
    retry_message = client.requests[1]["messages"][-1]["content"][0]
    assert retry_message["is_error"] is True
    assert "bailiff" in retry_message["content"]


def test_invalid_twice_escalates_as_unknown_role():
    client = ScriptedClient([emit(detected_roles=["bailiff"]), emit(detected_roles=["bailiff"])])

    result = classify(entity(), "Ms. Preston testified.", client=client)

    assert result.escalated is True
    assert result.escalation["category"] == "unknown_role"
    assert client.call_count == 2  # one retry, not a loop of them


def test_invalid_twice_on_a_non_role_field_escalates_as_low_confidence():
    client = ScriptedClient([emit(gender="purple"), emit(gender="purple")])

    result = classify(entity(), "Ms. Preston testified.", client=client)

    assert result.escalation["category"] == "low_confidence"


def test_never_emits_hits_max_turns():
    client = ScriptedClient([tool_reply("lookup_registry", {"name": "X"}) for _ in range(MAX_TURNS)])

    result = classify(entity(), "Ms. Preston testified.", client=client)

    assert result.escalated is True
    assert result.escalation["category"] == "max_turns"
    assert result.turns == MAX_TURNS
    assert client.call_count == MAX_TURNS


def test_free_text_is_never_parsed():
    """A confident-sounding paragraph is not a classification. The turn is spent and
    the model is told to use a tool."""

    client = ScriptedClient([text_reply("She is clearly a witness."), emit()])

    result = classify(entity(), "Ms. Preston testified.", client=client)

    assert result.detected_roles == ["witness"]  # from the emit, not the prose
    assert result.turns == 2
    assert "tools" in client.requests[1]["messages"][-1]["content"]


def test_the_agent_can_escalate_itself():
    client = ScriptedClient(
        [
            tool_reply(
                "escalate_to_human",
                {"reason": "age is never stated", "category": "low_confidence",
                 "options": ["minor", "victim"]},
            )
        ]
    )

    result = classify(entity("KATIA", (), (0,)), "KATIA, a young person.", client=client)

    assert result.escalated is True
    assert result.escalation == {"category": "low_confidence", "reason": "age is never stated"}
    assert result.tool_calls == ["escalate_to_human"]


def test_an_escalation_category_outside_the_enum_is_normalized():
    """B.5 is a closed enum and feeds the P1 color map; an unknown category would
    render as an uncolored card the clerk cannot triage."""

    client = ScriptedClient(
        [tool_reply("escalate_to_human", {"reason": "unsure", "category": "vibes"})]
    )

    result = classify(entity(), "text", client=client)

    assert result.escalation["category"] == "low_confidence"


def test_every_turn_is_traced_with_its_context_size():
    """§T.8's anti-theater guard needs the number recorded per call, not inferred."""

    trace = Trace()
    client = ScriptedClient([tool_reply("search_in_document", {"name": "X"}), emit()])
    document = "A paragraph.\n\n" + ("Filler. " * 300) + "\n\nMs. Preston testified."

    classify(entity(positions=(document.index("Ms. Preston"),)), document, client=client, trace=trace)

    turns = [event for event in trace.as_list() if event["event"] == "agent2_turn"]
    assert [event["turn"] for event in turns] == [1, 2]
    assert all(event["context_chars"] < len(document) for event in turns)


def test_the_loop_sends_the_tools_and_the_terminal_tool_every_turn():
    client = ScriptedClient([emit()])

    classify(entity(), "Ms. Preston testified.", client=client, system="PROMPT GOES HERE")

    request = client.requests[0]
    assert [tool["name"] for tool in request["tools"]] == [
        "search_in_document", "lookup_registry", "escalate_to_human", "emit_classification"
    ]
    assert request["system"] == "PROMPT GOES HERE"
    assert request["temperature"] == 0


def test_the_loop_runs_without_a_prompt():
    """The one thing P4 deliberately does not supply. If this needed a system prompt to
    work, the loop and the prompt would be entangled and P6 would be rewriting both."""

    client = ScriptedClient([emit()])

    classify(entity(), "Ms. Preston testified.", client=client)

    assert "system" not in client.requests[0]


def test_the_emit_tool_schema_is_the_b3_contract():
    schema = EMIT_CLASSIFICATION["input_schema"]

    assert set(schema["required"]) == {
        "entity", "detected_roles", "gender", "structure", "title", "variants",
        "justification", "confidence",
    }
    from core.schemas import PRECEDENCE

    assert schema["properties"]["detected_roles"]["items"]["enum"] == list(PRECEDENCE)


def test_a_message_round_trips_through_its_recorded_form():
    from ai.agent import message_from_dict

    original = Message(
        content=[*emit().content], stop_reason="tool_use", usage=Usage(7, 3), model="m"
    )

    assert message_from_dict(original.to_dict()).to_dict() == original.to_dict()
