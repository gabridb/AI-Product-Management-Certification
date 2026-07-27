"""Tier L0: every dev/fixtures/*.json validates against B.7 (results
artifact / review state / UI fixture — one shape, three uses, plan v1.5).

The negative-validator block at the bottom was added 2026-07-27 after a code
review found validate_results_artifact checking only three of an entity's
sixteen fields: an entity with detected_roles=["not_a_role"], entity=None,
gender="purple", confidence="maybe", escalated="yes", substitute=123 and
positions pointing past the end of final_document validated clean. B.6's
side was hardened on 2026-07-27; this is the same hole on the B.7 side, and
B.7 is the shape Part II's real pipeline output gets checked against.
"""

import copy
from pathlib import Path

import pytest

from core.schemas import PRECEDENCE, role_verdict, validate_results_artifact

pytestmark = pytest.mark.unit

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def _valid_artifact() -> dict:
    """A minimal artifact that validates clean, for negative tests to break."""

    return {
        "run_id": "test", "case_id": "test", "mode": "fixture",
        "model": None, "prompt_version": None, "commit": "c",
        "timestamp": "2026-07-27T00:00:00Z", "status": "in_review",
        "final_document": "STATE v. Richard Bradford. Richard Bradford appeared.",
        "entities": [{
            "entity": "MICHAEL REYES",
            "detected_roles": ["defendant"],
            "gender": "male",
            "structure": {"first_names": 1, "surnames": 1, "married_surname": False},
            "title": None,
            "variants": [],
            "justification": "Named as the defendant.",
            "confidence": "high",
            "tool_calls": [],
            "turns": 1,
            "escalated": False,
            "escalation": None,
            "positions": [9],
            "substitute": "Richard Bradford",
            "substituted": True,
            "clerk_action": None,
        }],
        "escalations": [],
        "tokens": {"agent1": 0, "agent2_by_entity": {}, "total": 0},
        "context_chars_per_call": [],
        "approved_by": None, "approved_at": None,
    }


def test_fixture_is_valid(all_ui_fixtures):
    errors = validate_results_artifact(all_ui_fixtures)
    assert errors == [], errors


def test_fixture_mode_is_fixture(all_ui_fixtures):
    assert all_ui_fixtures["mode"] == "fixture"


def test_fifteen_fixtures_present():
    names = sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))
    assert len(names) == 15, names


def test_generated_fixtures_cover_all_documents():
    generated = {
        "case_01_happy_path", "case_02_reproducibility", "case_03_boundary_self_represented",
        "case_04_boundary_signature", "case_05_escalation", "case_06_correction",
        "case_07_learning_pair_a", "case_07_learning_pair_b",
    }
    names = {p.stem for p in FIXTURES_DIR.glob("*.json")}
    assert generated <= names


def test_hand_authored_fixtures_cover_the_catalog_states():
    hand_authored = {
        "state_processing", "state_golden_mixed", "state_escalation_triad",
        "state_post_correction", "state_post_undo", "state_add_missed_entity",
        "state_publish_ready",
    }
    names = {p.stem for p in FIXTURES_DIR.glob("*.json")}
    assert hand_authored <= names


def test_escalation_triad_has_three_distinct_categories(ui_fixture):
    triad = ui_fixture("state_escalation_triad")
    categories = {esc["category"] for esc in triad["escalations"]}
    assert categories == {"low_confidence", "indeterminate_gender", "exhausted_list"}


def test_substitution_agrees_with_the_boundary(all_ui_fixtures):
    """The fixture-level twin of test_answer_keys.test_verdict_agrees_with_boundary,
    added 2026-07-27: a fixture that substitutes a below-BOUNDARY role (the
    expert_witness bug) is as wrong as a key that says to, and a green B.7
    schema check does not notice, since B.7 carries no `verdict` field.

    Escalated and clerk-pending entities are exempt: their role is by definition
    unresolved, so nothing has been decided to disagree with yet.
    """

    for entity in all_ui_fixtures["entities"]:
        roles = entity["detected_roles"]
        if entity["escalated"] or entity["clerk_action"] == "added" or not roles:
            continue
        # The dominant role governs — for these fixtures that is the only role.
        expected = role_verdict(min(roles, key=PRECEDENCE.index))
        assert entity["substituted"] is (expected == "must-anonymize"), (
            f"{all_ui_fixtures['case_id']}: {entity['entity']} has roles {roles} "
            f"({expected}) but substituted={entity['substituted']}"
        )


def test_substituted_entities_never_leave_the_real_name_behind(all_ui_fixtures):
    """A substituted entity's canonical name must not survive in final_document."""

    for entity in all_ui_fixtures["entities"]:
        if not entity["substituted"]:
            continue
        assert entity["entity"] not in all_ui_fixtures["final_document"], (
            f"{all_ui_fixtures['case_id']}: real name {entity['entity']!r} survives "
            f"in final_document despite being substituted"
        )


def test_escalation_lists_agree_with_the_entities(all_ui_fixtures):
    """B.7 carries escalations twice — once per entity, once in the root list that
    dev/evaluate.py (P3) and dev/runs.csv's autonomous_resolution read. They must
    describe the same set, or the artifact reports a resolved escalation as open."""

    root = sorted(
        (esc.get("entity"), esc.get("category")) for esc in all_ui_fixtures["escalations"]
    )
    per_entity = sorted(
        (entity["entity"], (entity.get("escalation") or {}).get("category"))
        for entity in all_ui_fixtures["entities"]
        if entity.get("escalated")
    )
    assert root == per_entity, (
        f"{all_ui_fixtures['case_id']}: root escalations {root} disagree with the "
        f"escalated entities {per_entity}"
    )


# ── Negative-validator block (2026-07-27) ───────────────────────────────────
#
# Each test breaks exactly one field of a clean artifact and asserts the
# validator notices. Together they pin the entity contract B.7 states as
# "...ClassificationResult fields..." (B.4) plus positions/substitute/
# substituted/clerk_action, which until now went entirely unchecked.


def test_the_reference_artifact_is_valid():
    """Guards the negative tests below from passing vacuously."""

    assert validate_results_artifact(_valid_artifact()) == []


@pytest.mark.parametrize(
    "field, bad_value, expected_fragment",
    [
        ("entity", None, "entity"),
        ("detected_roles", ["not_a_role"], "PRECEDENCE"),
        ("detected_roles", "defendant", "detected_roles"),
        ("gender", "purple", "gender"),
        ("confidence", "maybe", "confidence"),
        ("escalated", "yes", "escalated"),
        ("substitute", 123, "substitute"),
        ("variants", "not a list", "variants"),
        ("justification", 7, "justification"),
        ("tool_calls", [5], "tool_calls"),
        ("turns", "one", "turns"),
        ("title", 5, "title"),
        ("structure", {"first_names": -1, "surnames": 1, "married_surname": False}, "first_names"),
    ],
)
def test_validator_rejects_a_bad_entity_field(field, bad_value, expected_fragment):
    artifact = _valid_artifact()
    artifact["entities"][0][field] = bad_value
    errors = validate_results_artifact(artifact)
    assert any(expected_fragment in e for e in errors), (
        f"{field}={bad_value!r} was accepted; errors={errors}"
    )


def test_validator_rejects_a_missing_entity_field():
    artifact = _valid_artifact()
    del artifact["entities"][0]["gender"]
    assert any("gender" in e for e in validate_results_artifact(artifact))


def test_validator_rejects_positions_outside_the_document():
    """A position past the end of final_document renders an empty chip and makes
    'N uses' a lie; nothing else in the stack bounds-checks it."""

    artifact = _valid_artifact()
    artifact["entities"][0]["positions"] = [99999]
    assert any("positions" in e for e in validate_results_artifact(artifact))

    artifact = _valid_artifact()
    artifact["entities"][0]["positions"] = [-1]
    assert any("positions" in e for e in validate_results_artifact(artifact))


def test_validator_rejects_substituted_without_a_substitute():
    artifact = _valid_artifact()
    artifact["entities"][0]["substitute"] = None
    errors = validate_results_artifact(artifact)
    assert any("substitute" in e for e in errors), errors


def test_validator_rejects_an_escalated_entity_with_no_escalation_object():
    artifact = _valid_artifact()
    artifact["entities"][0]["escalated"] = True
    assert any("escalation" in e for e in validate_results_artifact(artifact))


def test_validator_rejects_an_escalation_object_on_an_unescalated_entity():
    artifact = _valid_artifact()
    artifact["entities"][0]["escalation"] = {"category": "low_confidence", "reason": "r"}
    assert any("escalation" in e for e in validate_results_artifact(artifact))


def test_validator_rejects_a_bad_escalation_category_on_the_entity():
    artifact = _valid_artifact()
    artifact["entities"][0]["escalated"] = True
    artifact["entities"][0]["escalation"] = {"category": "vibes", "reason": "r"}
    assert any("vibes" in e for e in validate_results_artifact(artifact))


def test_validator_rejects_root_escalations_disagreeing_with_the_entities():
    """The stale-escalation bug: correct_role cleared the entity's escalation but
    left the root list reporting it as open, and the validator said nothing."""

    artifact = _valid_artifact()
    artifact["escalations"] = [
        {"entity": "MICHAEL REYES", "category": "low_confidence", "reason": "r"}
    ]
    errors = validate_results_artifact(artifact)
    assert any("escalations" in e for e in errors), errors


def test_validator_still_accepts_a_clerk_added_entity():
    """add_entity's pending card has no role and no substitute yet — that shape is
    legal, and the hardened validator must not start rejecting it."""

    artifact = _valid_artifact()
    artifact["entities"].append({
        "entity": "Officer MARCUS KOWALSKI",
        "detected_roles": [],
        "gender": "not_applicable",
        "structure": {"first_names": 0, "surnames": 0, "married_surname": False},
        "title": None,
        "variants": [],
        "justification": "Clerk-added; pending classification.",
        "confidence": "low",
        "tool_calls": [],
        "turns": 0,
        "escalated": False,
        "escalation": None,
        "positions": [0],
        "substitute": None,
        "substituted": False,
        "clerk_action": "added",
    })
    assert validate_results_artifact(artifact) == []


def test_validator_does_not_mutate_its_input():
    artifact = _valid_artifact()
    before = copy.deepcopy(artifact)
    validate_results_artifact(artifact)
    assert artifact == before
