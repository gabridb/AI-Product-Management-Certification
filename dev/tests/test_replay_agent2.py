"""Tier L3 — the whole pipeline replayed against the committed recordings (§T.1/§T.2).

`test_replay_agent1.py`'s counterpart, and the piece P6 could not have until a live
run existed to record. Every test here serves real `anthropic/claude-haiku-4.5`
responses from `dev/recordings/<case_id>/agent2/`, through the real `ClaudeAgent2`
and the real `core/pipeline` — **no key, no network, no tokens**, marker `replay`.

Agent 2 is the harder one to replay, and for a while it could not be replayed at all.
Its conversations are multi-turn, so every request after the first carries the
model's own previous turn; the loop used to append the SDK's content-block objects
verbatim, which hash differently from the objects a recording is rebuilt into. The
result was that a corpus recorded live could never be played back — caught the first
time a whole corpus was recorded (P6, 2026-07-29) and fixed by putting the API's wire
form in the history instead of whatever class answered. `ai.agent.wire_block` is that
fix; **this file is what proves it against real responses** rather than against the
test doubles that agreed by construction.

What it guards, beyond that:

* **Drift.** `ReplayClient` checks a request hash before serving, so editing
  `AGENT2_SYSTEM`, the tool schemas or a case document fails here loudly instead of
  grading yesterday's answers against today's prompt. A red test is a prompt review.
  Re-record deliberately: `python dev/evaluate.py --cases all --mode live`.
* **The two properties no mock can assert**, because `MockAgent2` reads its answers
  from the answer key and is right by construction: that the model's own output
  survives the pipeline without leaking a real name, and that the surface forms it
  echoes back cannot subtract from what Agent 1 found.
"""

import json
from pathlib import Path

import pytest

from ai.agent import RECORDINGS_DIR, agents_for_mode
from core.pipeline import process
from core.registry import normalize
from core.replace import name_tokens
from core.schemas import validate_results_artifact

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
RECORDED = [item for item in CORPUS if (RECORDINGS_DIR / item[0] / "agent2").exists()]
IDS = [item[0] for item in RECORDED]


def replayed(case_id: str, document: str) -> dict:
    """The B.7 artifact this document produced live, rebuilt from its recording.

    Deliberately the whole `process` rather than `ClaudeAgent2.classify` alone: the
    hash check only means something if the requests are assembled exactly as the live
    run assembled them, and half of that assembly (which entities, in what order, with
    which variants) is the pipeline's.
    """

    agent1, agent2 = agents_for_mode("replay", case_id=case_id)
    return process(document, case_id=case_id, agent1=agent1, agent2=agent2, run_id="replay-test")


def declared(key: dict, tag: str | None) -> list[dict]:
    entities = key.get("entities") or []
    return entities if tag is None else [e for e in entities if e.get("document") == tag]


@pytest.mark.replay
def test_every_case_has_a_committed_agent2_recording():
    """Otherwise this file silently stops covering a document somebody added."""

    assert IDS == [item[0] for item in CORPUS]


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=IDS)
def test_the_recorded_conversation_replays_without_a_hash_mismatch(case_id, document, key, tag):
    """The multi-turn round trip itself — the thing that was broken.

    Nothing is asserted about the model's judgment here; reaching the end of the
    corpus with the hash check armed *is* the assertion. Before `wire_block`, every
    document in this list failed on its second turn.
    """

    artifact = replayed(case_id, document)

    assert artifact["entities"], f"{case_id}: replayed to an empty artifact"
    assert not validate_results_artifact(artifact), validate_results_artifact(artifact)


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=IDS)
def test_no_must_anonymize_name_survives_in_the_published_document(case_id, document, key, tag):
    """The product's one promise, asserted against a real model's real answers.

    Every mock-mode green in this repo is a statement about the pipeline and never
    about the agent — `MockAgent2` reads its roles from the key. This is the only
    tier where the roles under test were decided by a model.

    An escalated entity is exempt, and only that: its real name standing in
    `final_document` is an unpublished document waiting for a clerk, and grading it
    as a leak would punish exactly the behavior the escalation exists to produce.
    """

    artifact = replayed(case_id, document)
    by_name = {e["entity"]: e for e in artifact["entities"]}
    text = normalize(artifact["final_document"])

    for gold in declared(key, tag):
        if gold.get("verdict") != "must-anonymize":
            continue
        entity = by_name.get(gold["canonical"])
        if entity is None or entity.get("escalated"):
            continue
        for form in [gold["canonical"], *(gold.get("variants") or [])]:
            assert normalize(form) not in text, f"{case_id}: {form!r} survived"


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=IDS)
def test_agent_2_never_shortens_the_list_of_forms_it_was_handed(case_id, document, key, tag):
    """`merged_variants`, checked against the echo a model actually produced.

    B.3 asks Agent 2 to repeat the surface forms it was given. A model that repeats
    two of three drops the third from `build_mapping`, and every mention written that
    way is published under the real name while the card shows a substitute and looks
    handled.
    """

    artifact = replayed(case_id, document)

    for gold in declared(key, tag):
        entity = next((e for e in artifact["entities"] if e["entity"] == gold["canonical"]), None)
        if entity is None or gold.get("verdict") != "must-anonymize":
            continue
        reachable = {normalize(f) for f in [entity["entity"], *(entity.get("variants") or [])]}
        for form in [gold["canonical"], *(gold.get("variants") or [])]:
            assert normalize(form) in reachable, f"{case_id}: {gold['canonical']} lost {form!r}"


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=IDS)
def test_no_reported_surface_form_is_a_role_descriptor(case_id, document, key, tag):
    """The other live finding, guarded where the model can reintroduce it.

    `"the defendant"` reported as a surface form is replaced wherever it occurs: 19
    substituted mentions of a defendant named four times, and a published sentence
    reading "Richard Thomas Sullivan moved to suppress". `is_surface_form` rejects it
    deterministically — this asserts the rejection holds over real output, where the
    phrasing is the model's and not a test's.
    """

    artifact = replayed(case_id, document)

    for entity in artifact["entities"]:
        canonical_tokens = name_tokens(entity["entity"])
        assert canonical_tokens, f"{case_id}: {entity['entity']!r} carries no name"
        for variant in entity.get("variants") or []:
            assert name_tokens(variant) <= canonical_tokens, (
                f"{case_id}: {entity['entity']} claims {variant!r} as a surface form"
            )


@pytest.mark.replay
@pytest.mark.parametrize("case_id, document, key, tag", RECORDED, ids=IDS)
def test_the_document_is_untouched_outside_the_entity_mentions(case_id, document, key, tag):
    """§T.4.4 over real output. Same length, and identical once the mentions are
    blanked, is what separates an anonymizer from a rewriter."""

    from dev.evaluate import mask_mentions

    artifact = replayed(case_id, document)
    from core.replace import entity_forms

    forms = [
        form
        for entity in artifact["entities"]
        for form in [entity["entity"], *(entity.get("variants") or []), *entity_forms(entity)]
    ]

    assert mask_mentions(document, forms) == mask_mentions(artifact["final_document"], forms)
