"""Tests for `ClaudePatternGenerator` — Phase 7, the third LLM touchpoint (PRD A.16).

Written before the implementation, per CLAUDE.md's test-first rule. All L1 (`unit`),
no key, no network: every test drives the generator through the `ScriptedClient`
fixture (§T.2), the same way `test_claude_agent1.py` tests the request Agent 1
*builds* rather than the model's judgment.

Two decisions this file pins, both from the PRD's own framing (A.16) and from P4.5's
`assert_pattern_clean` guard, which this class has to satisfy for real rather than
being clean by construction the way `StubPatternGenerator` is:

* **The call is handed only the paragraph and the two roles.** Never the
  real->substitute mapping, never the registry, never anything else the clerk's
  correction knows about — the request itself is the proof, so a test can read it
  straight off `client.requests[0]`.
* **The output still goes through `assert_pattern_clean`.** The paragraph handed to
  the generator can itself carry a real name — crossing the BOUNDARY un-substitutes an
  entity before `_learn_from_correction` runs (review.py) — so a leaking pattern is a
  live possibility, not a hypothetical the prompt alone rules out. The guard is what
  actually keeps it out; this file proves the two work together, not just each alone.
"""

import pytest
from conftest import ScriptedClient, text_reply, tool_reply

from ai.agent import GENERATE_PATTERN, MODEL_ITERATE, ClaudePatternGenerator, NoPatternGenerated
from core.learning import PatternLeak, assert_pattern_clean, register_correction
from core.registry import CostTrace, DocumentRegistry

PARAGRAPH = (
    "Ms. Preston was asked to confirm the sequence of events and stated that her "
    "recollection was consistent with the timeline given by prior witnesses."
)


def generator(*replies, **kwargs) -> tuple[ClaudePatternGenerator, ScriptedClient]:
    client = ScriptedClient(list(replies))
    return ClaudePatternGenerator(client, **kwargs), client


def pattern_reply(text: str, **kwargs):
    return tool_reply("generate_pattern", {"pattern_text": text}, **kwargs)


@pytest.fixture
def registry():
    registry = DocumentRegistry()
    registry.register(
        "DOROTHY MAE PRESTON",
        substitute="Eleanor Susan Winslow",
        role="judge",
        justification="signs the order",
        confidence="high",
        variants=["DOROTHY PRESTON", "Ms. Preston", "Preston"],
    )
    return registry


# --- The request the generator builds -------------------------------------------------


@pytest.mark.unit
def test_the_generate_pattern_tool_is_forced():
    g, client = generator(pattern_reply("A cue, described."))
    g.generate(PARAGRAPH, "witness", "judge")

    request = client.requests[0]
    assert request["tool_choice"] == {"type": "tool", "name": "generate_pattern"}
    assert [tool["name"] for tool in request["tools"]] == ["generate_pattern"]


@pytest.mark.unit
def test_the_tool_handed_to_the_model_is_the_shipped_contract():
    g, client = generator(pattern_reply("A cue, described."))
    g.generate(PARAGRAPH, "witness", "judge")
    assert client.requests[0]["tools"][0] is GENERATE_PATTERN


@pytest.mark.unit
def test_the_model_is_pinned_and_deterministic():
    g, client = generator(pattern_reply("A cue, described."))
    g.generate(PARAGRAPH, "witness", "judge")

    request = client.requests[0]
    assert request["model"] == MODEL_ITERATE
    assert request["temperature"] == 0, "§2 pins temperature 0 across every agent call"


@pytest.mark.unit
def test_only_the_paragraph_and_the_two_roles_are_sent():
    """A.16: the generator sees the paragraph and the roles, never the
    real->substitute mapping, never the registry, never anything else. The whole
    request is the proof — assert against what actually left this process."""

    g, client = generator(pattern_reply("A cue, described."))
    g.generate(PARAGRAPH, "witness", "judge")

    request = client.requests[0]
    sent = json_dumps_request(request)
    assert PARAGRAPH in sent
    assert "witness" in sent and "judge" in sent
    assert "Eleanor Susan Winslow" not in sent  # no substitute ever entered this call
    assert "DOROTHY" not in sent  # no canonical/registry data entered this call either


def json_dumps_request(request: dict) -> str:
    import json

    return json.dumps(request, default=str)


# --- What it does with the reply ------------------------------------------------------


@pytest.mark.unit
def test_returns_the_pattern_text():
    g, _ = generator(pattern_reply("A witness-introducing verb outranks a signature cue."))
    assert g.generate(PARAGRAPH, "witness", "judge") == (
        "A witness-introducing verb outranks a signature cue."
    )


@pytest.mark.unit
def test_free_text_instead_of_the_tool_raises():
    """Unreachable with a forced tool — raising rather than returning "" matters
    because an empty pattern would silently teach nothing while looking successful."""

    g, _ = generator(text_reply("Sure, here is a rule: ..."))
    with pytest.raises(NoPatternGenerated):
        g.generate(PARAGRAPH, "witness", "judge")


@pytest.mark.unit
def test_a_blank_pattern_text_raises():
    g, _ = generator(pattern_reply("   "))
    with pytest.raises(NoPatternGenerated):
        g.generate(PARAGRAPH, "witness", "judge")


@pytest.mark.unit
def test_exactly_one_call_per_correction():
    g, client = generator(pattern_reply("A cue, described."))
    g.generate(PARAGRAPH, "witness", "judge")
    assert client.call_count == 1


# --- Cost -------------------------------------------------------------------------


@pytest.mark.unit
def test_the_call_goes_through_call_with_cost():
    cost = CostTrace()
    g, _ = generator(pattern_reply("A cue, described.", tokens=(80, 15)), cost_trace=cost)
    g.generate(PARAGRAPH, "witness", "judge")

    events = cost.as_list()
    assert len(events) == 1
    assert events[0]["agent"] == "pattern_generator"
    assert events[0]["input_tokens"] == 80 and events[0]["output_tokens"] == 15
    assert events[0]["cost_usd"] > 0


# --- The guard still runs on real generator output (P4.5's floor, not a ceiling) ------


@pytest.mark.unit
def test_a_clean_generated_pattern_passes_the_guard(registry):
    g, _ = generator(
        pattern_reply(
            "A person introduced by a verb of testifying is a witness, not the "
            "official who signs the order."
        )
    )
    pattern = g.generate(PARAGRAPH, "witness", "judge")
    assert_pattern_clean(pattern, registry)  # must not raise


@pytest.mark.unit
def test_a_leaking_generated_pattern_is_refused_by_the_guard(registry):
    """The paragraph the generator sees can itself carry a real name (crossing the
    BOUNDARY un-substitutes an entity before this runs, review.py), so nothing about
    the prompt alone can be trusted to keep a leak out — only the guard can."""

    g, _ = generator(pattern_reply("Preston was misread as a witness instead of the judge."))
    pattern = g.generate(PARAGRAPH, "witness", "judge")
    with pytest.raises(PatternLeak):
        assert_pattern_clean(pattern, registry)


@pytest.mark.unit
def test_register_correction_drops_a_leaking_pattern_from_the_real_generator(tmp_learning, registry):
    """Same order as the stub's cycle (generate -> check -> write): a leak from the
    *real* generator must be caught exactly the same way, not treated as trusted
    because the source is a model rather than a stub."""

    from core.learning import load_patterns

    g, _ = generator(pattern_reply("Ms. Preston signs every order she presides over."))
    with pytest.raises(PatternLeak):
        register_correction(
            wrong_role="witness", correct_role="judge", paragraph=PARAGRAPH,
            generator=g, registry=registry, path=tmp_learning,
        )
    assert load_patterns(tmp_learning) == []
