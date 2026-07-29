"""Tests for `ClaudeAgent1` — Phase 5, the first real model call in the system.

Written before the implementation, per CLAUDE.md's test-first rule. **All L1
(`unit`), no key, no network**: every test drives the agent through the
`ScriptedClient` fixture (§T.2), so what is under test is the request the agent
*builds* and what it does with the reply — not the model's judgment, which no test
can pin. The live runs that produce `dev/recordings/` are the phase's exit
criterion, not its unit tests.

Two decisions this file pins, both of them consequences of CLAUDE.md's separation of
judgment from structure:

* **The model is never asked for character offsets.** Locating a substring is
  `str.find`, not an interpretation of natural language, so `positions` are computed
  by `core/replace.find_entity_positions` over the document that was actually handed
  over. A model-reported offset would have to be validated against the document
  anyway, and `MockAgent1` has searched rather than stored since P3 for the same
  reason (a stored offset goes stale the moment a case document is edited).
* **A name that does not occur in the document is dropped.** The plan tells us not to
  mitigate Agent 1's misses with retries (P5) — but a *hallucinated* name is not a
  miss. Keeping it would put an entity with no positions into the pipeline: a review
  card pinned to nothing, and a substitute burned on a person who was never there.
"""

import pytest
from conftest import ScriptedClient, text_reply, tool_reply

from ai.agent import (
    MODEL_ITERATE,
    REPORT_NAMES,
    ClaudeAgent1,
    MissingCredentials,
    NoNamesReported,
    OPENROUTER_BASE_URL,
    build_client,
)
from core.registry import CostTrace

DOCUMENT = (
    "IN THE SUPERIOR COURT\n"
    "CASE NO. 2024-CR-0913\n\n"
    "STATE v. MICHAEL ANTHONY REYES\n\n"
    "Defendant MICHAEL ANTHONY REYES appeared with counsel. Mr. Reyes moved to "
    "suppress. Judge RENATA IBARRA presided over the hearing.\n"
)


def names_payload(*entities: dict) -> dict:
    """A `report_names` tool input, as the model would emit it (no positions)."""

    return {"entities": list(entities)}


def entity(canonical: str, *variants: str) -> dict:
    return {"canonical_name": canonical, "variants": list(variants)}


def agent(*replies, **kwargs) -> tuple[ClaudeAgent1, object]:
    client = ScriptedClient(list(replies))
    return ClaudeAgent1(client, **kwargs), client


# --- The request the agent builds ----------------------------------------------------


@pytest.mark.unit
def test_the_report_names_tool_is_forced():
    """Forcing the tool is what removes free-text JSON parsing from the system
    (plan P5). If `tool_choice` ever drifts back to `auto`, the agent could answer
    in prose and every downstream contract becomes a parsing problem again."""

    a, client = agent( tool_reply("report_names", names_payload(entity("MICHAEL ANTHONY REYES")))
    )
    a.report_names(DOCUMENT)

    request = client.requests[0]
    assert request["tool_choice"] == {"type": "tool", "name": "report_names"}
    assert [tool["name"] for tool in request["tools"]] == ["report_names"]


@pytest.mark.unit
def test_the_tool_handed_to_the_model_is_the_shipped_contract():
    """Asserted to *be* REPORT_NAMES, not to look like it — a copy would let the
    two drift, which is the bug §T.8 keeps finding in this repo."""

    a, client = agent(tool_reply("report_names", names_payload(entity("X"))))
    a.report_names(DOCUMENT)
    assert client.requests[0]["tools"][0] is REPORT_NAMES


@pytest.mark.unit
def test_the_model_is_not_asked_for_positions():
    """See the module docstring: offsets are arithmetic, not judgment. Asking for
    them spends tokens on numbers we would have to recompute to trust."""

    schema = REPORT_NAMES["input_schema"]["properties"]["entities"]["items"]
    assert "positions" not in schema["required"]
    assert set(schema["required"]) == {"canonical_name", "variants"}


@pytest.mark.unit
def test_the_whole_document_is_sent_and_the_model_is_pinned():
    """Agent 1 reads the *whole* document — the ±CONTEXT_CHARS window is Agent 2's
    constraint (§T.8), and a name in an unsent paragraph could never be found."""

    a, client = agent(tool_reply("report_names", names_payload(entity("X"))))
    a.report_names(DOCUMENT)

    request = client.requests[0]
    assert request["model"] == MODEL_ITERATE
    assert request["temperature"] == 0, "§2 pins temperature 0 for case 2's reproducibility"
    assert DOCUMENT in request["messages"][0]["content"]
    assert request["system"], "the prompt is what makes this an agent and not a regex"


# --- What it does with the reply -----------------------------------------------------


@pytest.mark.unit
def test_returns_a_b2_shaped_payload():
    a, _ = agent(
        tool_reply(
            "report_names",
            names_payload(
                entity("MICHAEL ANTHONY REYES", "Mr. Reyes"), entity("RENATA IBARRA")
            ),
        ),
    )
    payload = a.report_names(DOCUMENT)

    assert set(payload) == {"entities"}
    for item in payload["entities"]:
        assert set(item) == {"canonical_name", "variants", "positions"}
        assert item["positions"], "every reported entity must be locatable"


@pytest.mark.unit
def test_positions_are_computed_from_the_document_not_taken_from_the_model():
    """The load-bearing one. The scripted model reports offsets that are nonsense;
    the agent must ignore them and index the document it actually sent."""

    lying = {"canonical_name": "MICHAEL ANTHONY REYES", "variants": [], "positions": [9999, -4]}
    a, _ = agent(tool_reply("report_names", {"entities": [lying]}))
    reported = a.report_names(DOCUMENT)["entities"][0]["positions"]

    assert reported, "the name is in the document, so it must be located"
    assert 9999 not in reported and -4 not in reported
    for position in reported:
        assert DOCUMENT.startswith("MICHAEL ANTHONY REYES", position)


@pytest.mark.unit
def test_a_variant_gets_its_own_position():
    a, _ = agent(
        tool_reply(
            "report_names", names_payload(entity("MICHAEL ANTHONY REYES", "Mr. Reyes"))
        ),
    )
    item = a.report_names(DOCUMENT)["entities"][0]
    # Two occurrences of the canonical form (the caption and the body) plus one of the
    # short form: three physical mentions, three chips, one entity.
    assert len(item["positions"]) == 3
    assert [DOCUMENT.startswith("MICHAEL ANTHONY REYES", p) for p in item["positions"]] == [
        True, True, False,
    ]
    assert DOCUMENT.startswith("Mr. Reyes", item["positions"][2])


@pytest.mark.unit
def test_a_hallucinated_name_is_dropped():
    """A name nowhere in the document cannot be anonymized, cannot be shown as a
    chip, and would consume a substitute. Drop it rather than pass it on."""

    a, _ = agent(
        tool_reply(
            "report_names",
            names_payload(entity("MICHAEL ANTHONY REYES"), entity("SOMEBODY NEVER MENTIONED")),
        ),
    )
    reported = [item["canonical_name"] for item in a.report_names(DOCUMENT)["entities"]]
    assert reported == ["MICHAEL ANTHONY REYES"]


@pytest.mark.unit
def test_a_hallucinated_variant_is_dropped_but_the_entity_survives():
    a, _ = agent(
        tool_reply(
            "report_names",
            names_payload(entity("MICHAEL ANTHONY REYES", "Mr. Reyes", "Colonel Mustard")),
        ),
    )
    item = a.report_names(DOCUMENT)["entities"][0]
    assert item["variants"] == ["Mr. Reyes"]


@pytest.mark.unit
def test_a_role_descriptor_is_not_kept_as_a_variant():
    """P6's live finding, and the inverse of P5's: `"the defendant"` occurs in the
    document, so occurring is not the test.

    a1.1 fixed a leak by telling the model that short and title-bearing forms carry
    most of the mentions. On the first full corpus run it took that one step further
    and reported the role noun, which the engine then replaced everywhere: 19
    substituted mentions of a defendant the key names 4 times, and the published text
    reading "Richard Thomas Sullivan moved to suppress". Dropping a form risks a
    missed mention, which is why this is *not* prompt-only — but a form carrying none
    of the person's name could never have been located as that person to begin with,
    and the clerk's add-missed-entity flow is the designed way back.
    """

    a, _ = agent(
        tool_reply(
            "report_names",
            names_payload(entity("MICHAEL ANTHONY REYES", "Mr. Reyes", "the defendant")),
        ),
    )
    item = a.report_names(DOCUMENT)["entities"][0]

    assert "the defendant" in DOCUMENT.lower() or "Defendant" in DOCUMENT
    assert item["variants"] == ["Mr. Reyes"]


@pytest.mark.unit
def test_a_canonical_that_is_only_a_role_descriptor_is_not_an_entity():
    """It would otherwise take a substitute and rewrite every sentence naming the role."""

    a, _ = agent(tool_reply("report_names", names_payload(entity("Defendant"), entity("Mr. Reyes"))))
    reported = [item["canonical_name"] for item in a.report_names(DOCUMENT)["entities"]]

    assert reported == ["Mr. Reyes"]


@pytest.mark.unit
def test_blank_and_whitespace_names_are_ignored():
    a, _ = agent(
        tool_reply(
            "report_names",
            names_payload(entity(""), entity("   "), entity("  RENATA IBARRA  ")),
        ),
    )
    reported = [item["canonical_name"] for item in a.report_names(DOCUMENT)["entities"]]
    assert reported == ["RENATA IBARRA"], "surface forms are stripped, empties dropped"


@pytest.mark.unit
def test_free_text_instead_of_the_tool_raises():
    """Should be unreachable with a forced tool — which is exactly why it must raise
    rather than return an empty payload. An empty payload is indistinguishable from
    'this document contains no names', and would publish it unredacted."""

    a, _ = agent(text_reply("Sure! Here are the names I found: ..."))
    with pytest.raises(NoNamesReported):
        a.report_names(DOCUMENT)


@pytest.mark.unit
def test_an_empty_entity_list_is_reported_not_raised():
    """A document with no names is a legitimate answer; only a *missing tool call* is
    the failure. Keeping these two apart is the whole point of the previous test."""

    a, _ = agent(tool_reply("report_names", {"entities": []}))
    assert a.report_names(DOCUMENT) == {"entities": []}


# --- Cost, tracing, and the one call ------------------------------------------------


@pytest.mark.unit
def test_the_call_goes_through_call_with_cost():
    """B.11: there is no unwrapped path to `messages.create`. P5 is the first real
    use of the wrapper, so this is where that stops being theoretical."""

    cost = CostTrace()
    a, _ = agent(
        tool_reply("report_names", names_payload(entity("X")), tokens=(1_000, 40)),
        cost_trace=cost,
    )
    a.report_names(DOCUMENT)

    events = cost.as_list()
    assert len(events) == 1
    assert events[0]["agent"] == "agent1"
    assert events[0]["input_tokens"] == 1_000 and events[0]["output_tokens"] == 40
    assert events[0]["cost_usd"] > 0, "a priced model must not report $0"


@pytest.mark.unit
def test_an_unpriced_model_raises_rather_than_reporting_zero():
    from ai.agent import UnknownModelPrice

    a, _ = agent(
        tool_reply("report_names", names_payload(entity("X"))),
        model="some/model-nobody-priced",
        cost_trace=CostTrace(),
    )
    with pytest.raises(UnknownModelPrice):
        a.report_names(DOCUMENT)


@pytest.mark.unit
def test_exactly_one_call_per_document():
    """P5 is one call. The plan is explicit that Agent 1's misses are *not* to be
    mitigated with retries — the clerk's 'add missed entity' flow covers them."""

    a, client = agent( tool_reply("report_names", names_payload(entity("X")))
    )
    a.report_names(DOCUMENT)
    assert client.call_count == 1


# --- Client construction (the OpenRouter seam) ---------------------------------------


@pytest.mark.unit
def test_build_client_points_at_openrouter_with_a_bearer_token(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    client = build_client()
    assert str(client.base_url).rstrip("/") == OPENROUTER_BASE_URL.rstrip("/")
    assert client.auth_headers == {"Authorization": "Bearer or-test-key"}


@pytest.mark.unit
def test_build_client_sends_one_auth_header_even_with_a_stray_anthropic_key(monkeypatch):
    """The documented OpenRouter footgun, pinned because the fix is counterintuitive.

    Sending both `Authorization` and `X-Api-Key` gets the request rejected. The SDK
    only does that if `api_key` is passed explicitly — so the safe construction is to
    pass `auth_token` and *nothing else*, which leaves a stray `ANTHROPIC_API_KEY` in
    the environment harmless. Verified against anthropic 0.117.0.
    """

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-a-stray-key-from-another-project")

    assert build_client().auth_headers == {"Authorization": "Bearer or-test-key"}


@pytest.mark.unit
def test_build_client_refuses_without_a_key(monkeypatch):
    """Named error, not a 401 forty seconds later on the first case."""

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(MissingCredentials) as excinfo:
        build_client()
    assert "OPENROUTER_API_KEY" in str(excinfo.value)


@pytest.mark.unit
def test_the_pinned_models_are_openrouter_ids():
    """OpenRouter namespaces and dots them: `anthropic/claude-haiku-4.5`, not
    `claude-haiku-4-5`. A first-party ID 404s there, and `price_of` would raise on
    the row it could not find — noisy, but only on the first live call."""

    from ai.agent import MODEL_EVAL, load_prices

    priced = load_prices()["models"]
    for model in (MODEL_ITERATE, MODEL_EVAL):
        assert model.startswith("anthropic/"), model
        assert model in priced, f"{model} has no row in dev/prices.json"
