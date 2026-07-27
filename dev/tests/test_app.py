"""Flask test-client frontend tests (plan v1.7, P1.4 / §T.3 "frontend (ui)" block).

Test-first per CLAUDE.md: written before app.py exists. Marker `ui`, no key needed.
Every test builds its own app via app.create_app(service) pointed at an isolated
FixtureReviewService (tmp_path state dir) so tests never touch dev/review_state/.
"""

import csv
import json

import pytest

import app as app_module
import review


@pytest.fixture
def service(tmp_path):
    return review.FixtureReviewService(state_dir=tmp_path)


@pytest.fixture
def client(service):
    flask_app = app_module.create_app(service)
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


@pytest.mark.ui
def test_queue_page_returns_200_and_lists_cases(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for case_id in review.list_case_ids():
        view = review.present(review.FixtureReviewService().load(case_id))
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
def test_correction_on_five_mention_fixture_updates_all_five_chips(client):
    response = client.post(
        "/review/case_06_correction/correct_role",
        data={"canonical": "DOROTHY MAE PRESTON", "role": "family_member"},
    )
    body = response.get_data(as_text=True)
    for occurrence in range(5):
        assert f'id="entity-0-{occurrence}"' in body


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
def test_add_entity_htmx_action_creates_pending_card(client):
    # Offset derived from the fixture, not hardcoded — see the note on
    # selection_in() in test_review_service.py.
    document = review.FixtureReviewService().load("case_01_happy_path")["final_document"]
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
