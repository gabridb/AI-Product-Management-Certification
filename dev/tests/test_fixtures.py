"""Tier L0: every dev/fixtures/*.json validates against B.7 (results
artifact / review state / UI fixture — one shape, three uses, plan v1.5)."""

from pathlib import Path

import pytest

from core.schemas import PRECEDENCE, role_verdict, validate_results_artifact

pytestmark = pytest.mark.unit

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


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
