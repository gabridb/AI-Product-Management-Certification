"""Tests for dev/evaluate.py — basic mode (plan P3, §T.5).

Two tiers in one file, because they are two views of the same object:

* **L2 (`mock`)** — the phase's exit criterion. The full pipeline over all 7 cases in
  mock mode must report 7/7 PASS with the §T.4 property checks. Any failure here is
  an *orchestration* bug by construction: the mocks are derived from the keys, so
  there is no model to blame.
* **L1 (`unit`)** — the grader itself, tested the only way a grader can be: by
  breaking an artifact one property at a time and asserting the corresponding check
  fires. A green evaluator that cannot fail is worth nothing; each of these was
  confirmed to pass before the tamper and fail after.

Written before dev/evaluate.py existed, per CLAUDE.md's test-first rule.
"""

import json

import pytest

from dev.evaluate import build_runs, evaluate, grade, main

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def runs():
    return {run.case_id: run for run in build_runs(mode="mock")}


def tampered(run, mutate):
    """A copy of a case run whose artifact has been broken in exactly one way."""

    import copy

    broken = copy.deepcopy(run)
    mutate(broken.artifact)
    return broken


def find(artifact, canonical):
    return next(e for e in artifact["entities"] if e["entity"] == canonical)


# --- L2: the exit criterion ---------------------------------------------------------


@pytest.mark.mock
def test_mock_mode_reports_seven_of_seven(capsys):
    """`python dev/evaluate.py --cases all --mode mock` -> 7/7 PASS, exit 0."""

    exit_code = main(["--cases", "all", "--mode", "mock", "--no-write"])
    output = capsys.readouterr().out

    assert exit_code == 0, output
    assert "7/7 cases PASS" in output
    assert "FAIL" not in output


@pytest.mark.mock
def test_every_case_passes_every_property_check(runs):
    """§T.4 1-6, per document, with the divergence text as the failure message."""

    for case_id, run in runs.items():
        assert grade(run) == [], f"{case_id}: {grade(run)}"


@pytest.mark.mock
def test_the_run_covers_all_seven_cases_and_eight_documents(runs):
    assert len(runs) == 8  # the learning pair is two documents behind one key
    assert len({run.case_id.removesuffix("_a").removesuffix("_b") for run in runs.values()}) == 7


@pytest.mark.mock
def test_zero_leaks_and_zero_over_redactions(runs):
    report = evaluate(runs=list(runs.values()))

    assert report["totals"]["leaks"] == 0
    assert report["totals"]["over_redactions"] == 0
    assert report["totals"]["escalations"] == 2  # case 5, and only case 5


@pytest.mark.mock
def test_artifacts_are_written_under_their_run_id(tmp_path, runs):
    report = evaluate(runs=list(runs.values()), out_dir=tmp_path)

    written = sorted(p.name for p in (tmp_path / report["run_id"]).glob("*.json"))
    assert written == sorted(f"{case_id}.json" for case_id in runs)
    for path in (tmp_path / report["run_id"]).glob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))  # parses, and is the artifact


# --- L1: the grader can fail --------------------------------------------------------


def test_a_leaked_party_is_reported(runs):
    """The failure the whole product exists to prevent: a must-anonymize party whose
    real name survives into the published document."""

    def leak(artifact):
        entity = find(artifact, "MICHAEL ANTHONY REYES")
        artifact["final_document"] = artifact["final_document"].replace(
            entity["substitute"], "MICHAEL ANTHONY REYES"
        )

    divergences = grade(tampered(runs["case_01_happy_path"], leak))

    assert any("leak" in d and "MICHAEL ANTHONY REYES" in d for d in divergences), divergences


def test_a_leaked_variant_alone_is_still_a_leak(runs):
    """§T.6: all mentions covered or it counts as leaked. One surviving short form is
    the exact case generous matching would otherwise wave through."""

    def leak_one_variant(artifact):
        entity = find(artifact, "MICHAEL ANTHONY REYES")
        from core.substitutes import variant_map

        forms = variant_map(
            entity["entity"], entity["variants"], entity["structure"],
            entity["title"], entity["substitute"],
        )
        artifact["final_document"] = artifact["final_document"].replace(
            forms["Mr. Reyes"], "Mr. Reyes", 1
        )

    divergences = grade(tampered(runs["case_01_happy_path"], leak_one_variant))

    assert any("leak" in d for d in divergences), divergences


def test_an_over_redacted_judge_is_reported(runs):
    """The other side of the boundary: a must-not-touch name that was altered."""

    def over_redact(artifact):
        artifact["final_document"] = artifact["final_document"].replace(
            "MALCOLM HARTLEY", "Gerald Pemberton"
        )
        entity = find(artifact, "MALCOLM HARTLEY")
        entity["substitute"] = "Gerald Pemberton"
        entity["substituted"] = True

    divergences = grade(tampered(runs["case_04_boundary_signature"], over_redact))

    assert any("over-redaction" in d and "MALCOLM HARTLEY" in d for d in divergences), divergences


def test_a_misclassified_role_is_reported(runs):
    def misclassify(artifact):
        find(artifact, "MALCOLM HARTLEY")["detected_roles"] = ["witness"]

    divergences = grade(tampered(runs["case_04_boundary_signature"], misclassify))

    assert any("role" in d and "MALCOLM HARTLEY" in d for d in divergences), divergences


def test_an_entity_the_key_does_not_list_is_an_error_not_noise(runs):
    """B.6's rule, fixed 2026-07-27: keys are exhaustive over named entities, so an
    emitted extra is a defect. Before that rule this was silently ignored."""

    def add_extra(artifact):
        extra = json.loads(json.dumps(artifact["entities"][0]))
        extra["entity"] = "SOMEONE ELSE ENTIRELY"
        extra["substitute"] = None
        extra["substituted"] = False
        extra["variants"] = []
        artifact["entities"].append(extra)

    divergences = grade(tampered(runs["case_02_reproducibility"], add_extra))

    assert any("not in the answer key" in d for d in divergences), divergences


def test_a_missed_entity_is_reported(runs):
    def drop(artifact):
        entity = find(artifact, "HELEN BRENNAN")
        artifact["final_document"] = artifact["final_document"].replace(
            entity["substitute"], "HELEN BRENNAN"
        )
        artifact["entities"].remove(entity)

    divergences = grade(tampered(runs["case_06_correction"], drop))

    assert any("HELEN BRENNAN" in d and "not detected" in d for d in divergences), divergences


def test_an_escalation_count_mismatch_is_reported(runs):
    """Case 5 must escalate exactly once; an agent that resolves it silently has
    anonymized a minor on a guess, which is precisely what the escalation is for."""

    def resolve_silently(artifact):
        entity = find(artifact, "KATIA")
        entity["escalated"] = False
        entity["escalation"] = None
        artifact["escalations"] = []

    divergences = grade(tampered(runs["case_05_escalation"], resolve_silently))

    assert any("escalation" in d for d in divergences), divergences


def test_a_required_tool_call_that_never_happened_is_reported(runs):
    """`required_tool_calls` is the half with teeth: case 4's judge is only identified
    in the signature block, so an agent that classifies him without ever searching did
    not read the evidence — it guessed and happened to be right."""

    def skip_the_search(artifact):
        for entity in artifact["entities"]:
            entity["tool_calls"] = []

    divergences = grade(tampered(runs["case_04_boundary_signature"], skip_the_search))

    assert any("required" in d and "search_in_document" in d for d in divergences), divergences


def test_a_forbidden_tool_call_is_reported(runs):
    """The other half. Case 5 must reach its escalation through `confidence: "low"`,
    which is what the pipeline escalates on (design v2.5) — reaching for
    `escalate_to_human` instead bypasses the mechanism the product is built around,
    and would pass a check that only counted escalations."""

    def reach_for_the_tool(artifact):
        artifact["entities"][0]["tool_calls"] = ["escalate_to_human"]

    divergences = grade(tampered(runs["case_05_escalation"], reach_for_the_tool))

    assert any("forbidden" in d and "escalate_to_human" in d for d in divergences), divergences


def test_an_extra_tool_call_is_not_a_divergence(runs):
    """The change of shape, and the reason for it (2026-07-29).

    Exact-set equality graded the model's *path*. Five live runs of the same corpus
    produced four different tool-call profiles and byte-identical published documents
    every time — case 2 searched once in one run and three times in the next and
    published the same bytes, and case 3 passed on one run and failed on the next.
    A grade that alternates while the product does not is not measuring the product.
    So a tool that is neither required nor forbidden is simply allowed.
    """

    def search_as_well(artifact):
        artifact["entities"][0]["tool_calls"] = ["search_in_document", "lookup_registry"]

    divergences = grade(tampered(runs["case_03_boundary_self_represented"], search_as_well))

    assert not any("tool" in d for d in divergences), divergences


def test_a_collateral_edit_to_the_document_is_reported(runs):
    """§T.4.4 — remove every entity mention from input and output and the remainder
    must be identical. This is what catches a replacement engine that reached past
    the name it was asked about."""

    def edit_elsewhere(artifact):
        assert "The Court" in artifact["final_document"]
        artifact["final_document"] = artifact["final_document"].replace(
            "The Court", "The Tribunal", 1
        )

    divergences = grade(tampered(runs["case_01_happy_path"], edit_elsewhere))

    assert any("outside the entity mentions" in d for d in divergences), divergences


def test_a_surface_form_the_key_omits_is_not_a_collateral_edit(runs):
    """The check masks both sides with the *same* forms, or it grades the key.

    An agent may legitimately report a form the key does not list — case 1's key gives
    RENATA IBARRA no variants, and "Judge RENATA IBARRA" is in the document. Masking
    the source with the key's forms and the output with the agent's left the word
    "Judge" standing on one side and blanked on the other, so §T.4.4 fired on six of
    the eight documents in P6's first live run while the two texts were in fact
    character-identical outside the mentions. A grader that cannot be satisfied by
    correct behavior gets switched off.
    """

    def find_a_longer_form(artifact):
        entity = find(artifact, "RENATA IBARRA")
        assert "Judge RENATA IBARRA" in artifact["final_document"]
        entity["variants"] = [*entity.get("variants", []), "Judge RENATA IBARRA"]

    divergences = grade(tampered(runs["case_01_happy_path"], find_a_longer_form))

    assert not any("outside the entity mentions" in d for d in divergences), divergences


def test_a_dropped_mention_is_reported(runs):
    """§T.4.3 — one substitute per entity, at *every* mention. A substitution applied
    to three of four occurrences leaves the fourth as a leak, so the mention count
    has to be checked, not just the presence of the substitute."""

    def drop_one_mention(artifact):
        entity = find(artifact, "MICHAEL ANTHONY REYES")
        entity["positions"] = entity["positions"][:-1]

    divergences = grade(tampered(runs["case_01_happy_path"], drop_one_mention))

    assert any("mention" in d for d in divergences), divergences


def test_an_artifact_that_violates_b7_is_reported(runs):
    def corrupt(artifact):
        artifact["entities"][0]["confidence"] = "maybe"

    divergences = grade(tampered(runs["case_02_reproducibility"], corrupt))

    assert any("B.7" in d for d in divergences), divergences


# --- CLI --------------------------------------------------------------------------


def test_cli_refuses_a_live_run_it_has_no_key_for():
    """Since P6 every mode is a real code path, so this no longer asserts "not built
    yet" — it asserts the one thing a live run can be missing. Exit 2 with the named
    error, not a traceback and not a silent fall back to the mocks: a green evaluation
    against roles no model decided is the failure this refusal exists to prevent.

    (The autouse `_isolate_env_file` fixture is what makes this test honest. Before P6
    it blocked only the `.env` file, and this test — then expecting a refusal — picked
    up a stray shell variable and sent a real request from the suite.)"""

    assert main(["--cases", "all", "--mode", "live"]) == 2


def test_cli_rejects_a_mode_that_is_not_a_mode():
    with pytest.raises(SystemExit):
        main(["--cases", "all", "--mode", "turbo"])


def test_cli_accepts_a_case_subset(capsys):
    exit_code = main(["--cases", "case_05_escalation", "--mode", "mock", "--no-write"])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "1/1 cases PASS" in output
    assert "case_01_happy_path" not in output


def test_cli_rejects_an_unknown_case():
    with pytest.raises(SystemExit):
        main(["--cases", "case_99_nonexistent", "--mode", "mock", "--no-write"])
