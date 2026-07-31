"""Tests for `dev/evaluate.py`'s full mode (plan P8, §T.5/§T.6/§T.7).

Basic mode (`test_evaluate.py`) grades one run and prints PASS/FAIL. Full mode adds
what §10 of the design and B.12 ask for on top of that: §T.6's aggregate rates split
by `role_dependent`, N-run orchestration, a `dev/runs.csv` row, a cost table, and the
§T.7 CI gate against `dev/baseline.json`. All of this is exercised in **mock mode**,
which is free and deterministic — the point of these tests is the aggregation and
plumbing, not a model's judgment (that is what a real N=3 Sonnet run is for, and it
costs real money, so it is not something the suite runs automatically).

Written before the implementation, per CLAUDE.md's test-first rule.
"""

from __future__ import annotations

import copy
import csv
import json

import pytest

from dev.evaluate import (
    CASES_DIR,
    aggregate_metrics,
    build_runs,
    entity_outcomes,
    format_rate,
    gate_passes,
    load_baseline,
    main,
    write_runs_csv_row,
)

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def runs():
    return {run.case_id: run for run in build_runs(mode="mock")}


def tampered(run, mutate):
    broken = copy.deepcopy(run)
    mutate(broken.artifact)
    return broken


def find(artifact, canonical):
    return next(e for e in artifact["entities"] if e["entity"] == canonical)


# --- entity_outcomes: one boolean record per key entity ------------------------------


@pytest.mark.mock
def test_entity_outcomes_is_clean_in_mock_mode(runs):
    """MockAgent2 is derived from the key, so every non-escalated entity's outcome
    is correct by construction — nothing here should ever leak or over-redact."""

    outcomes = [o for run in runs.values() for o in entity_outcomes(run)]
    assert outcomes  # not vacuously true
    assert not any(o["leaked"] for o in outcomes)
    assert not any(o["over_redacted"] for o in outcomes)


@pytest.mark.mock
def test_entity_outcomes_excludes_escalated_must_anonymize_entities(runs):
    """Case 5's two entities both escalate in mock mode (KATIA and OKONKWO) — withheld
    by design, not published, so counting them as a leak/non-leak would grade the
    correct behavior. `grade_detailed`'s check 5 already exempts them (existing
    `test_zero_leaks_and_zero_over_redactions` pins escalations == 2 for this case);
    this is the same exemption, for the aggregate rate rather than the message list."""

    case_05 = runs["case_05_escalation"]
    assert all(e.get("escalated") for e in case_05.artifact["entities"])
    assert entity_outcomes(case_05) == []


@pytest.mark.mock
def test_entity_outcomes_reports_role_dependent_and_verdict(runs):
    """Case 3's self-represented defendant is `role_dependent: true`; case 1's
    defendant is not. Both are must-anonymize."""

    case_03 = runs["case_03_boundary_self_represented"]
    (outcome,) = entity_outcomes(case_03)
    assert outcome == {
        "role_dependent": True,
        "must_anonymize": True,
        "leaked": False,
        "over_redacted": False,
    }


def test_entity_outcomes_flags_a_leak(runs):
    def leak(artifact):
        entity = find(artifact, "MICHAEL ANTHONY REYES")
        artifact["final_document"] = artifact["final_document"].replace(
            entity["substitute"], "MICHAEL ANTHONY REYES"
        )

    outcomes = entity_outcomes(tampered(runs["case_01_happy_path"], leak))
    reyes = next(o for o in outcomes if o["must_anonymize"])
    # MICHAEL ANTHONY REYES is entity index 0 in this case; MARCUS KOWALSKI is the
    # other must-anonymize entity and is untouched by the tamper.
    assert any(o["leaked"] for o in outcomes)


def test_entity_outcomes_flags_an_over_redaction(runs):
    def over_redact(artifact):
        artifact["final_document"] = artifact["final_document"].replace(
            "MALCOLM HARTLEY", "Gerald Pemberton"
        )
        entity = find(artifact, "MALCOLM HARTLEY")
        entity["substitute"] = "Gerald Pemberton"
        entity["substituted"] = True

    outcomes = entity_outcomes(tampered(runs["case_04_boundary_signature"], over_redact))
    assert any(o["over_redacted"] for o in outcomes)


# --- aggregate_metrics: §T.6 rates, split by role_dependent ---------------------------


@pytest.mark.mock
def test_aggregate_metrics_is_all_zero_in_mock_mode(runs):
    metrics = aggregate_metrics(list(runs.values()))

    for key in ("leak_role_dep", "leak_rest", "over_role_dep", "over_rest"):
        assert metrics[key]["numerator"] == 0, key
        assert metrics[key]["denominator"] > 0, key
        assert metrics[key]["rate"] == 0.0, key


@pytest.mark.mock
def test_aggregate_metrics_role_dependent_split_matches_the_keys(runs):
    """The denominators are a partition of every graded must-anonymize /
    must-not-touch entity by its key's own `role_dependent` flag — computed
    independently here, from the answer keys, rather than copying evaluate.py's
    counting logic."""

    role_dependent_must_anon = 0
    rest_must_anon = 0
    role_dependent_touch = 0
    rest_touch = 0
    for run in runs.values():
        for gold in run.key_entities:
            entity = next(
                (e for e in run.artifact["entities"] if e["entity"] == gold["canonical"]), None
            )
            if entity is None:
                continue
            if gold["verdict"] == "must-anonymize":
                if entity.get("escalated"):
                    continue
                if gold.get("role_dependent"):
                    role_dependent_must_anon += 1
                else:
                    rest_must_anon += 1
            else:
                if gold.get("role_dependent"):
                    role_dependent_touch += 1
                else:
                    rest_touch += 1

    metrics = aggregate_metrics(list(runs.values()))
    assert metrics["leak_role_dep"]["denominator"] == role_dependent_must_anon
    assert metrics["leak_rest"]["denominator"] == rest_must_anon
    assert metrics["over_role_dep"]["denominator"] == role_dependent_touch
    assert metrics["over_rest"]["denominator"] == rest_touch


@pytest.mark.mock
def test_aggregate_metrics_autonomous_resolution_and_tokens(runs):
    all_runs = list(runs.values())
    metrics = aggregate_metrics(all_runs)

    total = sum(len(r.artifact["entities"]) for r in all_runs)
    escalated = sum(1 for r in all_runs for e in r.artifact["entities"] if e.get("escalated"))
    assert escalated == 2  # case 5, and only case 5 (KATIA + OKONKWO)
    assert metrics["autonomous_resolution"] == pytest.approx((total - escalated) / total)

    tokens = [r.artifact.get("tokens", {}).get("total", 0) for r in all_runs]
    assert metrics["tokens_per_document"] == pytest.approx(sum(tokens) / len(tokens))


def test_aggregate_metrics_of_no_runs_is_zero_not_an_error():
    metrics = aggregate_metrics([])
    assert metrics["leak_role_dep"] == {"numerator": 0, "denominator": 0, "rate": 0.0}
    assert metrics["autonomous_resolution"] == 0.0
    assert metrics["tokens_per_document"] == 0.0


def test_format_rate():
    # ASCII on purpose, like print_report's separators (review.py's Windows-console note):
    # a middle dot renders as "?" on the demo machine's cp1252 console.
    assert format_rate({"numerator": 1, "denominator": 51, "rate": 1 / 51}) == "1/51 (2%)"
    assert format_rate({"numerator": 0, "denominator": 9, "rate": 0.0}) == "0/9 (0%)"


# --- dev/runs.csv row -----------------------------------------------------------------


def test_write_runs_csv_row_appends_one_row_matching_the_header(tmp_path):
    runs_csv = tmp_path / "runs.csv"
    header = (
        "commit,date,prompt_version,model,leak_role_dep,leak_rest,over_role_dep,over_rest,"
        "autonomous_resolution,tokens_per_document,cost_usd\n"
    )
    runs_csv.write_text(header, encoding="utf-8", newline="")

    metrics = aggregate_metrics([])  # all zero, shape is what's under test
    write_runs_csv_row(
        metrics, prompt_version="p1.0+fs0", model="anthropic/claude-sonnet-4.6",
        runs_csv=runs_csv, cost_usd=1.787,
    )

    with runs_csv.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 1
    row = rows[0]
    assert set(row.keys()) == set(header.strip().split(","))
    assert row["prompt_version"] == "p1.0+fs0"
    assert row["model"] == "anthropic/claude-sonnet-4.6"
    assert row["leak_role_dep"] == "0.0"
    assert row["cost_usd"] == "1.787"


def test_write_runs_csv_row_defaults_cost_to_zero(tmp_path):
    """A mock/fixture run makes no real calls and genuinely costs nothing — the
    caller should not have to invent a number to pass in."""

    runs_csv = tmp_path / "runs.csv"
    metrics = aggregate_metrics([])
    write_runs_csv_row(metrics, prompt_version="mock", model="mock", runs_csv=runs_csv)

    with runs_csv.open(newline="", encoding="utf-8") as f:
        row = next(csv.DictReader(f))
    assert row["cost_usd"] == "0.0"


def test_write_runs_csv_row_writes_the_header_when_the_file_does_not_exist(tmp_path):
    runs_csv = tmp_path / "runs.csv"
    metrics = aggregate_metrics([])
    write_runs_csv_row(metrics, prompt_version="p1.0+fs0", model="mock", runs_csv=runs_csv)

    with runs_csv.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1


# --- dev/baseline.json gate (§T.7) ----------------------------------------------------


def test_load_baseline_returns_none_when_unseeded(tmp_path):
    """No invented number: an absent file is a real, distinct state — the mechanism
    exists, but nobody has accepted a Sonnet run's leak rate as the bar yet."""

    assert load_baseline(tmp_path / "does-not-exist.json") is None


def test_load_baseline_reads_a_seeded_file(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"role_dep_leak_rate": 0.02}), encoding="utf-8")
    assert load_baseline(path) == {"role_dep_leak_rate": 0.02}


def test_gate_passes_when_at_or_below_baseline():
    metrics = {"leak_role_dep": {"numerator": 1, "denominator": 50, "rate": 0.02}}
    assert gate_passes(metrics, {"role_dep_leak_rate": 0.02}) is True
    assert gate_passes(metrics, {"role_dep_leak_rate": 0.05}) is True


def test_gate_fails_when_above_baseline():
    metrics = {"leak_role_dep": {"numerator": 2, "denominator": 50, "rate": 0.04}}
    assert gate_passes(metrics, {"role_dep_leak_rate": 0.02}) is False


# --- CLI: --full ------------------------------------------------------------------


@pytest.mark.mock
def test_cli_full_mode_prints_metrics_and_writes_a_runs_csv_row(tmp_path, capsys):
    runs_csv = tmp_path / "runs.csv"
    exit_code = main(
        [
            "--cases", "all", "--mode", "mock", "--no-write",
            "--full", "--n", "2", "--runs-csv", str(runs_csv),
        ]
    )
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "leak_role_dep" in output
    assert "tokens_per_document" in output
    assert runs_csv.exists()
    with runs_csv.open(newline="", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 1


@pytest.mark.mock
def test_cli_full_mode_gate_without_a_baseline_is_a_named_refusal(tmp_path):
    """Seeding dev/baseline.json is Gabriel's call (plan Appendix E item 3) — the gate
    must not silently pass (that would look like a check that ran and cleared) or
    silently fail (that would block on a number nobody chose). A distinct exit code
    says which."""

    runs_csv = tmp_path / "runs.csv"
    baseline = tmp_path / "baseline.json"
    exit_code = main(
        [
            "--cases", "all", "--mode", "mock", "--no-write",
            "--full", "--gate", "--n", "1",
            "--runs-csv", str(runs_csv), "--baseline", str(baseline),
        ]
    )
    assert exit_code == 3


@pytest.mark.mock
def test_cli_full_mode_gate_passes_at_baseline(tmp_path):
    runs_csv = tmp_path / "runs.csv"
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"role_dep_leak_rate": 1.0}), encoding="utf-8")

    exit_code = main(
        [
            "--cases", "all", "--mode", "mock", "--no-write",
            "--full", "--gate", "--n", "1",
            "--runs-csv", str(runs_csv), "--baseline", str(baseline),
        ]
    )
    assert exit_code == 0


@pytest.mark.mock
def test_cli_full_mode_gate_fails_when_leak_rate_exceeds_baseline(tmp_path):
    """Verified to bite: a baseline of 0.0 means any tampered leak trips it, since
    mock mode's own leak rate is genuinely zero."""

    runs_csv = tmp_path / "runs.csv"
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"role_dep_leak_rate": -1.0}), encoding="utf-8")

    exit_code = main(
        [
            "--cases", "all", "--mode", "mock", "--no-write",
            "--full", "--gate", "--n", "1",
            "--runs-csv", str(runs_csv), "--baseline", str(baseline),
        ]
    )
    assert exit_code == 1


# --- Recording safety ------------------------------------------------------------------
#
# A live `dev/evaluate.py` run used to record every call by default (`review.run_corpus`'s
# own `record=True` default), straight into `dev/recordings/<case_id>/` — the committed
# tier-L3 replay fixtures. Fine for a deliberate "this is our new accepted baseline" run
# (how P5/P6 built the committed set); dangerous for `--full`'s repeated grading runs,
# which would silently overwrite them on every invocation. Found by actually running a
# live `--full` pass and diffing `dev/recordings/` afterward. `build_runs`/the CLI now
# default to *not* recording; `--record` opts in explicitly.


def test_build_runs_does_not_record_by_default(monkeypatch):
    import review

    captured = {}

    def fake_run_corpus(*args, **kwargs):
        captured.update(kwargs)
        return {case_id: {} for case_id, *_ in review.load_corpus(CASES_DIR)}

    monkeypatch.setattr(review, "run_corpus", fake_run_corpus)
    build_runs(mode="mock")

    assert captured.get("record") is not True


def test_cli_record_flag_forwards_to_run_corpus(monkeypatch):
    captured = {}
    real_run_corpus = None

    import review

    def spy_run_corpus(*args, **kwargs):
        captured.update(kwargs)
        return real_run_corpus(*args, **kwargs)

    real_run_corpus = review.run_corpus
    monkeypatch.setattr(review, "run_corpus", spy_run_corpus)

    main(["--cases", "all", "--mode", "mock", "--no-write", "--record"])

    assert captured.get("record") is True


def test_cli_without_record_flag_does_not_record(monkeypatch):
    captured = {}
    real_run_corpus = None

    import review

    def spy_run_corpus(*args, **kwargs):
        captured.update(kwargs)
        return real_run_corpus(*args, **kwargs)

    real_run_corpus = review.run_corpus
    monkeypatch.setattr(review, "run_corpus", spy_run_corpus)

    main(["--cases", "all", "--mode", "mock", "--no-write"])

    assert captured.get("record") is not True
