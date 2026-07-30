"""Tier L0: every dev/cases/*/answer_key.json validates against B.6 (+ the
plan's expected_behavior and case_07 'document' extensions). Structural
validity is independent of the _signed_off flag (see CLAUDE.md's
answer-key-authorship convention) — a draft can be well-formed.

The consistency block at the bottom was added 2026-07-27 after a review of the
7 draft keys found errors that a fully green suite had not caught, because
until then these tests only checked JSON shape: an expert_witness marked
must-anonymize (contradicting the BOUNDARY), captioned parties missing from
four keys, and real case names token-identical to names.json substitutes. Each
test below closes one of those holes.
"""

import json
import re
from pathlib import Path

import pytest

from core.schemas import PRECEDENCE, role_verdict, validate_answer_key

pytestmark = pytest.mark.unit

CASES_DIR = Path(__file__).resolve().parent.parent / "cases"
NAMES_PATH = Path(__file__).resolve().parent.parent.parent / "names.json"

# Words that appear in ALL-CAPS in these documents as legal boilerplate — court
# names, section headings, disposition verbs. Anything else in ALL-CAPS is a
# name, and must therefore be covered by the answer key.
BOILERPLATE_WORDS = {
    "IN", "THE", "OF", "AND", "ON", "TO", "FOR", "NO", "RE", "SO", "V",
    "SUPERIOR", "CIRCUIT", "FAMILY", "DISTRICT", "COURT", "STATE", "CASE",
    "MEMORANDUM", "ORDER", "ORDERED", "MOTION", "SUPPRESS", "CONTINUE",
    "TRIAL", "RULING", "JUDGMENT", "SUMMARY", "FOLLOWING",
    "BACKGROUND", "FINDINGS", "FACT", "DISCUSSION", "CONCLUSION",
    "CONCLUSIONS", "LAW", "TESTIMONY", "EVIDENCE", "DAMAGES",
    "DENIED", "GRANTED", "PART", "WELFARE", "CHILD", "SHELTER", "CARE",
    "HEARING", "CERTIFICATE", "SERVICE", "NOTICE", "RIGHT", "APPEAL",
    "DISTRIBUTION",
}

# Honorific-led *title-case* mentions. The pre-2026-07-27 keys missed
# "Officer T. Kowalski" precisely because it was title case, not ALL CAPS —
# which is the gap this covers, so the trailing name must have a lowercase
# letter (ALL-CAPS mentions are the previous test's job, not this one's).
HONORIFIC_MENTION = re.compile(
    r"\b(?:Mr\.|Mrs\.|Ms\.|Dr\.|Judge|Officer)\s+(?:[A-Z]\.\s+)?[A-Z][a-z]+"
)

DOCKET_NUMBER = re.compile(r"\b\d+-[A-Z]{2}-\d+\b")


def _normalize(word: str) -> str:
    return word.strip(".,;:()").upper()


def _key_surface_forms(answer_key: dict, document_tag: str | None = None) -> set[str]:
    forms: set[str] = set()
    for entity in answer_key["entities"]:
        if document_tag is not None and entity.get("document") not in (None, document_tag):
            continue
        forms.add(entity["canonical"])
        forms.update(entity["variants"])
    return forms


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


# ── Consistency block (2026-07-27) ──────────────────────────────────────────


def test_verdict_agrees_with_boundary(all_cases):
    """The bug this closes: case_01 carried expert_witness -> must-anonymize.
    expert_witness IS the boundary marker, so it is preserved."""

    for entity in all_cases["answer_key"]["entities"]:
        expected = role_verdict(entity["role"])
        assert entity["verdict"] == expected, (
            f"{all_cases['case_id']}: {entity['canonical']} has role "
            f"'{entity['role']}' but verdict '{entity['verdict']}' (expected '{expected}')"
        )


def test_validator_rejects_a_boundary_mismatch(case):
    """Proves the check above bites rather than passing vacuously."""

    key = case("case_01_happy_path")["answer_key"]
    assert validate_answer_key(key) == []

    broken = json.loads(json.dumps(key))
    expert = next(e for e in broken["entities"] if e["role"] == "expert_witness")
    expert["verdict"] = "must-anonymize"
    errors = validate_answer_key(broken)
    assert any("BOUNDARY" in e for e in errors), errors


def test_every_surface_form_appears_in_its_document(all_cases):
    """A canonical or variant the document does not contain is unreachable:
    nothing would ever be substituted for it."""

    documents = all_cases["documents"]
    for entity in all_cases["answer_key"]["entities"]:
        tag = entity.get("document")
        text = documents[tag] if tag else documents["default"]
        for form in [entity["canonical"], *entity["variants"]]:
            assert form in text, (
                f"{all_cases['case_id']}: surface form {form!r} for "
                f"{entity['canonical']} does not appear in document {tag or 'default'}"
            )


def test_entities_are_ordered_by_first_mention(all_cases):
    """§2's pinned "answer-key entity ordering: ascending first mention position".

    Untested until P3, and violated by four of the seven keys — which mattered the
    moment `MockAgent1` started reporting the key's entities as if it had read them
    off the document: `declared_escalations` attributes escalation categories
    positionally, and the substitute assigner hands out names in the order entities
    arrive, so a key ordered by anything else silently changes both.
    """

    from core.replace import find_entity_positions

    documents = all_cases["documents"]
    by_document: dict[str, list[tuple[int, str]]] = {}
    for entity in all_cases["answer_key"]["entities"]:
        tag = entity.get("document") or "default"
        text = documents[tag]
        positions = find_entity_positions(text, [entity["canonical"], *entity["variants"]])
        assert positions, f"{entity['canonical']} is not in document {tag}"
        by_document.setdefault(tag, []).append((positions[0], entity["canonical"]))

    for tag, entries in by_document.items():
        assert entries == sorted(entries), (
            f"{all_cases['case_id']} document {tag}: entities are ordered "
            f"{[name for _, name in entries]} but first mention puts them in "
            f"{[name for _, name in sorted(entries)]}"
        )


def test_key_is_exhaustive_over_all_caps_names(all_cases):
    """The bug this closes: captioned parties (CARTWRIGHT, BRENNAN, ASHWORTH,
    PELLETIER) sat in the documents with no entry in the key, so evaluate.py's
    leak rate — measured over the key's own must_anonymize set — could not
    detect a party's name surviving into the published document."""

    for tag, text in all_cases["documents"].items():
        covered = " ".join(_key_surface_forms(all_cases["answer_key"], None if tag == "default" else tag))
        covered_words = {_normalize(w) for w in covered.upper().split()}
        # Docket numbers ("24-CV-01187") are not names; their infix would
        # otherwise read as an uncovered ALL-CAPS token.
        text = DOCKET_NUMBER.sub(" ", text)
        found = set()
        for run in re.findall(r"\b[A-Z][A-Z.]*(?:\s+[A-Z][A-Z.]*)*\b", text):
            for word in run.split():
                normalized = _normalize(word)
                if len(normalized) >= 2 and normalized not in BOILERPLATE_WORDS:
                    found.add(normalized)
        uncovered = sorted(found - covered_words)
        assert not uncovered, (
            f"{all_cases['case_id']} ({tag}): ALL-CAPS tokens not covered by any "
            f"answer-key entity: {uncovered}"
        )


def test_key_is_exhaustive_over_honorific_mentions(all_cases):
    """The bug this closes: 'Officer T. Kowalski' was title case, so it slipped
    past a caption-only reading of the documents while being mentioned 9 times."""

    for tag, text in all_cases["documents"].items():
        forms = _key_surface_forms(all_cases["answer_key"], None if tag == "default" else tag)
        uncovered = sorted(
            {m for m in HONORIFIC_MENTION.findall(text) if not any(m in f or f in m for f in forms)}
        )
        assert not uncovered, (
            f"{all_cases['case_id']} ({tag}): honorific mentions not covered by any "
            f"answer-key entity: {uncovered}"
        )


def test_case_names_do_not_collide_with_the_substitute_pool(all_cases):
    """A preserved real name token identical to a fabricated substitute token
    destroys the property that substitutes are distinguishable from real names.
    Caught MARSH, RICHARD and MARGARET on 2026-07-27."""

    names = json.loads(NAMES_PATH.read_text(encoding="utf-8"))
    pool = {
        name.casefold()
        for key in ("female_first_names", "male_first_names", "surnames")
        for name in names[key]
    }
    for entity in all_cases["answer_key"]["entities"]:
        for token in entity["canonical"].split():
            assert token.casefold() not in pool, (
                f"{all_cases['case_id']}: {entity['canonical']} contains {token!r}, "
                f"which is also a substitute name in names.json"
            )


def test_multi_document_case_declares_per_document_behavior(case):
    behavior = case("case_07_learning_pair")["answer_key"]["expected_behavior"]
    assert set(behavior["by_document"]) == {"a", "b"}
    assert behavior["by_document"]["a"]["expected_outcome"] == "fail_pre_learning"
    assert behavior["by_document"]["b"]["expected_outcome"] == "pass_post_learning"


def test_escalation_case_names_its_categories_and_grading_rule(case):
    """case_05 declares two open questions the Court itself refuses to close — the
    subject's age and her representative's capacity — so both keys' `role` fields
    record the human resolution rather than an agent expectation."""

    behavior = case("case_05_escalation")["answer_key"]["expected_behavior"]
    assert behavior["escalations"] == 2
    assert behavior["escalation_categories"] == ["low_confidence", "low_confidence"]
    assert behavior["grading"] == "role_not_graded_when_escalated"


def test_roles_used_are_all_in_precedence(all_cases):
    for entity in all_cases["answer_key"]["entities"]:
        assert entity["role"] in PRECEDENCE, entity["canonical"]
