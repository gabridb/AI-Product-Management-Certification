"""Tier L0: every dev/cases/*/answer_key.json validates against B.6 (+ the
plan's expected_behavior and case_07 'document' extensions). Structural
validity is independent of the _signed_off flag (see CLAUDE.md's
answer-key-authorship convention) — a draft can be well-formed."""

from pathlib import Path

import pytest

from core.schemas import validate_answer_key

pytestmark = pytest.mark.unit

CASES_DIR = Path(__file__).resolve().parent.parent / "cases"


def test_answer_key_is_valid(all_cases):
    errors = validate_answer_key(all_cases["answer_key"])
    assert errors == [], f"{all_cases['case_id']}: {errors}"


def test_answer_key_doc_id_matches_directory(all_cases):
    assert all_cases["answer_key"]["doc_id"] == all_cases["case_id"]


def test_seven_cases_present():
    case_ids = sorted(p.name for p in CASES_DIR.iterdir() if p.is_dir())
    assert case_ids == [
        "case_01_happy_path",
        "case_02_reproducibility",
        "case_03_boundary_self_represented",
        "case_04_boundary_signature",
        "case_05_escalation",
        "case_06_correction",
        "case_07_learning_pair",
    ]


def test_learning_pair_has_two_documents(case):
    loaded = case("case_07_learning_pair")
    assert set(loaded["documents"]) == {"a", "b"}


def test_single_document_cases_have_one_document(case):
    for case_id in [
        "case_01_happy_path",
        "case_02_reproducibility",
        "case_03_boundary_self_represented",
        "case_04_boundary_signature",
        "case_05_escalation",
        "case_06_correction",
    ]:
        loaded = case(case_id)
        assert set(loaded["documents"]) == {"default"}, case_id
