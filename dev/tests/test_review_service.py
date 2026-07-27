"""Tests for review.py (B.13 ReviewService port) — FixtureReviewService, P1.

Test-first per CLAUDE.md: written before review.py exists. All L1 (`unit`), no key.
"""

import json

import pytest

import review
from core.schemas import validate_results_artifact


def _find(state: dict, canonical: str) -> dict:
    return next(e for e in state["entities"] if e["entity"] == canonical)


@pytest.fixture
def service(tmp_path):
    """A FixtureReviewService reading the real dev/fixtures/ but writing mutations
    to an isolated tmp_path, so tests never touch dev/review_state/."""

    return review.FixtureReviewService(state_dir=tmp_path)


def substitute_of(service, case_id: str, canonical: str) -> str:
    """Read an entity's assigned substitute from the fixture rather than
    hardcoding it. pick_substitute() runs off a counter shared across the whole
    generation pass (Appendix G.3), so every assignment downstream of a change
    to any earlier case shifts — hardcoded names have broken this suite three
    times now (2026-07-21, 2026-07-22, 2026-07-27)."""

    entity = next(
        e for e in service.load(case_id)["entities"] if e["entity"] == canonical
    )
    return entity["substitute"]


def selection_in(service, case_id: str, needle: str) -> tuple[str, int]:
    """A (text, offset) pair for a real string in the case's final_document, for
    exercising the clerk's add-missed-entity selection without a hardcoded offset."""

    document = service.load(case_id)["final_document"]
    offset = document.find(needle)
    assert offset != -1, f"{needle!r} not found in {case_id}'s final_document"
    return needle, offset


@pytest.mark.unit
def test_load_returns_fixture_content(service):
    state = service.load("case_01_happy_path")
    assert state["case_id"] == "case_01_happy_path"
    assert state["entities"][0]["entity"] == "MICHAEL ANTHONY REYES"
    assert state["entities"][0]["substitute"] == "Richard Bradford"


@pytest.mark.unit
def test_stale_review_state_older_than_its_fixture_is_discarded(service, tmp_path):
    """A persisted mutation from an earlier session must not shadow a fixture
    that has since been regenerated. Found 2026-07-27: a July-22 scratch state
    for case_01 survived the answer-key corrections and made the running app
    serve the pre-fix data (an anonymized expert witness, a renamed prosecutor)
    while every test passed, because the tests read dev/fixtures/ directly."""

    import os
    import time

    state = service.load("case_01_happy_path")
    state["entities"][0]["clerk_action"] = "corrected"
    service._write("case_01_happy_path", state)
    assert service.load("case_01_happy_path")["entities"][0]["clerk_action"] == "corrected"

    # the fixture is regenerated after that mutation was persisted
    fixture = service._seed_path("case_01_happy_path")
    now = time.time()
    os.utime(service._state_path("case_01_happy_path"), (now - 100, now - 100))
    os.utime(fixture, (now, now))

    reloaded = service.load("case_01_happy_path")
    assert reloaded["entities"][0]["clerk_action"] is None


@pytest.mark.unit
def test_load_unknown_case_raises(service):
    with pytest.raises(FileNotFoundError):
        service.load("case_99_does_not_exist")


@pytest.mark.unit
def test_process_with_case_id_delegates_to_load(service):
    via_process = service.process("case_01_happy_path", None)
    via_load = service.load("case_01_happy_path")
    assert via_process == via_load


@pytest.mark.unit
def test_process_without_case_id_not_implemented_yet(service):
    # P1: the initial state always comes from fixtures; a live run over raw
    # text is P3's job (the pipeline on mock agents).
    with pytest.raises(NotImplementedError):
        service.process(None, "raw document text")


@pytest.mark.unit
def test_correct_role_updates_entity_and_persists(service):
    state = service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "family_member")
    entity = state["entities"][0]
    assert entity["detected_roles"] == ["family_member"]
    assert entity["clerk_action"] == "corrected"
    # already must-anonymize before and after -> substitute is preserved, not cleared
    assert entity["substitute"] == substitute_of(service, "case_06_correction", "DOROTHY MAE PRESTON")
    assert entity["substituted"] is True

    # mutation persisted: a fresh service instance pointed at the same state_dir sees it
    reloaded = review.FixtureReviewService(state_dir=service._state_dir).load("case_06_correction")
    assert reloaded["entities"][0]["detected_roles"] == ["family_member"]


@pytest.mark.unit
def test_correct_role_unknown_role_rejected(service):
    with pytest.raises(ValueError):
        service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "not_a_real_role")


@pytest.mark.unit
def test_correct_role_unknown_entity_rejected(service):
    with pytest.raises(review.EntityNotFound):
        service.correct_role("case_06_correction", "NOT IN THIS CASE", "witness")


@pytest.mark.unit
def test_undo_reverts_last_correction(service):
    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "family_member")
    state = service.undo("case_06_correction", "DOROTHY MAE PRESTON")
    entity = state["entities"][0]
    assert entity["detected_roles"] == ["witness"]
    assert entity["clerk_action"] == "undone"
    assert entity["substitute"] == substitute_of(service, "case_06_correction", "DOROTHY MAE PRESTON")


@pytest.mark.unit
def test_undo_without_prior_correction_is_noop_on_role(service):
    state = service.undo("case_01_happy_path", "MICHAEL ANTHONY REYES")
    entity = state["entities"][0]
    assert entity["detected_roles"] == ["defendant"]
    assert entity["clerk_action"] == "undone"


@pytest.mark.unit
def test_add_entity_creates_pending_card(service):
    text, offset = selection_in(service, "case_01_happy_path", "Assistant District Attorney")
    state = service.add_entity("case_01_happy_path", text, [offset])
    added = [e for e in state["entities"] if e["clerk_action"] == "added"]
    assert len(added) == 1
    entity = added[0]
    assert entity["entity"] == text
    assert entity["positions"] == [offset]
    assert entity["detected_roles"] == []
    assert entity["substituted"] is False
    assert entity["confidence"] == "low"


@pytest.mark.unit
def test_approve_sets_status_and_signoff(service):
    state = service.approve("case_01_happy_path", "clerk.demo")
    assert state["status"] == "approved"
    assert state["approved_by"] == "clerk.demo"
    assert state["approved_at"] is not None


@pytest.mark.unit
def test_resolving_an_escalation_clears_the_root_escalation_list(service):
    """B.7 carries escalations twice (per-entity and root). correct_role used to
    clear only the entity's copy, so a clerk-resolved escalation kept counting as
    open in the root list that dev/evaluate.py and runs.csv's
    autonomous_resolution read. Found in the 2026-07-27 code review."""

    before = service.load("case_05_escalation")
    assert [e["entity"] for e in before["escalations"]] == ["KATIA"]

    state = service.correct_role("case_05_escalation", "KATIA", "minor")
    entity = _find(state, "KATIA")
    assert entity["escalated"] is False
    assert entity["escalation"] is None
    assert state["escalations"] == []
    assert validate_results_artifact(state) == []


@pytest.mark.unit
def test_undo_restores_the_root_escalation_too(service):
    """The mirror of the above: undoing the resolution puts the escalation back
    in both places, or the artifact reports an open escalation nowhere."""

    original = service.load("case_05_escalation")["escalations"]
    service.correct_role("case_05_escalation", "KATIA", "minor")
    state = service.undo("case_05_escalation", "KATIA")

    entity = _find(state, "KATIA")
    assert entity["escalated"] is True
    assert entity["escalation"] is not None
    assert state["escalations"] == original
    assert validate_results_artifact(state) == []


@pytest.mark.unit
def test_mutations_leave_the_state_b7_valid(service):
    """Every ReviewService mutation persists a B.7 artifact, so every mutation
    must leave one that validates — the contract Part II's pipeline shares."""

    assert validate_results_artifact(service.load("case_01_happy_path")) == []
    state = service.correct_role("case_01_happy_path", "MICHAEL ANTHONY REYES", "victim")
    assert validate_results_artifact(state) == []
    state = service.undo("case_01_happy_path", "MICHAEL ANTHONY REYES")
    assert validate_results_artifact(state) == []
    text, offset = selection_in(service, "case_01_happy_path", "Assistant District Attorney")
    state = service.add_entity("case_01_happy_path", text, [offset])
    assert validate_results_artifact(state) == []
    state = service.approve("case_01_happy_path", "clerk.demo")
    assert validate_results_artifact(state) == []


# ── Phase 2 acceptance criteria ─────────────────────────────────────────────
#
# These two are xfail(strict=True), not skips: they encode the gap the
# 2026-07-27 code review found in P1's deliberately view-level correct_role,
# which can change an entity's verdict but cannot change the document. P2's
# rules -> substitutes -> replace chain closes both by construction, and strict
# xfail turns each into a *failure* the moment it starts passing, so the marker
# cannot outlive the fix. Do not "fix" these by patching the view layer.


@pytest.mark.unit
@pytest.mark.xfail(
    strict=True,
    reason="P2: correct_role must assign a substitute and re-run replacement "
    "document-wide. Today an entity with substitute=None can never become "
    "substituted, so resolving this escalation publishes a minor's real name.",
)
def test_resolving_an_escalation_anonymizes_the_name(service):
    state = service.correct_role("case_05_escalation", "KATIA", "minor")
    entity = _find(state, "KATIA")
    assert entity["substituted"] is True
    assert entity["substitute"]
    assert "KATIA" not in state["final_document"]


@pytest.mark.unit
@pytest.mark.xfail(
    strict=True,
    reason="P2: releasing a substitute must restore the real name in the "
    "document. Today the card flips to 'kept visible' showing the real name "
    "while final_document still carries the substitute.",
)
def test_untagging_a_substituted_entity_restores_the_real_name(service):
    substitute = substitute_of(service, "case_01_happy_path", "MICHAEL ANTHONY REYES")
    state = service.correct_role("case_01_happy_path", "MICHAEL ANTHONY REYES", "judge")
    assert "MICHAEL ANTHONY REYES" in state["final_document"]
    assert substitute not in state["final_document"]


@pytest.mark.unit
def test_list_case_ids_returns_only_case_fixtures():
    ids = review.list_case_ids()
    assert "case_01_happy_path" in ids
    assert "case_07_learning_pair_a" in ids
    assert "case_07_learning_pair_b" in ids
    assert "state_golden_mixed" not in ids


@pytest.mark.unit
def test_list_all_fixture_ids_includes_state_fixtures():
    ids = review.list_all_fixture_ids()
    assert "state_golden_mixed" in ids
    assert "case_01_happy_path" in ids


@pytest.mark.unit
def test_present_parses_case_bar_fields(service):
    state = service.load("case_01_happy_path")
    view = review.present(state)
    assert view["court"] == "IN THE SUPERIOR COURT OF THE STATE"
    assert view["case_number"] == "24-CV-01187"
    assert view["title"] == "STATE v. Richard Bradford"
    assert view["type_label"] == "Happy path"
    assert view["status_label"] == "To do"


@pytest.mark.unit
def test_present_buckets_entities_golden_mixed():
    state = json.loads(
        (review.FIXTURES_DIR / "state_golden_mixed.json").read_text(encoding="utf-8")
    )
    view = review.present(state)
    assert len(view["anonymized"]) == 1
    assert len(view["kept"]) == 1
    assert len(view["escalated"]) == 0
    assert view["anonymized"][0]["entity"] == "AMANDA JOYCE WHITFIELD"
    assert view["kept"][0]["entity"] == "CASCADE RETAIL HOLDINGS INC."


@pytest.mark.unit
def test_present_buckets_escalation_triad_with_colors():
    state = json.loads(
        (review.FIXTURES_DIR / "state_escalation_triad.json").read_text(encoding="utf-8")
    )
    view = review.present(state)
    assert len(view["escalated"]) == 3
    colors = {e["entity"]: e["escalation_color"] for e in view["escalated"]}
    assert colors["TAYLOR"] == "red"
    assert colors["JORDAN"] == "amber"
    assert colors["PARTY FOUR"] == "purple"


@pytest.mark.unit
def test_present_pending_bucket_for_added_entity(service):
    text, offset = selection_in(service, "case_01_happy_path", "Assistant District Attorney")
    state = service.add_entity("case_01_happy_path", text, [offset])
    view = review.present(state)
    assert len(view["pending"]) == 1
    assert view["pending"][0]["entity"] == text


@pytest.mark.unit
def test_render_document_html_wraps_substitute_chips():
    state = json.loads(
        (review.FIXTURES_DIR / "case_01_happy_path.json").read_text(encoding="utf-8")
    )
    html = review.render_document_html(state)
    # the substitute name is present and chip-wrapped, the real name never survives
    assert "Richard Bradford" in html
    assert "MICHAEL" not in html
    assert "REYES" not in html
    assert 'class="chip chip--anonymized"' in html
    # all 4 positions produced a chip occurrence
    assert html.count('data-entity="0"') == 4


@pytest.mark.unit
def test_render_document_html_wraps_kept_chips_dashed_amber():
    state = json.loads(
        (review.FIXTURES_DIR / "state_golden_mixed.json").read_text(encoding="utf-8")
    )
    html = review.render_document_html(state)
    assert 'class="chip chip--kept"' in html
    assert "CASCADE RETAIL HOLDINGS INC." in html


@pytest.mark.unit
def test_render_document_html_escapes_plain_text():
    state = {
        "final_document": "Plain <b>text</b> & more.",
        "entities": [],
    }
    html = review.render_document_html(state)
    assert "&lt;b&gt;" in html
    assert "&amp;" in html
