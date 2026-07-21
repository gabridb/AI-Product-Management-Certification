"""Tier L0: every dev/fixtures/*.json validates against B.7 (results
artifact / review state / UI fixture — one shape, three uses, plan v1.5)."""

from pathlib import Path

import pytest

from core.schemas import validate_results_artifact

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
