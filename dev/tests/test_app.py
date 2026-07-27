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
        "commit,date,prompt_version,leak_role_dep,leak_rest,over_role_dep,over_rest,"
        "autonomous_resolution,tokens_per_document\n",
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
        "commit", "date", "prompt_version", "leak_role_dep", "leak_rest",
        "over_role_dep", "over_rest", "autonomous_resolution", "tokens_per_document",
    ]
    with populated_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({
            "commit": "abc123", "date": "2026-07-19", "prompt_version": "p1.0+fs0",
            "leak_role_dep": "0.0", "leak_rest": "0.0", "over_role_dep": "0.0",
            "over_rest": "0.0", "autonomous_resolution": "0.8", "tokens_per_document": "1200",
        })
    monkeypatch.setattr(app_module, "RUNS_CSV", populated_csv)
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "<svg" in response.get_data(as_text=True)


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
