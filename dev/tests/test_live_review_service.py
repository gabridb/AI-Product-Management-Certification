"""Tests for `LiveReviewService` — Phase 7's UI-side live path.

`service_for_mode("live")` used to raise `NotImplementedError` naming this phase
(review.py, P6). This is what replaces that: real `ClaudeAgent1`/`ClaudeAgent2` (no
answer key anywhere in the path) over a document from `dev/cases/`, with a state
computed once and persisted before the clerk ever looks at it (PROGRESS's "Next step").

Written before the implementation, per CLAUDE.md's test-first rule. All L1 (`unit`),
no key, no network: every test drives the service through `ScriptedClient`, the same
discipline `test_claude_agent1.py`/`test_claude_agent2.py` use — what is under test is
the service's wiring and its caching/staleness rules, not a real model's judgment.

The property this file exists to pin, and the reason it needs its own suite rather
than reusing `test_learning.py`'s mock-mode cycle test: **a document processed live is
expensive to recompute, so it must be computed once and cached — except when a
correction on a *different* document has just taught Agent 2 a pattern it never saw,
in which case the cache must give way, unless a clerk has already acted on this exact
document, in which case it must never be silently overwritten.** All three rules
matter for the same reason — P7's demo depends on document B seeing what document A
just taught it, without either document ever being reprocessed for free or having a
clerk's own correction quietly undone.
"""

import json

import pytest
from conftest import ScriptedClient, tool_reply, valid_classification

import review
from core.learning import load_patterns

pytestmark = pytest.mark.unit


def names_payload(canonical: str, *variants: str) -> dict:
    return {"entities": [{"canonical_name": canonical, "variants": list(variants)}]}


def emit(canonical: str, role: str, *, gender: str = "male", confidence: str = "high") -> object:
    return tool_reply(
        "emit_classification",
        valid_classification(
            entity=canonical,
            detected_roles=[role],
            gender=gender,
            structure={"first_names": 1, "surnames": 1, "married_surname": False},
            title=None,
            variants=[],
            justification="scripted",
            confidence=confidence,
        ),
    )


def make_case(cases_dir, case_id: str, document: str) -> None:
    case_dir = cases_dir / case_id
    case_dir.mkdir(parents=True)
    (case_dir / "document.txt").write_text(document, encoding="utf-8")


DOCUMENT_A = (
    "IN THE SUPERIOR COURT\nCASE NO. 24-0001\n\n"
    "The parties appeared for hearing on the motion to reconsider.\n\n"
    "TOM HARLOW was asked to confirm the sequence of events and stated that his "
    "recollection was consistent with the record before the court.\n\n"
    "SO ORDERED.\n\nTOM HARLOW\n"
)

DOCUMENT_B = (
    "IN THE SUPERIOR COURT\nCASE NO. 24-0002\n\n"
    "The parties appeared for hearing on the motion to reconsider.\n\n"
    "JANE JASPER was asked to confirm the sequence of events and stated that her "
    "recollection was consistent with the record before the court.\n\n"
    "SO ORDERED.\n\nJANE JASPER\n"
)


def entity_role(state: dict, canonical: str) -> list[str]:
    return next(e for e in state["entities"] if e["entity"] == canonical)["detected_roles"]


def build_service(cases_dir, tmp_path, tmp_learning, client, **kwargs):
    return review.LiveReviewService(
        cases_dir=cases_dir,
        state_dir=tmp_path / "state",
        learning_path=tmp_learning,
        client=client,
        **kwargs,
    )


# --- Construction never needs a key ---------------------------------------------------


def test_construction_does_not_require_a_key_or_touch_the_network(tmp_path, tmp_learning, monkeypatch):
    """Building the service happens at Flask startup (app.py's create_app); the key
    is only needed once a case is actually processed, not to stand the service up."""

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    review.LiveReviewService(
        cases_dir=tmp_path / "cases", state_dir=tmp_path / "state", learning_path=tmp_learning,
    )


@pytest.mark.unit
def test_client_instance_builds_through_build_client_for(tmp_path, tmp_learning, monkeypatch):
    """The client is only built (and only on first use — see this method's own
    docstring) through `build_client_for(self._model)`, so a service constructed
    for a non-`anthropic/*` model gets `OpenRouterChatClient` rather than always
    reaching for the Anthropic SDK (2026-07-31)."""

    import ai.agent as agent_module

    calls = []

    def fake_build_client_for(model, api_key=None):
        calls.append(model)
        return object()

    monkeypatch.setattr(agent_module, "build_client_for", fake_build_client_for)
    service = review.LiveReviewService(
        cases_dir=tmp_path / "cases", state_dir=tmp_path / "state", learning_path=tmp_learning,
        model="qwen/qwen3.7-flash",
    )
    service._client_instance()
    assert calls == ["qwen/qwen3.7-flash"]


# --- One document, computed once and persisted before the caller sees it -------------


def test_the_live_pipeline_runs_and_the_state_is_written_before_returning(tmp_path, tmp_learning):
    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)
    client = ScriptedClient([tool_reply("report_names", names_payload("TOM HARLOW")), emit("TOM HARLOW", "witness")])
    service = build_service(cases_dir, tmp_path, tmp_learning, client)

    state = service.load("case_a")

    assert state["mode"] == "live"
    assert entity_role(state, "TOM HARLOW") == ["witness"]
    persisted = json.loads((tmp_path / "state" / "case_a.json").read_text(encoding="utf-8"))
    assert persisted == state
    assert client.call_count == 2


def test_a_second_load_never_calls_the_model_again(tmp_path, tmp_learning):
    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)
    client = ScriptedClient([tool_reply("report_names", names_payload("TOM HARLOW")), emit("TOM HARLOW", "witness")])
    service = build_service(cases_dir, tmp_path, tmp_learning, client)

    service.load("case_a")
    service.load("case_a")
    service.load("case_a")

    assert client.call_count == 2, "a cached case must never spend a second real call"


def test_no_answer_key_is_ever_read_to_build_the_agents(tmp_path, tmp_learning):
    """The defining property of live mode (review.py's module docstring): unlike
    MockPipelineReviewService, an answer_key.json next to the document must play no
    role in what gets classified — there may not even be one."""

    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)
    assert not (cases_dir / "case_a" / "answer_key.json").exists()
    client = ScriptedClient([tool_reply("report_names", names_payload("TOM HARLOW")), emit("TOM HARLOW", "witness")])
    service = build_service(cases_dir, tmp_path, tmp_learning, client)

    state = service.load("case_a")
    assert entity_role(state, "TOM HARLOW") == ["witness"]


def test_recording_is_off_by_default(tmp_path, tmp_learning):
    """Corpus recordings under dev/recordings/<case_id>/ feed the L3 replay suite; the
    UI-driven live path must never write into that same directory by default, or a
    clerk clicking around in a demo silently corrupts the committed replay fixtures."""

    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)
    recordings_dir = tmp_path / "recordings"
    client = ScriptedClient([tool_reply("report_names", names_payload("TOM HARLOW")), emit("TOM HARLOW", "witness")])
    service = build_service(cases_dir, tmp_path, tmp_learning, client, recordings_dir=recordings_dir)

    service.load("case_a")

    assert not recordings_dir.exists() or not list(recordings_dir.rglob("*.json"))


# --- The learning cycle, mechanically (P7's exit criterion) --------------------------


def test_a_correction_teaches_a_pattern_that_a_later_load_of_another_case_picks_up(
    tmp_path, tmp_learning
):
    """The mechanics of P7's exit criterion, proven with scripted responses rather
    than a real model: document A is misclassified, the clerk corrects it, a pattern
    is generated and persisted, and the *next* time a different, still-untouched
    document is loaded, the cache is invalidated and a fresh live run happens —
    because it was classified with fewer learned patterns than now exist. Whether a
    real model's classification actually changes is Gabriel's live/manual check
    (PROGRESS: "P7's exit is case 7 end to end through the browser"); this file
    proves the wiring that check depends on.
    """

    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)
    make_case(cases_dir, "case_b", DOCUMENT_B)

    client = ScriptedClient(
        [
            tool_reply("report_names", names_payload("TOM HARLOW")),
            emit("TOM HARLOW", "witness"),
            tool_reply("report_names", names_payload("JANE JASPER")),
            emit("JANE JASPER", "witness", gender="female"),
            tool_reply("generate_pattern", {"pattern_text": "A bare name standing alone before the closing formula is the signing official, not a witness."}),
            tool_reply("report_names", names_payload("JANE JASPER")),
            emit("JANE JASPER", "judge", gender="female"),
        ]
    )
    service = build_service(cases_dir, tmp_path, tmp_learning, client)

    state_a = service.load("case_a")
    assert entity_role(state_a, "TOM HARLOW") == ["witness"]

    state_b_before = service.load("case_b")
    assert entity_role(state_b_before, "JANE JASPER") == ["witness"]
    assert client.call_count == 4

    corrected_a = service.correct_role("case_a", "TOM HARLOW", "judge")
    assert entity_role(corrected_a, "TOM HARLOW") == ["judge"]
    patterns = load_patterns(tmp_learning)
    assert len(patterns) == 1
    assert client.call_count == 5, "the pattern generator's single call, and nothing else"

    state_b_after = service.load("case_b")
    assert entity_role(state_b_after, "JANE JASPER") == ["judge"]
    assert state_b_after["prompt_version"] != state_b_before["prompt_version"]
    assert client.call_count == 7, "case_b was reprocessed live, from scratch"


def test_a_case_the_clerk_already_corrected_is_never_silently_reprocessed(tmp_path, tmp_learning):
    """The inverse of the previous test, and the property that keeps it safe: once a
    human has acted on a document, no later pattern — including the very one this
    correction just taught — may cause it to be quietly re-run and overwritten."""

    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)

    client = ScriptedClient(
        [
            tool_reply("report_names", names_payload("TOM HARLOW")),
            emit("TOM HARLOW", "witness"),
            tool_reply(
                "generate_pattern",
                {"pattern_text": "A bare name standing alone before the closing formula is the signing official."},
            ),
        ]
    )
    service = build_service(cases_dir, tmp_path, tmp_learning, client)

    service.load("case_a")
    corrected = service.correct_role("case_a", "TOM HARLOW", "judge")
    assert client.call_count == 3

    reread = service.load("case_a")
    assert entity_role(reread, "TOM HARLOW") == ["judge"]
    assert reread == corrected
    assert client.call_count == 3, "the clerk's correction must never be undone by a cache check"


def test_an_approved_case_is_never_silently_reprocessed(tmp_path, tmp_learning):
    """Same guarantee, for the other terminal state: a case can be approved with no
    correction at all (document B, after learning, just gets a clerk's sign-off), and
    that must be just as durable as a correction."""

    cases_dir = tmp_path / "cases"
    make_case(cases_dir, "case_a", DOCUMENT_A)
    client = ScriptedClient([tool_reply("report_names", names_payload("TOM HARLOW")), emit("TOM HARLOW", "witness")])
    service = build_service(cases_dir, tmp_path, tmp_learning, client)

    service.load("case_a")
    service.approve("case_a", "clerk.demo")

    # A pattern lands in learning.json from *outside* this service (e.g. a different
    # case's correction) — nothing this test does directly, so simulate it the way
    # register_correction would: append one by hand.
    tmp_learning.write_text(
        json.dumps(
            [{"pattern_id": "p001", "wrong_role": "witness", "correct_role": "judge",
              "pattern_text": "x", "created_at": "2026-07-30T00:00:00Z"}]
        ),
        encoding="utf-8",
    )

    reread = service.load("case_a")
    assert reread["status"] == "approved"
    assert entity_role(reread, "TOM HARLOW") == ["witness"], "approval froze the classification too"
    assert client.call_count == 2, "an approved case must never be reprocessed"


# --- service_for_mode ------------------------------------------------------------------


def test_service_for_mode_live_returns_a_live_review_service(tmp_path, tmp_learning, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    service = review.service_for_mode(
        "live", cases_dir=tmp_path / "cases", state_dir=tmp_path / "state", learning_path=tmp_learning,
    )
    assert isinstance(service, review.LiveReviewService)


def test_service_for_mode_replay_still_names_the_gap():
    """Replay is dev/evaluate.py's reproducibility check (§T.1's L3 tier), not
    something the clerk-facing UI drives — still not built, and still says so."""

    with pytest.raises(NotImplementedError):
        review.service_for_mode("replay")
