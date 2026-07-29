"""Tier L3 — `ClaudeAgent1` replayed against the committed recordings (§T.1/§T.2).

This is the tier that was defined in P4.3 and had nothing to run against until P5's
first live runs on 2026-07-29. Every test here serves a real Anthropic response
recorded from `anthropic/claude-haiku-4.5` through OpenRouter, from
`dev/recordings/<case_id>/agent1/`. **No key, no network, no tokens** — marker
`replay`, so it runs on every ordinary `pytest`.

What it is actually guarding is drift, and it guards it two ways at once:

* `ReplayClient` verifies a **request hash** before serving. So if the system prompt,
  the `report_names` tool schema, or a case document changes, these tests fail with a
  hash mismatch rather than quietly grading yesterday's answer against today's code.
  That is the point of the hash, and it means a red test here is a prompt-review
  prompt, not a flake — re-record deliberately (`python dev/run_agent1.py --cases all`)
  once the change is intended.
* The assertions are the same ones `dev/run_agent1.py` grades live, so the leak that
  the first live run exposed (a must-anonymize entity found under a title-bearing
  canonical, with its 8 short-form mentions never reported) cannot come back unnoticed.

These recordings are committed on purpose. They are the only artifacts in the repo
produced by a model rather than by code or by Gabriel.
"""

import json
from pathlib import Path

import pytest

from ai.agent import RECORDINGS_DIR, ClaudeAgent1, ReplayClient
from core.registry import CostTrace, normalize

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES_DIR = REPO_ROOT / "dev" / "cases"


def corpus() -> list[tuple[str, str, dict, str | None]]:
    """(case_id, document, answer_key, document_tag) for each recorded document."""

    items = []
    for case_dir in sorted(p for p in CASES_DIR.iterdir() if p.is_dir()):
        key = json.loads((case_dir / "answer_key.json").read_text(encoding="utf-8"))
        if (case_dir / "document.txt").exists():
            items.append(
                (case_dir.name, (case_dir / "document.txt").read_text(encoding="utf-8"), key, None)
            )
        else:
            for tag in ("a", "b"):
                items.append(
                    (
                        f"{case_dir.name}_{tag}",
                        (case_dir / f"document_{tag}.txt").read_text(encoding="utf-8"),
                        key,
                        tag,
                    )
                )
    return items


CORPUS = corpus()
RECORDED = [item for item in CORPUS if (RECORDINGS_DIR / item[0] / "agent1").exists()]


def replay(case_id: str, document: str) -> tuple[dict, CostTrace]:
    cost = CostTrace()
    client = ReplayClient(RECORDINGS_DIR / case_id, agent="agent1")
    return ClaudeAgent1(client, cost_trace=cost).report_names(document), cost


def declared(key: dict, tag: str | None) -> list[dict]:
    entities = key.get("entities") or []
    return entities if tag is None else [e for e in entities if e.get("document") == tag]


def reachable_forms(payload: dict) -> set[str]:
    """Every normalized surface form the payload can match, canonical or variant.

    Variants count because B.1's dedup folds a detected name equal to an existing
    canonical *or* variant — so an entity reported under a short form is still found.
    """

    forms = {normalize(item["canonical_name"]) for item in payload["entities"]}
    forms |= {normalize(v) for item in payload["entities"] for v in item["variants"]}
    return forms


@pytest.mark.replay
def test_every_case_has_a_committed_recording():
    """P5's deliverable. If this fails, someone added a case document without
    recording it, and the rest of this file silently stops covering it."""

    assert [item[0] for item in RECORDED] == [item[0] for item in CORPUS]


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=[i[0] for i in RECORDED])
def test_agent1_finds_every_entity_the_key_declares(case_id, document, key, tag):
    payload, _ = replay(case_id, document)
    reachable = reachable_forms(payload)
    missed = [e["canonical"] for e in declared(key, tag) if normalize(e["canonical"]) not in reachable]
    assert not missed, f"{case_id}: declared but not detected — {missed}"


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=[i[0] for i in RECORDED])
def test_every_surface_form_of_a_must_anonymize_entity_is_reported(case_id, document, key, tag):
    """The regression test for the leak the first live run found.

    Locating a person is not the same as locating every way the document writes them.
    Prompt a1.0 reported "Officer MARCUS KOWALSKI" with no variants: the witness was
    found, and eight of his nine mentions were invisible to the replacement engine.
    Graded only for must-anonymize entities — a preserved name losing a variant costs
    nothing, but a substituted one losing a variant is a real name in a published file.
    """

    payload, _ = replay(case_id, document)
    reachable = reachable_forms(payload)
    unreached = [
        f"{e['canonical']} :: {form!r}"
        for e in declared(key, tag)
        if e.get("verdict") == "must-anonymize"
        for form in [e["canonical"], *(e.get("variants") or [])]
        if normalize(form) not in reachable
    ]
    assert not unreached, f"{case_id}: must-anonymize forms never reported — {unreached}"


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=[i[0] for i in RECORDED])
def test_every_reported_entity_is_locatable_in_its_document(case_id, document, key, tag):
    """No entity survives `ClaudeAgent1` without positions — an unlocatable name would
    become a review card pinned to nothing and would burn a substitute on someone who
    was never in the case."""

    payload, _ = replay(case_id, document)
    for item in payload["entities"]:
        assert item["positions"], f"{case_id}: {item['canonical_name']!r} has no positions"
        for position in item["positions"]:
            assert any(
                document.startswith(form, position)
                for form in [item["canonical_name"], *item["variants"]]
            ), f"{case_id}: position {position} does not start a reported form"


@pytest.mark.replay
def test_replay_is_free_but_still_reports_what_the_call_cost():
    """`call_with_cost` runs on the replayed path too (B.11 has no unwrapped path), so
    a recorded run keeps its real price — which is what makes the recordings usable as
    a cost baseline without spending anything to read it."""

    _, cost = replay(*CORPUS[0][:2])
    assert len(cost.as_list()) == 1
    assert cost.total_cost_usd() > 0
    assert cost.as_list()[0]["agent"] == "agent1"


@pytest.mark.replay
def test_the_recording_is_served_against_the_request_that_produced_it():
    """The hash guard, asserted to bite. Changing the document changes the request, and
    a response recorded for a different request reproduces nothing — so replay must
    refuse rather than grade the old answer against new input."""

    from ai.agent import ReplayHashMismatch

    case_id, document, _, _ = CORPUS[0]
    with pytest.raises(ReplayHashMismatch):
        client = ReplayClient(RECORDINGS_DIR / case_id, agent="agent1")
        ClaudeAgent1(client, cost_trace=CostTrace()).report_names(document + "\nAn added line.\n")
