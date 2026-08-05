"""Flask test-client frontend tests (plan v1.7, P1.4 / §T.3 "frontend (ui)" block).

Test-first per CLAUDE.md: written before app.py exists. Marker `ui`, no key needed.
Every test builds its own app via app.create_app(service) pointed at an isolated
RealReviewService (tmp_path state dir) so tests never touch dev/review_state/.
"""

import csv
import json
import re

import pytest

import app as app_module
import review


@pytest.fixture
def service(tmp_path):
    return review.RealReviewService(state_dir=tmp_path)


@pytest.fixture
def client(service):
    flask_app = app_module.create_app(service)
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


@pytest.mark.ui
def test_queue_page_returns_200_and_lists_cases(client, service):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for case_id in review.list_case_ids():
        # via `service`, not a bare RealReviewService(): the default one reads
        # the real dev/review_state/, so running the app locally could change what
        # this test compares against (2026-07-27 code review).
        view = review.present(service.load(case_id))
        assert view["case_number"] in body


@pytest.mark.ui
def test_queue_page_shows_the_case_index_column(client, service):
    """The ID column carries the `dev/cases/` folder number for every row.

    Asserted through a `data-case-index` attribute rather than the bare digits: "01"
    also occurs inside case numbers like "24-CV-01187", so a plain substring check
    would pass without the column ever rendering.
    """

    body = client.get("/").get_data(as_text=True)
    assert ">ID<" in body, "the column header should be rendered"
    for case_id in review.list_case_ids():
        expected = review.case_index(case_id)
        assert f'data-case-index="{expected}"' in body, f"no ID cell for {case_id}"


@pytest.mark.ui
def test_queue_reflects_review_state_status(service, client):
    # before approval, case_01 should read "To do" (status in_review)
    body = client.get("/").get_data(as_text=True)
    assert "To do" in body

    service.approve("case_01_happy_path", "clerk.demo")
    body = client.get("/").get_data(as_text=True)
    assert "Done" in body


@pytest.mark.ui
@pytest.mark.parametrize("fixture_id", review.list_all_fixture_ids())
def test_every_fixture_review_page_returns_200_with_expected_ids(client, fixture_id):
    response = client.get(f"/review/{fixture_id}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'id="document-pane"' in body
    assert 'id="sidebar"' in body


@pytest.mark.ui
def test_review_page_missing_case_returns_404(client):
    response = client.get("/review/case_99_does_not_exist")
    assert response.status_code == 404


@pytest.mark.ui
def test_correct_role_htmx_action_returns_fragment(client):
    response = client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "family_member"},
    )
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'id="document-pane"' in body
    assert 'id="sidebar"' in body
    assert "family_member" in body


@pytest.mark.ui
def test_correction_on_five_mention_fixture_updates_all_five_chips(client, service):
    response = client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "family_member"},
    )
    body = response.get_data(as_text=True)
    # Chip ids are keyed by the entity's index in the state, and that index is the
    # document's own order of first mention since P3 — read it rather than assume it.
    entities = service.load("case_06_correction")["entities"]
    index = next(i for i, e in enumerate(entities) if e["entity"] == "DOROTHY MAE PRESTON")
    for occurrence in range(5):
        assert f'id="entity-{index}-{occurrence}"' in body


@pytest.mark.ui
def test_correction_through_the_ui_flips_the_document_and_nothing_else(client, service):
    """Phase 2's exit criterion, driven through the HTTP path rather than the
    service: correct one role and every mention of that name flips document-wide,
    with the rest of the text character-identical.

    Case 6's witness is re-tagged as `lawyer` — the one correction that crosses the
    BOUNDARY, so her real name comes back at all five mentions. Blanking her forms
    out of both documents must leave the same string; anything else means the
    replacement engine reached past the entity it was asked about.
    """

    from core.replace import entity_variant_map

    before = service.load("case_06_correction")
    entity = next(e for e in before["entities"] if e["entity"] == "DOROTHY MAE PRESTON")
    mapping = entity_variant_map(entity)

    response = client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "lawyer"},
    )
    assert response.status_code == 200
    after = service.load("case_06_correction")

    assert entity["substitute"] not in after["final_document"]
    assert after["final_document"].count("DOROTHY MAE PRESTON") == 1
    assert len(next(e for e in after["entities"] if e["entity"] == "DOROTHY MAE PRESTON")["positions"]) == 5

    def blank(text: str) -> str:
        for form in sorted({*mapping, *mapping.values()}, key=len, reverse=True):
            text = text.replace(form, "\0")
        return text

    assert blank(before["final_document"]) == blank(after["final_document"])


@pytest.mark.ui
def test_undo_htmx_action_reverts_role(client):
    client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "family_member"},
    )
    response = client.post(
        "/review/case_06_correction/undo",
        data={"canonical": "DOROTHY MAE PRESTON"},
    )
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "witness" in body


# --- Undo is reachable from every card that can carry history -------------------------
#
# The bug this block closes (Gabriel, manual testing 2026-07-27): the undo form was
# rendered only by `entity_card.html`, the *Anonymized* bucket's card. The moment a
# correction moved an entity out of that bucket — un-tagging a substituted party to
# kept-visible, resolving an escalation into a role the engine re-escalates — the UI
# offered no way back, and the clerk had to re-tag by hand to approximate a revert.
# The service, the route and the sidecar history all worked and were tested; only the
# templates were missing.
#
# The button is conditional, not unconditional. `undo` with an empty stack reverts
# nothing but still stamps `clerk_action: "undone"` — a card offering it would report
# an action that did not happen.


def _card_html(body: str, state: dict, canonical: str) -> str:
    """The rendered sidebar card for one entity, sliced out of the review pane.

    Cards are anchored by `id="card-{index}"`, where index is the entity's position
    in `entities[]` — which is what `present()` puts in `_index`.
    """

    index = next(i for i, e in enumerate(state["entities"]) if e["entity"] == canonical)
    start = body.index(f'id="card-{index}"')
    rest = body[start:]
    following = rest.find('id="card-', 1)
    return rest if following == -1 else rest[:following]


def _offers_undo(card: str) -> bool:
    return "/undo" in card


@pytest.mark.ui
def test_no_card_offers_undo_before_anything_is_corrected(client, service):
    """Nothing to pop, so nothing to click — including on the anonymized card,
    which offered the button unconditionally before this change."""

    body = client.get("/review/case_06_correction").get_data(as_text=True)
    state = service.load("case_06_correction")
    for entity in state["entities"]:
        assert not _offers_undo(_card_html(body, state, entity["entity"]))


@pytest.mark.ui
def test_the_anonymized_card_offers_undo_after_a_correction(client, service):
    """Correcting to another must-anonymize role leaves the entity in the
    Anonymized bucket — the one card type that already had the button."""

    body = client.post(
        "/review/case_01_happy_path/correct_role",
        data={"canonical": "MICHAEL ANTHONY REYES", "role": "witness"},
    ).get_data(as_text=True)
    state = service.load("case_01_happy_path")
    assert _offers_undo(_card_html(body, state, "MICHAEL ANTHONY REYES"))


@pytest.mark.ui
def test_the_kept_visible_card_offers_undo_after_a_correction(client, service):
    """The reported bug, exactly: correcting case 6's witness to a below-boundary
    role moves her out of Anonymized, and until now that was a one-way door."""

    body = client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "lawyer"},
    ).get_data(as_text=True)
    state = service.load("case_06_correction")
    entity = next(e for e in state["entities"] if e["entity"] == "DOROTHY MAE PRESTON")
    assert entity["substituted"] is False, "precondition: she is kept visible now"
    assert _offers_undo(_card_html(body, state, "DOROTHY MAE PRESTON"))


@pytest.mark.ui
def test_the_escalation_card_offers_undo_when_the_engine_re_escalates(client, service):
    """The escalated bucket's reachable history case.

    `PARTY FOUR` reports `{0 first names, 0 surnames}`, so resolving its
    `exhausted_list` escalation gives the assigner nothing to mirror and the engine
    escalates it again as `low_confidence`. The entity is back on an escalation card
    *with* a frame on the undo stack — the clerk's correction achieved nothing and
    without this button there is no way back to the original escalation.
    """

    body = client.post(
        "/review/state_escalation_triad/correct_role",
        data={"canonical": "PARTY FOUR", "role": "witness"},
    ).get_data(as_text=True)
    state = service.load("state_escalation_triad")
    entity = next(e for e in state["entities"] if e["entity"] == "PARTY FOUR")
    assert entity["escalated"] is True, "precondition: the engine re-escalated it"
    assert _offers_undo(_card_html(body, state, "PARTY FOUR"))


@pytest.mark.ui
def test_an_untouched_escalation_card_offers_no_undo(client, service):
    """The other two entities in the triad have no history; only the corrected one does."""

    client.post(
        "/review/state_escalation_triad/correct_role",
        data={"canonical": "PARTY FOUR", "role": "witness"},
    )
    body = client.get("/review/state_escalation_triad").get_data(as_text=True)
    state = service.load("state_escalation_triad")
    assert not _offers_undo(_card_html(body, state, "TAYLOR"))
    assert not _offers_undo(_card_html(body, state, "JORDAN"))


@pytest.mark.ui
def test_the_kept_visible_undo_button_actually_reverts(client, service):
    """Follow the rendered form rather than trusting the route in isolation — the
    2026-07-27 `publish.html` bug was a link and a route drifting apart."""

    body = client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "lawyer"},
    ).get_data(as_text=True)
    state = service.load("case_06_correction")
    card = _card_html(body, state, "DOROTHY MAE PRESTON")

    posted = re.search(r'hx-post="([^"]*/undo)"', card)
    assert posted, "the kept-visible card renders no undo form"
    canonical = re.search(r'name="canonical" value="([^"]*)"', card).group(1)

    response = client.post(posted.group(1), data={"canonical": canonical})
    assert response.status_code == 200
    reverted = next(
        e for e in service.load("case_06_correction")["entities"]
        if e["entity"] == "DOROTHY MAE PRESTON"
    )
    assert reverted["detected_roles"] == ["witness"]
    assert reverted["substituted"] is True
    # And the button is gone again: the stack it popped is empty.
    assert not _offers_undo(
        _card_html(response.get_data(as_text=True), service.load("case_06_correction"),
                   "DOROTHY MAE PRESTON")
    )


@pytest.mark.ui
def test_add_entity_htmx_action_creates_pending_card(client, service):
    # Offset derived from the fixture, not hardcoded — see the note on
    # selection_in() in test_review_service.py.
    document = service.load("case_01_happy_path")["final_document"]
    selection = "Assistant District Attorney"
    start = document.find(selection)
    assert start != -1

    response = client.post(
        "/review/case_01_happy_path/add_entity",
        data={"text": selection, "start": str(start)},
    )
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert selection in body
    assert 'chip--pending' in body


@pytest.mark.ui
def test_approve_htmx_action_marks_approved(client):
    response = client.post(
        "/review/case_01_happy_path/approve",
        data={"clerk": "clerk.demo"},
    )
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "clerk.demo" in body


@pytest.mark.ui
def test_review_page_hides_the_approve_form_while_an_escalation_is_open(client):
    """publish.html must not offer a live Approve form on a case that still has
    an open escalation (case 5 opens with two) — the clerk should see why, not
    a button that then 409s."""

    body = client.get("/review/case_05_escalation").get_data(as_text=True)
    assert 'hx-post="/review/case_05_escalation/approve"' not in body
    assert "still pending" in body


@pytest.mark.ui
def test_approve_route_conflicts_while_an_escalation_is_open(client, service):
    """Server-side gate, independent of the template: even a direct POST must not
    be able to publish over an unresolved escalation, and the case must be left
    unapproved."""

    response = client.post(
        "/review/case_05_escalation/approve",
        data={"clerk": "clerk.demo"},
    )
    assert response.status_code == 409
    assert service.load("case_05_escalation")["status"] != "approved"


@pytest.mark.ui
@pytest.mark.parametrize(
    "path, data",
    [
        ("correct_role", {"canonical": "X", "role": "witness"}),
        ("undo", {"canonical": "X"}),
        ("add_entity", {"text": "X", "start": "0"}),
        ("approve", {"clerk": "clerk.demo"}),
    ],
)
def test_mutation_routes_404_on_an_unknown_case(client, path, data):
    """The GET page handled FileNotFoundError; the four POST routes let it escape
    as a 500 (2026-07-27 code review)."""

    response = client.post(f"/review/case_99_does_not_exist/{path}", data=data)
    assert response.status_code == 404


@pytest.mark.ui
def test_add_entity_rejects_a_non_integer_offset(client):
    response = client.post(
        "/review/case_01_happy_path/add_entity", data={"text": "X", "start": "abc"}
    )
    assert response.status_code == 400


@pytest.mark.ui
@pytest.mark.parametrize("start", ["999999", "-1"])
def test_add_entity_rejects_an_offset_outside_the_document(client, start):
    response = client.post(
        "/review/case_01_happy_path/add_entity",
        data={"text": "NOT IN DOC AT ALL", "start": start},
    )
    assert response.status_code == 400


@pytest.mark.ui
def test_add_entity_rejects_text_that_is_not_at_the_offset(client, service):
    """The offset comes from browser selection math over the rendered pane. If it
    ever drifts, the entity must be refused, not pinned at the wrong span with a
    chip over unrelated words."""

    document = service.load("case_01_happy_path")["final_document"]
    start = document.find("Assistant District Attorney")
    response = client.post(
        "/review/case_01_happy_path/add_entity",
        data={"text": "Assistant District Attorney", "start": str(start + 5)},
    )
    assert response.status_code == 400


@pytest.mark.ui
def test_audit_log_download_is_reachable_by_the_link_in_publish_html(client, service):
    """publish.html offered 'Download audit log' as an <a href> to the POST-only
    approve route, which answered 405 (2026-07-27 code review)."""

    service.approve("case_01_happy_path", "clerk.demo")
    response = client.get("/review/case_01_happy_path/audit")
    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert "attachment" in response.headers.get("Content-Disposition", "")

    payload = json.loads(response.get_data(as_text=True))
    assert payload["case_id"] == "case_01_happy_path"
    assert payload["approved_by"] == "clerk.demo"
    assert payload["approved_at"] is not None


@pytest.mark.ui
def test_audit_log_download_404s_on_an_unknown_case(client):
    assert client.get("/review/case_99_does_not_exist/audit").status_code == 404


@pytest.mark.ui
def test_approved_page_links_to_a_route_that_exists(client, service):
    """Parses the audit-log href out of the rendered page and follows it, so the
    link and the route cannot drift apart again."""

    service.approve("case_01_happy_path", "clerk.demo")
    body = client.get("/review/case_01_happy_path").get_data(as_text=True)
    hrefs = re.findall(r'href="([^"]*audit[^"]*)"', body)
    assert hrefs, "no audit-log link rendered on an approved case"
    for href in hrefs:
        assert client.get(href).status_code == 200, href


@pytest.mark.ui
def test_escalation_triad_renders_three_distinct_colors(client):
    response = client.get("/review/state_escalation_triad")
    body = response.get_data(as_text=True)
    assert "chip--red" in body
    assert "chip--amber" in body
    assert "chip--purple" in body


@pytest.mark.ui
def test_dev_states_lists_every_fixture(client):
    response = client.get("/dev/states")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for fixture_id in review.list_all_fixture_ids():
        assert fixture_id in body


@pytest.mark.ui
def test_metrics_page_renders_with_empty_runs_csv(client, tmp_path, monkeypatch):
    empty_csv = tmp_path / "runs.csv"
    empty_csv.write_text(
        "commit,date,prompt_version,model,leak_role_dep,leak_rest,over_role_dep,over_rest,"
        "autonomous_resolution,tokens_per_document,cost_usd\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(app_module, "RUNS_CSV", empty_csv)
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "No" in response.get_data(as_text=True) or "svg" in response.get_data(as_text=True)


@pytest.mark.ui
def test_metrics_page_renders_svg_with_populated_runs_csv(client, tmp_path, monkeypatch):
    populated_csv = tmp_path / "runs.csv"
    fieldnames = [
        "commit", "date", "prompt_version", "model", "leak_role_dep", "leak_rest",
        "over_role_dep", "over_rest", "autonomous_resolution", "tokens_per_document",
        "cost_usd",
    ]
    with populated_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({
            "commit": "abc123", "date": "2026-07-19", "prompt_version": "p1.0+fs0",
            "model": "anthropic/claude-haiku-4.5",
            "leak_role_dep": "0.0", "leak_rest": "0.0", "over_role_dep": "0.0",
            "over_rest": "0.0", "autonomous_resolution": "0.8", "tokens_per_document": "1200",
            "cost_usd": "0.42",
        })
    monkeypatch.setattr(app_module, "RUNS_CSV", populated_csv)
    response = client.get("/metrics")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "<svg" in body
    assert "$0.42" in body
    assert "anthropic/claude-haiku-4.5" in body


@pytest.mark.ui
def test_queue_filter_by_type(client):
    response = client.get("/?type=Boundary")
    body = response.get_data(as_text=True)
    assert "24-CR-04187" in body  # case_03, a Boundary case
    assert "24-CV-01187" not in body  # case_01, Happy path, filtered out


@pytest.mark.ui
def test_queue_search_empty_results(client):
    response = client.get("/?q=nonexistentsearchterm")
    body = response.get_data(as_text=True)
    assert "No" in body


# --- Phase 3: the startup mode switch ----------------------------------------------


@pytest.mark.ui
def test_the_app_runs_the_pipeline_by_default(tmp_path):
    """`create_app()` with no injected service picks the mode switch's default, which
    is `mock` since P3 — so the queue is served by live pipeline runs, not by files."""

    flask_app = app_module.create_app()
    assert isinstance(
        flask_app.config["REVIEW_SERVICE"], review.MockPipelineReviewService
    )


@pytest.mark.ui
def test_the_mode_switch_can_put_the_fixture_service_back():
    flask_app = app_module.create_app(mode="fixture")
    service = flask_app.config["REVIEW_SERVICE"]
    assert isinstance(service, review.RealReviewService)
    assert not isinstance(service, review.MockPipelineReviewService)


@pytest.mark.mock
def test_a_review_page_renders_from_a_live_pipeline_run(tmp_path):
    """End to end through HTTP with no fixture on disk: the P3 exit criterion as the
    clerk experiences it. The chips, the sidebar buckets and the escalation card all
    come from an artifact that was computed on the way in."""

    service = review.MockPipelineReviewService(
        fixtures_dir=tmp_path / "no-fixtures", state_dir=tmp_path / "state"
    )
    flask_app = app_module.create_app(service)
    flask_app.config["TESTING"] = True
    client = flask_app.test_client()

    response = client.get("/review/case_05_escalation")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "KATIA" in body
    assert "chip--escalated" in body  # the low_confidence card, red per §2
