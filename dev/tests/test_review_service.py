"""Tests for review.py (B.13 ReviewService port).

Written test-first per CLAUDE.md, originally against P1's `FixtureReviewService`.
Phase 2 split that class in two — a fixture-backed read half and
`RealReviewService`, whose mutations run the deterministic document core — so the
`service` fixture below is now the real one, and the assertions about what a
correction does to `final_document` are no longer xfail. All L1 (`unit`), no key.
"""

import json

import pytest

import review
from core.replace import entity_variant_map
from core.schemas import validate_results_artifact


def _find(state: dict, canonical: str) -> dict:
    return next(e for e in state["entities"] if e["entity"] == canonical)


@pytest.fixture
def service(tmp_path):
    """A RealReviewService reading the real dev/fixtures/ but writing mutations
    to an isolated tmp_path, so tests never touch dev/review_state/."""

    return review.RealReviewService(state_dir=tmp_path)


def substitute_of(service, case_id: str, canonical: str) -> str:
    """The substitute the *fixture* assigned, read from disk rather than hardcoded.

    Substitutes come off one assigner shared across the whole generation pass
    (Appendix G.3), so every assignment downstream of a change to any earlier case
    shifts — hardcoded names have broken this suite three times (2026-07-21,
    2026-07-22, 2026-07-27). Reads the seed fixture, not `service.load()`, so it
    still answers "what was originally assigned" after a mutation has been
    persisted; comparing a mutated state against itself asserts nothing.
    """

    fixture = json.loads(service._seed_path(case_id).read_text(encoding="utf-8"))
    return next(e for e in fixture["entities"] if e["entity"] == canonical)["substitute"]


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
    entity = state["entities"][0]
    assert entity["entity"] == "MICHAEL ANTHONY REYES"
    assert entity["substituted"] is True
    # a name from the approved list, isomorphic to the real one (2 first names,
    # 1 surname) — never the real name, never an invented one
    approved = json.loads((review.REPO_ROOT / "names.json").read_text(encoding="utf-8"))
    tokens = entity["substitute"].split()
    assert tokens[:2] == [t for t in tokens[:2] if t in approved["male_first_names"]]
    assert tokens[2] in approved["surnames"]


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
    entity = _find(state, "DOROTHY MAE PRESTON")
    assert entity["detected_roles"] == ["family_member"]
    assert entity["clerk_action"] == "corrected"
    # already must-anonymize before and after -> substitute is preserved, not cleared
    assert entity["substitute"] == substitute_of(service, "case_06_correction", "DOROTHY MAE PRESTON")
    assert entity["substituted"] is True

    # mutation persisted: a fresh service instance pointed at the same state_dir sees it
    reloaded = review.RealReviewService(state_dir=service._state_dir).load("case_06_correction")
    assert _find(reloaded, "DOROTHY MAE PRESTON")["detected_roles"] == ["family_member"]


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
    entity = _find(state, "DOROTHY MAE PRESTON")
    assert entity["detected_roles"] == ["witness"]
    assert entity["clerk_action"] == "undone"
    assert entity["substitute"] == substitute_of(service, "case_06_correction", "DOROTHY MAE PRESTON")


@pytest.mark.unit
def test_undo_puts_the_document_back_byte_for_byte(service):
    """Undo is only real if it reverses the *text*, not just the card.

    Guards the one ordering constraint in `RealReviewService._apply`: the
    pre-substitution document has to be recovered **before** the entity is
    reverted, because reverting clears the very mapping that inverts it. Get the
    order wrong and undoing case 5 leaves the substitute standing where the minor's
    name should be — real name gone, fictitious name published, both cards
    reporting the opposite.
    """

    before = service.load("case_05_escalation")
    corrected = service.correct_role("case_05_escalation", "ADAEZE OKONKWO", "guardian")
    substitute = _find(corrected, "ADAEZE OKONKWO")["substitute"]
    assert substitute in corrected["final_document"]

    after = service.undo("case_05_escalation", "ADAEZE OKONKWO")
    assert after["final_document"] == before["final_document"]
    assert substitute not in after["final_document"]
    assert _find(after, "ADAEZE OKONKWO")["positions"] == _find(before, "ADAEZE OKONKWO")["positions"]


@pytest.mark.unit
def test_undo_without_prior_correction_is_noop_on_role(service):
    state = service.undo("case_01_happy_path", "MICHAEL ANTHONY REYES")
    entity = state["entities"][0]
    assert entity["detected_roles"] == ["defendant"]
    assert entity["clerk_action"] == "undone"


# --- `undoable`: the read side of the undo history -----------------------------------
#
# The test above is exactly why this exists. An `undo` with an empty stack reverts
# nothing but still stamps `clerk_action: "undone"`, so a card that offers the button
# unconditionally reports an action that did not happen. The UI has to be able to ask
# whether there is anything to pop before it draws the button.


@pytest.mark.unit
def test_undoable_is_empty_before_any_correction(service):
    assert service.undoable("case_06_correction") == []


@pytest.mark.unit
def test_undoable_names_the_entity_after_a_correction(service):
    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")
    assert service.undoable("case_06_correction") == ["DOROTHY MAE PRESTON"]


@pytest.mark.unit
def test_undoable_is_per_entity_not_per_case(service):
    service.correct_role("case_01_happy_path", "MICHAEL ANTHONY REYES", "witness")
    undoable = service.undoable("case_01_happy_path")
    assert undoable == ["MICHAEL ANTHONY REYES"]
    assert "RENATA IBARRA" not in undoable


@pytest.mark.unit
def test_undoable_forgets_the_entity_once_the_undo_pops_it(service):
    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")
    service.undo("case_06_correction", "DOROTHY MAE PRESTON")
    assert service.undoable("case_06_correction") == []


@pytest.mark.unit
def test_undoable_reports_a_name_once_however_many_corrections(service):
    """The stack holds one frame per correction; the UI needs the *set* of names."""

    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")
    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "family_member")
    assert service.undoable("case_06_correction") == ["DOROTHY MAE PRESTON"]


@pytest.mark.unit
def test_undoable_is_isolated_per_case(service):
    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")
    assert service.undoable("case_01_happy_path") == []


@pytest.mark.unit
def test_present_marks_only_the_entities_with_undo_history(service):
    state = service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")
    view = review.present(state, undoable=service.undoable("case_06_correction"))
    marked = {
        entity["entity"]
        for bucket in ("anonymized", "kept", "escalated", "pending")
        for entity in view[bucket]
        if entity["undoable"]
    }
    assert marked == {"DOROTHY MAE PRESTON"}


@pytest.mark.unit
def test_present_marks_nothing_undoable_when_not_told(service):
    """The default is "no history", so a caller that cannot answer draws no button."""

    view = review.present(service.load("case_06_correction"))
    assert not any(
        entity["undoable"]
        for bucket in ("anonymized", "kept", "escalated", "pending")
        for entity in view[bucket]
    )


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
def test_approve_refuses_while_an_escalation_is_open(service):
    """A clerk must not be able to publish a document with an escalation still
    pending — case 5 opens with two (KATIA, ADAEZE OKONKWO). Approving must raise
    and leave the state untouched, not just get rejected after the fact."""

    before = service.load("case_05_escalation")
    assert before["escalations"]

    with pytest.raises(review.UnresolvedEscalations):
        service.approve("case_05_escalation", "clerk.demo")

    after = service.load("case_05_escalation")
    assert after["status"] != "approved"
    assert after["approved_by"] is None
    assert after["approved_at"] is None


@pytest.mark.unit
def test_approve_succeeds_once_every_escalation_is_resolved(service):
    service.correct_role("case_05_escalation", "KATIA", "victim")
    service.correct_role("case_05_escalation", "ADAEZE OKONKWO", "guardian")

    state = service.approve("case_05_escalation", "clerk.demo")
    assert state["status"] == "approved"
    assert state["escalations"] == []


@pytest.mark.unit
def test_resolving_an_escalation_clears_the_root_escalation_list(service):
    """B.7 carries escalations twice (per-entity and root). correct_role used to
    clear only the entity's copy, so a clerk-resolved escalation kept counting as
    open in the root list that dev/evaluate.py and runs.csv's
    autonomous_resolution read. Found in the 2026-07-27 code review."""

    before = service.load("case_05_escalation")
    assert [e["entity"] for e in before["escalations"]] == ["KATIA", "ADAEZE OKONKWO"]

    state = service.correct_role("case_05_escalation", "ADAEZE OKONKWO", "guardian")
    entity = _find(state, "ADAEZE OKONKWO")
    assert entity["escalated"] is False
    assert entity["escalation"] is None
    # Resolving one leaves the other open — the root list is rebuilt from the
    # entities, so it tracks exactly which are still waiting on somebody.
    assert [e["entity"] for e in state["escalations"]] == ["KATIA"]
    assert validate_results_artifact(state) == []


@pytest.mark.unit
def test_undo_restores_the_root_escalation_too(service):
    """The mirror of the above: undoing the resolution puts the escalation back
    in both places, or the artifact reports an open escalation nowhere."""

    original = service.load("case_05_escalation")["escalations"]
    service.correct_role("case_05_escalation", "ADAEZE OKONKWO", "guardian")
    state = service.undo("case_05_escalation", "ADAEZE OKONKWO")

    entity = _find(state, "ADAEZE OKONKWO")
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
# Written as xfail(strict=True) by the 2026-07-27 pre-Phase-2 code review, which
# found that P1's deliberately view-level correct_role could change an entity's
# verdict but not the document: resolving case 5's escalation moved the card to
# "Kept visible" while KATIA — a minor — stayed named in final_document. Markers
# removed 2026-07-27 when P2's rules -> substitutes -> replace chain closed both,
# through the engine and not through the view layer.


@pytest.mark.unit
def test_resolving_an_escalation_anonymizes_the_name(service):
    state = service.correct_role("case_05_escalation", "ADAEZE OKONKWO", "guardian")
    entity = _find(state, "ADAEZE OKONKWO")
    assert entity["substituted"] is True
    assert entity["substitute"]
    assert "ADAEZE OKONKWO" not in state["final_document"]
    # every one of her mentions, not just the first — and each lands on one of the
    # substitute's *forms*, not on the full name. KATIA carried this assertion until
    # 2026-07-29 and had a one-token name, so "the full substitute is at every
    # position" happened to hold; a two-token name is written "Eleanor Sullivan"
    # once and "Ms. Sullivan" or "Sullivan" thereafter, which is exactly the
    # isomorphic shape `core/substitutes` exists to produce.
    from core.replace import entity_forms

    assert len(entity["positions"]) == 4
    forms = entity_forms(entity)
    assert all(
        any(state["final_document"].startswith(form, position) for form in forms)
        for position in entity["positions"]
    )
    assert validate_results_artifact(state) == []


@pytest.mark.unit
def test_untagging_a_substituted_entity_restores_the_real_name(service):
    substitute = substitute_of(service, "case_01_happy_path", "MICHAEL ANTHONY REYES")
    state = service.correct_role("case_01_happy_path", "MICHAEL ANTHONY REYES", "judge")
    assert "MICHAEL ANTHONY REYES" in state["final_document"]
    assert substitute not in state["final_document"]
    assert _find(state, "MICHAEL ANTHONY REYES")["substituted"] is False
    assert validate_results_artifact(state) == []


@pytest.mark.unit
def test_releasing_a_substitute_restores_every_variant_not_just_the_canonical(service):
    """The reason substitutes are isomorphic. A two-token substitute collapsed
    "MICHAEL ANTHONY REYES" and "MICHAEL REYES" onto one string, so inverting it
    could only guess which stood where — and would have rewritten the shorter
    mention as the full canonical."""

    original = service.load("case_01_happy_path")
    state = service.correct_role("case_01_happy_path", "MICHAEL ANTHONY REYES", "judge")
    for variant in _find(original, "MICHAEL ANTHONY REYES")["variants"]:
        assert variant in state["final_document"]


@pytest.mark.unit
def test_correcting_one_role_touches_no_other_entity(service):
    """The phase's exit criterion in one assertion: strike the corrected entity's
    forms out of both documents and the remainder is character-identical."""

    before = service.load("case_06_correction")
    after = service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")

    entity_before = _find(before, "DOROTHY MAE PRESTON")
    mapping = entity_variant_map(entity_before)
    forms = [*mapping.keys(), *mapping.values()]
    assert _blank_out(before["final_document"], forms) == _blank_out(after["final_document"], forms)

    untouched = _find(after, "HELEN BRENNAN")
    assert untouched["substitute"] == _find(before, "HELEN BRENNAN")["substitute"]
    assert untouched["substituted"] is True


def _blank_out(text: str, forms: list[str]) -> str:
    for form in sorted({f for f in forms if f}, key=len, reverse=True):
        text = text.replace(form, "\0")
    return text


@pytest.mark.unit
def test_list_case_ids_returns_only_case_fixtures():
    ids = review.list_case_ids()
    assert "case_01_happy_path" in ids
    assert "case_07_learning_pair_a" in ids
    assert "case_07_learning_pair_b" in ids
    assert "state_golden_mixed" not in ids


# --- Phase 3: the initial state comes from the pipeline, not from a file ------------


@pytest.fixture
def mock_service(tmp_path):
    """A MockPipelineReviewService whose *fixtures* directory is empty on purpose.

    Nothing it serves for a case may come off disk: if any of these tests can still
    load a case, the state was generated by the pipeline. Mutations go to tmp_path
    too, so dev/review_state/ is untouched."""

    return review.MockPipelineReviewService(
        fixtures_dir=tmp_path / "no-fixtures", state_dir=tmp_path / "state"
    )


@pytest.mark.mock
@pytest.mark.parametrize("case_id", review.list_case_ids())
def test_live_mock_state_is_pixel_equivalent_to_the_derived_fixture(case_id, mock_service):
    """**The P3 exit criterion.** Picking a case from the queue generates its review
    state live; that state must be the fixture the frontend was built against, down to
    the character — otherwise "the UI drifts from pipeline output" (the plan's risk
    table) has just happened, and Part I's green suite would not notice.

    True by construction rather than by care: `dev/generate_fixtures.py` writes the
    pipeline's own output, so the only fields allowed to differ are the ones that
    describe the run rather than the document.
    """

    from core.pipeline import comparable

    live = mock_service.load(case_id)
    fixture = json.loads((review.FIXTURES_DIR / f"{case_id}.json").read_text(encoding="utf-8"))

    assert comparable(live) == comparable(fixture)
    assert live["mode"] == "mock" and fixture["mode"] == "fixture"


@pytest.mark.unit
def test_mock_service_needs_no_fixture_file_at_all(mock_service):
    """The fixtures directory does not even exist here; the queue still works."""

    assert not mock_service._fixtures_dir.exists()
    state = mock_service.load("case_01_happy_path")
    assert state["entities"] and state["final_document"]


@pytest.mark.unit
def test_mock_service_still_serves_the_hand_authored_ui_states(tmp_path):
    """`state_*` fixtures are invented documents with no case behind them (P0's UI
    state catalog), so they stay files — which is what keeps /dev/states working."""

    service = review.MockPipelineReviewService(state_dir=tmp_path)
    state = service.load("state_golden_mixed")
    assert state["case_id"] == "state_golden_mixed"


@pytest.mark.unit
def test_mock_service_mutations_run_on_the_live_state(mock_service):
    """P2's engine over P3's initial state: correcting a role across the BOUNDARY
    still flips every mention, with no fixture involved anywhere."""

    before = mock_service.load("case_06_correction")
    witness = _find(before, "DOROTHY MAE PRESTON")
    assert witness["substituted"] is True

    after = mock_service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "lawyer")

    assert _find(after, "DOROTHY MAE PRESTON")["substituted"] is False
    assert witness["substitute"] not in after["final_document"]
    assert after["final_document"].count("DOROTHY MAE PRESTON") == 1


@pytest.mark.unit
def test_mock_service_refuses_raw_text(mock_service):
    """Finding names in an unseen document is ClaudeAgent1's job (P5). A mock that
    guessed would make the upload path look supported when it is not."""

    with pytest.raises(NotImplementedError):
        mock_service.process(None, "IN THE SUPERIOR COURT ... some uploaded text")


@pytest.mark.unit
def test_mock_service_discards_state_older_than_the_case_document(mock_service, tmp_path):
    """Same staleness rule as the fixture service, one layer back: the seed is now a
    case document, so editing one has to invalidate any review state derived from it."""

    import os
    import time

    mock_service.correct_role("case_01_happy_path", "MICHAEL ANTHONY REYES", "witness")
    state_path = mock_service._state_path("case_01_happy_path")
    assert state_path.exists()

    document = review.CASES_DIR / "case_01_happy_path" / "document.txt"
    future = time.time() + 60
    os.utime(document, (future, future))
    try:
        assert _find(mock_service.load("case_01_happy_path"), "MICHAEL ANTHONY REYES")[
            "detected_roles"
        ] == ["defendant"]
    finally:
        now = time.time()
        os.utime(document, (now, now))


@pytest.mark.unit
def test_service_for_mode_switch():
    assert isinstance(review.service_for_mode("fixture"), review.RealReviewService)
    assert isinstance(review.service_for_mode("mock"), review.MockPipelineReviewService)
    # "live" has a real ReviewService behind it since P7 — see test_live_review_service.py
    # for its own behavior. "replay" still has none: it is dev/evaluate.py's
    # reproducibility check, not something the clerk-facing UI drives.
    assert isinstance(review.service_for_mode("live"), review.LiveReviewService)
    with pytest.raises(NotImplementedError):
        review.service_for_mode("replay")
    with pytest.raises(ValueError):
        review.service_for_mode("turbo")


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
    # The queue/case-bar caption is the real party name, not the substitute standing
    # in for it in final_document — a clerk needs to recognize the case by its actual
    # caption.
    assert view["title"] == "STATE v. MICHAEL ANTHONY REYES"
    assert view["type_label"] == "Happy path"
    assert view["status_label"] == "To do"


@pytest.mark.unit
@pytest.mark.parametrize(
    "case_id, expected",
    [
        ("case_01_happy_path", "01"),
        ("case_06_correction", "06"),
        # The learning pair is ONE folder in dev/cases/ and TWO rows in the queue
        # (`list_case_ids` splits it a/b), so the bare number would print twice with
        # nothing to tell the rows apart. The tag rides along only where it exists.
        ("case_07_learning_pair_a", "07a"),
        ("case_07_learning_pair_b", "07b"),
        # The hand-authored UI fixtures have no case folder behind them at all, so
        # there is no number to show — same em dash `type_label` already falls back to
        # rather than an invented index.
        ("state_golden_mixed", "—"),
        ("", "—"),
    ],
)
def test_case_index_reads_the_number_from_the_case_id(case_id, expected):
    assert review.case_index(case_id) == expected


@pytest.mark.unit
def test_present_exposes_the_case_index(service):
    """The queue's ID column is a view field, not something `app.py` derives: routes
    stay thin, and the review page gets the same number for free."""

    assert review.present(service.load("case_01_happy_path"))["case_index"] == "01"
    assert review.present(service.load("case_07_learning_pair_b"))["case_index"] == "07b"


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
def test_present_all_entities_is_ordered_by_document_index_regardless_of_bucket():
    """`view["all_entities"]` -- what the sidebar actually iterates -- is plain
    document order, not grouped by status. Each item carries its `bucket`, so the
    template can still pick the right card partial and label without the entity
    ever changing list position for it."""

    state = json.loads(
        (review.FIXTURES_DIR / "state_golden_mixed.json").read_text(encoding="utf-8")
    )
    view = review.present(state)
    assert [e["_index"] for e in view["all_entities"]] == list(range(len(view["all_entities"])))
    buckets = {e["entity"]: e["bucket"] for e in view["all_entities"]}
    assert buckets["AMANDA JOYCE WHITFIELD"] == "anonymized"
    assert buckets["CASCADE RETAIL HOLDINGS INC."] == "kept"


@pytest.mark.unit
def test_correcting_one_entitys_role_never_moves_any_cards_slot(service):
    """Case 5, reported 2026-08-06, in its final form: not just "an untouched
    sibling shouldn't move" but "no card's slot ever changes, including the one
    being corrected." KATIA is index 0, ADAEZE OKONKWO is index 1 -- that stays
    true in `all_entities` no matter which of them is corrected, in which order,
    even though both start escalated and both end up substituted."""

    case_id = "case_05_escalation"

    def slots():
        view = review.present(service.load(case_id))
        return {e["entity"]: e["_index"] for e in view["all_entities"]}

    before = slots()
    assert before == {"KATIA": 0, "ADAEZE OKONKWO": 1}

    service.correct_role(case_id, "ADAEZE OKONKWO", "guardian")
    assert slots() == before

    service.correct_role(case_id, "KATIA", "victim")
    assert slots() == before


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
    assert state["entities"][0]["substitute"] in html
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


# --- P8: which model a corpus run actually uses --------------------------------------
#
# `dev/evaluate.py --model` (P8) needs `run_corpus` to grade with `MODEL_EVAL` instead
# of P5/P6's `MODEL_ITERATE` default — but only in `live` mode. `replay` must stay
# pinned no matter what is asked for: `model` is part of the request body, and the
# committed recordings were made against `MODEL_ITERATE`, so `ReplayClient`'s hash
# check would fail on a request built with a different one. Isolated at
# `_resolve_model` rather than proved through a full scripted corpus run — a live
# `run_corpus` call processes all 8 documents, and scripting that just to check which
# string ends up in one kwarg would be paying full price for a one-line property.


@pytest.mark.unit
def test_resolve_model_live_honors_an_explicit_request():
    from ai.agent import MODEL_ITERATE

    assert review._resolve_model("live", "anthropic/claude-sonnet-4.6") == (
        "anthropic/claude-sonnet-4.6"
    )
    assert review._resolve_model("live", None) == MODEL_ITERATE


@pytest.mark.unit
def test_resolve_model_replay_ignores_the_request():
    """Pinned regardless — a different model would build a request the committed
    recordings never answered, and the whole point of a hash-checked replay is that
    it cannot silently drift from what was actually recorded."""

    from ai.agent import MODEL_ITERATE

    assert review._resolve_model("replay", "anthropic/claude-sonnet-4.6") == MODEL_ITERATE
    assert review._resolve_model("replay", None) == MODEL_ITERATE


@pytest.mark.unit
def test_run_corpus_builds_its_client_through_build_client_for(tmp_path, monkeypatch):
    """`run_corpus` must resolve the model *before* building a client (2026-07-31,
    the OpenRouter chat-completions follow-up) — otherwise a non-`anthropic/*`
    `--model` would still get the Anthropic SDK client `build_client()` returns.
    Isolated the same way `_resolve_model`'s own tests are: an empty `cases_dir`
    (a real, empty tmp directory — `load_corpus` only needs `iterdir()` to succeed)
    means `run_corpus` builds its client and returns without a live call in sight."""

    import ai.agent as agent_module

    calls = []

    def fake_build_client_for(model, api_key=None):
        calls.append(model)
        return object()

    monkeypatch.setattr(agent_module, "build_client_for", fake_build_client_for)
    review.run_corpus(tmp_path, mode="live", model="qwen/qwen3.7-flash")
    assert calls == ["qwen/qwen3.7-flash"]
