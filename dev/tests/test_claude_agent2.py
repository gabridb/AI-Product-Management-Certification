"""Phase 6 — `ClaudeAgent2`: the system prompt, the real agent, the mode switch.

Written before the implementation, per CLAUDE.md. Everything here runs on the
`ScriptedClient` from `conftest.py`: **no key, no network, no tokens.** That is not a
limitation of the tests, it is the shape of the phase — P4.4 shipped the loop tested,
so what P6 adds is a prompt and a client, and both are checkable offline.

Two things these tests deliberately pin that look like implementation detail and are
not:

* **The few-shot block goes in the `system` prompt, never in the user turn.** The user
  turn is the bounded context (§T.8's anti-theater guard measures it), so a learned
  pattern smuggled in there would inflate the very number that proves the agent is
  working from a window rather than the whole document.
* **`escalate_to_human` is a last resort, not the way to express doubt.** The escalation
  trigger is `confidence == "low"` (design v2.5), and `dev/evaluate.py` grades the exact
  tool-call set — case 5 declares `expected_tool_calls: []` *and* one escalation, which
  is only satisfiable by emitting a low-confidence classification. An agent that reached
  for the tool instead would fail a case it actually got right.
"""

import json
from pathlib import Path

import pytest
from conftest import ScriptedClient, tool_reply, valid_classification

from ai.agent import (
    AGENT2_PROMPT_VERSION,
    AGENT2_SYSTEM,
    MODEL_ITERATE,
    TEMPERATURE,
    Agent1,
    Agent2,
    ClaudeAgent1,
    ClaudeAgent2,
    MockAgent1,
    MockAgent2,
    agent2_prompt_version,
    agents_for_mode,
    build_agent2_system,
)
from core.registry import CostTrace, DocumentRegistry, Trace
from core.rules import PRECEDENCE
from core.schemas import Entity

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES_DIR = REPO_ROOT / "dev" / "cases"


def load_key(case_id: str) -> dict:
    return json.loads((CASES_DIR / case_id / "answer_key.json").read_text(encoding="utf-8"))


def load_document(case_id: str) -> str:
    return (CASES_DIR / case_id / "document.txt").read_text(encoding="utf-8")


PATTERNS = [
    {
        "pattern_id": "p001",
        "wrong_role": "lawyer",
        "correct_role": "judge",
        "pattern_text": "A name appearing alone above a court title in the closing block signed the order.",
        "created_at": "2026-07-29T00:00:00+00:00",
    },
    {
        "pattern_id": "p002",
        "wrong_role": "witness",
        "correct_role": "plaintiff",
        "pattern_text": "A name on the left of 'v.' in the caption is a party, whatever the body calls them.",
        "created_at": "2026-07-30T00:00:00+00:00",
    },
]


def preston() -> Entity:
    return Entity(
        canonical="DOROTHY MAE PRESTON",
        variants=["Ms. Preston", "PRESTON"],
        positions=[1200],
    )


# --- 6.1 The system prompt ----------------------------------------------------------


@pytest.mark.unit
def test_the_prompt_offers_every_role_the_schema_will_accept():
    """The role list is closed (Appendix A) and `emit_classification`'s enum is built
    from `PRECEDENCE`. A role the schema accepts but the prompt never mentions is a
    label the model can only reach by accident; one the prompt offers and the schema
    rejects is a guaranteed validation retry."""

    for role in PRECEDENCE:
        assert role in AGENT2_SYSTEM, f"{role!r} is emittable but never described"


@pytest.mark.unit
def test_the_prompt_asks_for_every_applicable_role_not_the_winning_one():
    """`detected_roles` is a list because precedence is *code's* decision (CLAUDE.md's
    separation). Case 3 is the case that proves it: a defendant who is also a licensed
    attorney appearing pro se must come back as both, because `dominant_role` is what
    picks `defendant` — an agent that pre-resolved to `lawyer` would preserve a party's
    real name."""

    assert "every role that applies" in AGENT2_SYSTEM


@pytest.mark.unit
def test_the_few_shot_slot_is_empty_until_something_has_been_learned():
    """`learning.json` ships empty and the demo fills it live, so the shipped prompt
    must read cleanly with no patterns — no dangling header, no placeholder."""

    system = build_agent2_system([])

    assert "{learned_patterns}" not in system
    assert "Corrections learned" not in system


@pytest.mark.unit
def test_learned_patterns_are_injected_into_the_prompt_oldest_first():
    system = build_agent2_system(PATTERNS)

    first = system.index(PATTERNS[0]["pattern_text"])
    second = system.index(PATTERNS[1]["pattern_text"])
    assert 0 < first < second


@pytest.mark.unit
def test_the_prompt_version_records_how_many_few_shots_it_carried():
    """B.12: `dev/runs.csv` is only interpretable if a row says which prompt ran *and*
    how much learning it carried. Two runs of `p1.0` with 0 and 6 patterns are not the
    same experiment."""

    assert agent2_prompt_version([]) == f"{AGENT2_PROMPT_VERSION}+fs0"
    assert agent2_prompt_version(PATTERNS) == f"{AGENT2_PROMPT_VERSION}+fs2"
    assert agent2_prompt_version(None) == f"{AGENT2_PROMPT_VERSION}+fs0"


@pytest.mark.unit
def test_the_prompt_prefers_low_confidence_over_reaching_for_the_escalation_tool():
    """Case 5 declares `expected_tool_calls: []` and one escalation at the same time.
    The only way both hold is an `emit_classification` with `confidence: "low"` — the
    pipeline escalates on the label (design v2.5). If the prompt stops saying so, case
    5 starts failing on a tool call it was right to make."""

    assert "escalate_to_human" in AGENT2_SYSTEM
    assert "last resort" in AGENT2_SYSTEM
    assert '"low"' in AGENT2_SYSTEM


@pytest.mark.unit
def test_the_prompt_forbids_resolving_what_the_court_left_open():
    """p1.2, and case 5's whole reason to exist.

    The order records that the judge "declines to make a finding" on KATIA's age and
    "reserves ruling on that threshold question". The agent answered `minor` at high
    confidence anyway — twice, across two runs and two versions of the search tool —
    reasoning from the kind of proceeding it is. A welfare hearing is *conducted* as
    though its subject is a child; that is its premise, not a finding, and an
    anonymizer that closes a question the court left open has made a judicial decision
    nobody asked it for.
    """

    assert "If the document says a question is open, it is open" in AGENT2_SYSTEM
    assert "declines to make a finding" in AGENT2_SYSTEM
    assert "reserves ruling" in AGENT2_SYSTEM


@pytest.mark.unit
def test_the_prompt_keeps_organizations_out_of_the_person_roles():
    """p1.1, and the clearest case of the prompt being right in general and silent on
    a case. "The party a civil action is brought against" describes DELACROIX FARMS
    LLC exactly, so the model answered `defendant` — which B.3 rejects for having no
    gender and no first name, twice, so a company that needed no human judgment at all
    escalated to a clerk. Two of eight documents, both on the defendant organization.
    """

    assert "A company is never `defendant` or `plaintiff`" in AGENT2_SYSTEM
    assert "legal_entity" in AGENT2_SYSTEM and "institution" in AGENT2_SYSTEM


@pytest.mark.unit
def test_the_prompt_sends_the_agent_looking_for_a_pronoun_before_it_gives_up():
    """Case 4's plaintiff is named in the caption and gendered nine lines later, and
    the agent only ever sees the caption. Left to the p1.0 wording — "do not search
    for a fact the document never states" — it read gender as one of those facts and
    escalated `indeterminate_gender` on a document that says "he" six times."""

    assert "Gender is not one of those facts" in AGENT2_SYSTEM
    assert "search for the name and read the other paragraphs" in AGENT2_SYSTEM


@pytest.mark.unit
def test_the_prompt_says_what_the_registry_can_actually_hold():
    """It was described as "cheaper and more consistent than reasoning it out a second
    time", which invites calling it every time. It holds entities already classified
    in this document, so a lookup of the entity just handed over always misses — six
    of the eight documents spent a turn discovering that."""

    assert "already been classified" in AGENT2_SYSTEM
    assert "never will be" in AGENT2_SYSTEM


# --- 6.2 `ClaudeAgent2` --------------------------------------------------------------


@pytest.mark.unit
def test_claude_agent2_satisfies_the_contract_the_pipeline_depends_on():
    assert issubclass(ClaudeAgent2, Agent2)
    assert isinstance(ClaudeAgent2(ScriptedClient([])), Agent2)


@pytest.mark.unit
def test_classify_returns_what_the_model_emitted():
    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    result = ClaudeAgent2(client).classify(preston(), load_document("case_06_correction"))

    assert result.entity == "DOROTHY MAE PRESTON"
    assert result.detected_roles == ["witness"]
    assert result.confidence == "high"
    assert result.turns == 1
    assert result.escalated is False


@pytest.mark.unit
def test_classify_sends_the_assembled_prompt_as_the_system_prompt():
    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    ClaudeAgent2(client, patterns=PATTERNS).classify(
        preston(), load_document("case_06_correction")
    )

    request = client.requests[0]
    assert request["system"] == build_agent2_system(PATTERNS)
    assert PATTERNS[0]["pattern_text"] in request["system"]


@pytest.mark.unit
def test_learned_patterns_never_ride_along_in_the_user_turn():
    """The user turn is the bounded context and nothing else. A pattern smuggled in
    there would inflate `context_chars` — the number §T.8 uses to prove the agent is
    working from a window rather than from the whole document."""

    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    ClaudeAgent2(client, patterns=PATTERNS).classify(
        preston(), load_document("case_06_correction")
    )

    user_turns = json.dumps(client.requests[0]["messages"], default=str)
    assert PATTERNS[0]["pattern_text"] not in user_turns


@pytest.mark.unit
def test_classify_sends_the_pinned_model_and_temperature_zero():
    """Case 2's reproducibility is a property of the request, not of the model's mood."""

    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    ClaudeAgent2(client).classify(preston(), load_document("case_06_correction"))

    assert client.requests[0]["model"] == MODEL_ITERATE
    assert client.requests[0]["temperature"] == TEMPERATURE


@pytest.mark.unit
def test_classify_offers_the_three_tools_and_the_terminal_one():
    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    ClaudeAgent2(client).classify(preston(), load_document("case_06_correction"))

    offered = {tool["name"] for tool in client.requests[0]["tools"]}
    assert offered == {
        "search_in_document",
        "lookup_registry",
        "escalate_to_human",
        "emit_classification",
    }


@pytest.mark.unit
def test_the_model_is_handed_a_window_not_the_document():
    """§T.8's anti-theater guard, at the agent rather than at the helper: if the whole
    document reached the model, `search_in_document` would be a re-read of something it
    already had, and every tool-call assertion in the suite would be measuring nothing."""

    document = load_document("case_06_correction")
    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    ClaudeAgent2(client).classify(preston(), document)

    sent = client.requests[0]["messages"][0]["content"]
    assert len(sent) < len(document) / 2
    assert document not in sent


@pytest.mark.unit
def test_cost_is_attributed_to_agent2_and_to_the_entity():
    """B.11: a per-entity cost table is what makes "which name was expensive" answerable
    at all, and `call_with_cost` is the only path to `messages.create`."""

    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])
    cost = CostTrace()

    ClaudeAgent2(client, cost_trace=cost).classify(
        preston(), load_document("case_06_correction")
    )

    entries = cost.as_list()
    assert len(entries) == 1
    assert entries[0]["agent"] == "agent2"
    assert entries[0]["entity"] == "DOROTHY MAE PRESTON"
    assert cost.total_cost_usd() > 0


@pytest.mark.unit
def test_a_low_confidence_answer_is_carried_through_rather_than_escalated_here():
    """The agent reports; the pipeline decides. `core/pipeline.apply_escalation_triggers`
    is the single place a category is chosen, and an agent that pre-baked the escalation
    would take that branch out of the run — the same reason `MockAgent2` refuses to."""

    client = ScriptedClient(
        [tool_reply("emit_classification", valid_classification(confidence="low"))]
    )

    result = ClaudeAgent2(client).classify(preston(), load_document("case_06_correction"))

    assert result.confidence == "low"
    assert result.escalated is False
    assert result.escalation is None


@pytest.mark.unit
def test_the_registry_the_caller_passes_is_the_one_the_tools_query():
    """`lookup_registry` has to see decisions made earlier in *this* document — that is
    the whole reason the pipeline registers each entity as it goes."""

    registry = DocumentRegistry()
    registry.register(
        "HELEN BRENNAN", substitute="Alice Norwood", role="plaintiff",
        justification="captioned party", confidence="high", variants=["Ms. Brennan"],
    )
    client = ScriptedClient(
        [
            tool_reply("lookup_registry", {"name": "Ms. Brennan"}, block_id="toolu_a"),
            tool_reply("emit_classification", valid_classification(), block_id="toolu_b"),
        ]
    )

    result = ClaudeAgent2(client).classify(
        preston(), load_document("case_06_correction"), registry
    )

    observation = json.loads(client.requests[1]["messages"][-1]["content"][0]["content"])
    assert observation["found"] is True
    assert observation["canonical"] == "HELEN BRENNAN"
    assert observation["role"] == "plaintiff"
    assert result.tool_calls == ["lookup_registry"]


@pytest.mark.unit
def test_the_model_cannot_drop_a_surface_form_by_echoing_it_back_short():
    """The a1.0 leak with the agents swapped, and the reason `merged_variants` exists.

    B.3 has Agent 2 repeat the variants it was handed. Believe the echo and a model that
    repeats two of three forms silently removes the third from `build_mapping` — every
    mention written that way survives into the published document, while the entity
    shows a substitute and looks fully handled. Which strings name this person is a
    *finding* Agent 1 already made and `core/replace` already verified; Agent 2 decides
    the role. So the echo may add and may never subtract.
    """

    entity = preston()
    client = ScriptedClient(
        [
            tool_reply(
                "emit_classification",
                valid_classification(variants=["Ms. Preston", "D. PRESTON"]),
            )
        ]
    )

    result = ClaudeAgent2(client).classify(entity, load_document("case_06_correction"))

    assert "PRESTON" in result.variants, "a form Agent 1 found was dropped by the echo"
    assert "Ms. Preston" in result.variants
    assert "D. PRESTON" in result.variants, "the echo may still add a name-bearing form"
    assert entity.canonical not in result.variants


@pytest.mark.unit
def test_the_model_cannot_add_a_role_descriptor_as_a_surface_form():
    """The other half of the same rule, and the one the first live corpus run needed.

    P5 left the addition side open on the reasoning that "a form the model invents is
    harmless — it matches nothing in the text". `"the witness"` matches plenty: the
    engine replaces every occurrence of every form it is handed, so accepting it
    publishes a document where a fictitious person appears wherever the role was
    named. Rejected in `core/replace.is_surface_form`, where the arithmetic belongs;
    asserted here because this is the path the model actually reaches it by.
    """

    client = ScriptedClient(
        [
            tool_reply(
                "emit_classification",
                valid_classification(variants=["Ms. Preston", "the witness", "the deponent"]),
            )
        ]
    )

    result = ClaudeAgent2(client).classify(preston(), load_document("case_06_correction"))

    assert "the witness" not in result.variants
    assert "the deponent" not in result.variants
    assert "Ms. Preston" in result.variants


@pytest.mark.unit
def test_the_model_cannot_rename_the_entity_agent_1_found():
    """`merged_variants`'s rule applied to the canonical, which P6's first live run
    showed was missing.

    Handed `"Officer MARCUS KOWALSKI"`, the model is free to answer with the name
    tidied, expanded, or with a title bolted on — and whichever it picks becomes the
    entity's identity in B.7 while `positions`, the substitute's shape and every
    replaced mention still come from the string Agent 1 verified against the
    document. Two names, one card.
    """

    entity = Entity(canonical="Officer MARCUS KOWALSKI", variants=["Officer Kowalski"], positions=[0])
    client = ScriptedClient(
        [tool_reply("emit_classification", valid_classification(entity="MARCUS KOWALSKI"))]
    )

    result = ClaudeAgent2(client).classify(entity, load_document("case_01_happy_path"))

    assert result.entity == "Officer MARCUS KOWALSKI"


@pytest.mark.unit
def test_the_trace_records_every_turn_for_the_review_screen():
    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])
    trace = Trace()

    ClaudeAgent2(client, trace=trace).classify(preston(), load_document("case_06_correction"))

    events = [event for event in trace.as_list() if event["event"] == "agent2_turn"]
    assert len(events) == 1
    assert events[0]["entity"] == "DOROTHY MAE PRESTON"
    assert events[0]["context_chars"] > 0


@pytest.mark.unit
def test_the_agent_exposes_the_prompt_version_that_produced_its_answers():
    """B.7 stamps `prompt_version` on the artifact, and the artifact is what
    `dev/evaluate.py` grades months later. Deriving it from the agent — rather than
    passing a string in beside it — is what stops the two from disagreeing."""

    assert ClaudeAgent2(ScriptedClient([])).prompt_version == f"{AGENT2_PROMPT_VERSION}+fs0"
    assert (
        ClaudeAgent2(ScriptedClient([]), patterns=PATTERNS).prompt_version
        == f"{AGENT2_PROMPT_VERSION}+fs2"
    )


# --- 6.3 The mode switch -------------------------------------------------------------


@pytest.mark.unit
def test_mock_mode_still_returns_the_mock_pair():
    """P6 must not disturb it: `MockAgent2` passing is what makes an L2 failure an
    orchestration bug by construction."""

    agent1, agent2 = agents_for_mode("mock", answer_key=load_key("case_01_happy_path"))

    assert isinstance(agent1, MockAgent1) and isinstance(agent2, MockAgent2)


@pytest.mark.unit
def test_live_mode_returns_two_real_agents():
    """The half-live trap the previous version of this test guarded against is now
    closed by construction rather than by refusal: both halves are real."""

    client = ScriptedClient([])

    agent1, agent2 = agents_for_mode("live", client=client)

    assert isinstance(agent1, ClaudeAgent1) and isinstance(agent1, Agent1)
    assert isinstance(agent2, ClaudeAgent2) and isinstance(agent2, Agent2)


@pytest.mark.unit
def test_live_mode_records_when_it_is_given_a_case_to_file_the_recording_under(tmp_path):
    """Recordings are the deliverable that seeds tier L3, and a live run that forgot to
    record spent real tokens for nothing."""

    client = ScriptedClient([tool_reply("emit_classification", valid_classification())])

    _, agent2 = agents_for_mode(
        "live", client=client, case_id="case_06_correction", recordings_dir=tmp_path
    )
    agent2.classify(preston(), load_document("case_06_correction"))

    assert (tmp_path / "case_06_correction" / "agent2" / "000.json").exists()


@pytest.mark.unit
def test_replay_mode_needs_to_be_told_which_case_it_is_replaying():
    """A replay client with no directory serves nothing; failing at the switch names the
    mistake, while failing at the first call would look like an exhausted recording."""

    with pytest.raises(ValueError) as excinfo:
        agents_for_mode("replay")
    assert "case_id" in str(excinfo.value)


@pytest.mark.unit
def test_replay_mode_returns_the_real_agents_pointed_at_the_recordings(tmp_path):
    """`ReplayAgent1`/`ReplayAgent2` are not new classes (B.8): they are the Claude
    agents with a `ReplayClient` behind them, which is what makes replay a test of the
    shipped code rather than of a parallel implementation."""

    recording = tmp_path / "case_06_correction" / "agent2"
    recording.mkdir(parents=True)
    (recording / "000.json").write_text("{}", encoding="utf-8")

    agent1, agent2 = agents_for_mode(
        "replay", case_id="case_06_correction", recordings_dir=tmp_path
    )

    assert isinstance(agent1, ClaudeAgent1) and isinstance(agent2, ClaudeAgent2)


@pytest.mark.unit
def test_an_unknown_mode_is_still_rejected():
    with pytest.raises(ValueError):
        agents_for_mode("turbo")


# --- Through the pipeline ------------------------------------------------------------


@pytest.mark.mock
def test_the_pipeline_runs_end_to_end_on_a_scripted_claude_agent2():
    """P6.3's swap, without a model: the orchestrator was green from Part I, so pointing
    it at `ClaudeAgent2` should change *what* is decided and nothing about how the run
    behaves. Any divergence isolates to the model — which is the entire point of having
    built it in this order."""

    from core.pipeline import process

    key = load_key("case_02_reproducibility")
    document = load_document("case_02_reproducibility")
    agent1 = MockAgent1(key)
    client = ScriptedClient(
        [
            tool_reply(
                "emit_classification",
                valid_classification(
                    entity="PETER PAUL GUALTIERI",
                    detected_roles=["defendant"],
                    gender="male",
                    structure={"first_names": 2, "surnames": 1, "married_surname": False},
                    title="Mr.",
                    variants=["Mr. Gualtieri"],
                ),
            )
        ]
    )
    agent2 = ClaudeAgent2(client)

    artifact = process(
        document,
        case_id="case_02_reproducibility",
        agent1=agent1,
        agent2=agent2,
        mode="live",
        model=MODEL_ITERATE,
        prompt_version=agent2.prompt_version,
    )

    entity = artifact["entities"][0]
    assert entity["detected_roles"] == ["defendant"]
    assert entity["substituted"] is True
    assert "GUALTIERI" not in artifact["final_document"]
    assert artifact["prompt_version"] == f"{AGENT2_PROMPT_VERSION}+fs0"
