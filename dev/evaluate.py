"""The evaluator — basic mode (plan P3, §T.5).

Reads B.7 results artifacts and grades them against `answer_key.json`. **It never
calls an LLM**: the artifact is the only input, which is what lets the same grader
score a mock run, a replay run and a live run without changing.

Basic mode (this file today) prints per-case PASS/FAIL with the first divergence and
exits non-zero on any failure. Full mode (P8) adds N=3 orchestration, the §T.6
aggregate metrics split by `role_dependent`, the `dev/runs.csv` row and the §T.7 gate.

The ten checks, and why each one is here rather than being obvious:

1. **B.7 validity** — the contract the UI and the evaluator both read.
2. **Entity coverage** — keys are exhaustive over named entities (B.6, fixed
   2026-07-27), so a name the key omits is an error, not noise; before that rule,
   captioned parties could sit untracked and a leak on them was undetectable.
3. **Role** — skipped for an escalated entity in a case whose key declares
   `grading: "role_not_graded_when_escalated"`: that document deliberately leaves the
   role unresolvable, so grading it would mark a correctly-escalating agent wrong.
4. **Verdict** — must-anonymize gets substituted, must-not-touch does not.
5. **No leak** (§T.4.1) — *any* surviving mention of *any* variant counts, under §T.6
   generous matching, because "mostly anonymized" is not anonymized.
6. **Intact** (§T.4.2) — the other side of the boundary: over-redaction.
7. **Every mention covered** (§T.4.3) — the substitution reached all of them, not
   three of four. This is the check that turns a partial replacement into a failure
   rather than a near-miss.
8. **Nothing else touched** (§T.4.4) — blank out every entity mention on both sides
   and the remainder must be byte-identical.
9. **Escalations** (§T.4.5) — count and categories, against `expected_behavior`.
10. **Tool calls** — exact set; `[]` means none is allowed (P0's pinned semantics).

An L2 failure is an **orchestration** bug by construction: in mock mode the agents
are derived from the keys, so there is no model to blame.

CLI: `python dev/evaluate.py --cases all --mode mock`
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from core.pipeline import current_commit, new_run_id, write_artifact  # noqa: E402
from core.registry import CostTrace, normalize  # noqa: E402
from core.replace import apply_replacements, entity_forms, find_entity_positions  # noqa: E402
from core.rules import dominant_role  # noqa: E402
from core.schemas import validate_results_artifact  # noqa: E402
from review import load_corpus  # noqa: E402

CASES_DIR = REPO_ROOT / "dev" / "cases"
RUNS_RAW_DIR = REPO_ROOT / "dev" / "runs_raw"
RUNS_CSV = REPO_ROOT / "dev" / "runs.csv"
BASELINE_PATH = REPO_ROOT / "dev" / "baseline.json"

MASK = "\x00"


@dataclass
class CaseRun:
    """One document's artifact, next to everything needed to grade it."""

    case_id: str
    artifact: dict
    answer_key: dict
    document: str
    document_tag: str | None = None

    @property
    def case(self) -> str:
        """The case this document belongs to (the learning pair has two)."""

        return self.case_id[:-2] if self.document_tag else self.case_id

    @property
    def key_entities(self) -> list[dict]:
        return [
            entity
            for entity in self.answer_key["entities"]
            if self.document_tag is None or entity.get("document") == self.document_tag
        ]

    @property
    def expected_behavior(self) -> dict:
        behavior = self.answer_key.get("expected_behavior") or {}
        if self.document_tag is None:
            return behavior
        return (behavior.get("by_document") or {}).get(self.document_tag, behavior)


# --- Matching (§T.6) ----------------------------------------------------------------


def survives(document: str, name: str) -> bool:
    """Is `name` still present in `document`, under §T.6 normalization?

    Word-bounded so a surname is not "found" inside a longer word — a leak check that
    fires on substrings would cry wolf on every document and get switched off.
    """

    needle = normalize(name)
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", normalize(document)) is not None


def matches_gold(predicted: str, gold: dict) -> bool:
    """§T.6 generous match: normalized token set ⊆ the gold canonical's tokens, or
    equal to any gold variant."""

    predicted_tokens = set(normalize(predicted).split())
    if predicted_tokens and predicted_tokens <= set(normalize(gold["canonical"]).split()):
        return True
    return any(normalize(predicted) == normalize(v) for v in gold.get("variants") or [])


def mask_mentions(text: str, forms: list[str]) -> str:
    """Every listed surface form replaced by one sentinel char, longest first."""

    return apply_replacements(text, {form: MASK for form in forms if form})


# --- The grader ---------------------------------------------------------------------


def grade(run: CaseRun) -> list[str]:
    """Every divergence between this artifact and its answer key. `[]` means PASS."""

    return [message for _, message in grade_detailed(run)]


def grade_detailed(run: CaseRun) -> list[tuple[str, str]]:
    """`(code, message)` per divergence.

    The code is what the metrics count, so rewording a message can never move a leak
    rate — which matters once `dev/runs.csv` starts carrying those numbers across
    commits (B.12, P8).
    """

    divergences: list[tuple[str, str]] = []
    artifact = run.artifact
    document = artifact.get("final_document") or ""
    by_canonical = {entity["entity"]: entity for entity in artifact.get("entities", [])}

    # 1. B.7 validity
    for error in validate_results_artifact(artifact):
        divergences.append(("contract", f"B.7 contract: {error}"))

    # 2. Entity coverage, both directions
    for gold in run.key_entities:
        if gold["canonical"] not in by_canonical:
            divergences.append(
                ("not_detected", f"{gold['canonical']}: in the answer key but not detected")
            )
    gold_canonicals = {gold["canonical"] for gold in run.key_entities}
    for entity in artifact.get("entities", []):
        if entity["entity"] in gold_canonicals:
            continue
        if any(matches_gold(entity["entity"], gold) for gold in run.key_entities):
            continue
        divergences.append(
            (
                "unlisted",
                f"{entity['entity']}: emitted but not in the answer key — keys are "
                f"exhaustive over named entities (B.6)",
            )
        )

    grading = run.expected_behavior.get("grading")

    for gold in run.key_entities:
        entity = by_canonical.get(gold["canonical"])
        if entity is None:
            continue
        canonical = gold["canonical"]
        forms = [canonical, *(gold.get("variants") or [])]
        escalated = bool(entity.get("escalated"))

        # 3. Role
        if not (escalated and grading == "role_not_graded_when_escalated"):
            role = dominant_role(entity.get("detected_roles") or [])
            if role != gold["role"]:
                divergences.append(
                    ("role", f"{canonical}: role {role!r}, answer key says {gold['role']!r}")
                )

        if gold["verdict"] == "must-anonymize":
            if escalated:
                # Waiting on a human: not substituted by design, and not published.
                # Grading this as a leak would punish exactly the right behavior.
                continue

            # 4. Verdict
            if not entity.get("substituted"):
                divergences.append(
                    ("verdict", f"{canonical}: must-anonymize but was not substituted")
                )

            # 5. Leak
            leaked = [form for form in forms if survives(document, form)]
            if leaked:
                divergences.append(
                    (
                        "leak",
                        f"{canonical}: leak — {', '.join(repr(f) for f in leaked)} still in "
                        f"final_document",
                    )
                )

            # 7. Every mention covered, not most of them
            expected_mentions = len(find_entity_positions(run.document, forms))
            actual_mentions = len(find_entity_positions(document, entity_forms(entity)))
            if actual_mentions != expected_mentions:
                divergences.append(
                    (
                        "leak",
                        f"{canonical}: {actual_mentions} substituted mention(s) in the output "
                        f"but {expected_mentions} in the source — a mention was missed",
                    )
                )
            if len(entity.get("positions") or []) != expected_mentions:
                divergences.append(
                    (
                        "mentions",
                        f"{canonical}: {len(entity.get('positions') or [])} recorded "
                        f"position(s) for {expected_mentions} mention(s)",
                    )
                )
        else:
            # 4/6. Over-redaction
            if entity.get("substituted"):
                divergences.append(
                    (
                        "over_redaction",
                        f"{canonical}: over-redaction — must-not-touch but was substituted",
                    )
                )
            altered = [form for form in forms if form not in document]
            if altered:
                divergences.append(
                    (
                        "over_redaction",
                        f"{canonical}: over-redaction — {', '.join(repr(f) for f in altered)} "
                        f"no longer appears intact in final_document",
                    )
                )

    # 8. Nothing outside the entity mentions changed
    #
    # One list of forms, applied to both sides — which is the whole content of the
    # check, and was not what it did. Masking the source with the key's forms and the
    # output with the agent's graded the key instead: an agent that reports a surface
    # form the key omits (case 1's key gives RENATA IBARRA no variants, and "Judge
    # RENATA IBARRA" is in the text) left a word standing on one side and blanked on
    # the other, and §T.4.4 fired on six of eight documents whose remainders were in
    # fact character-identical (P6, 2026-07-29).
    #
    # The union costs nothing it was protecting. A substitute form occurs nowhere in
    # the source, and a real form of a substituted entity must occur nowhere in the
    # output — if it does, that is the leak check's finding and not this one's.
    mask_forms = (
        [
            form
            for gold in run.key_entities
            for form in [gold["canonical"], *(gold.get("variants") or [])]
        ]
        + [
            form
            for entity in artifact.get("entities", [])
            for form in [entity.get("entity", ""), *(entity.get("variants") or [])]
        ]
        + [form for entity in artifact.get("entities", []) for form in entity_forms(entity)]
    )
    source_masked = mask_mentions(run.document, mask_forms)
    output_masked = mask_mentions(document, mask_forms)
    if source_masked != output_masked:
        divergences.append(
            (
                "collateral",
                "the document changed outside the entity mentions — masking every mention "
                "on both sides must leave identical text (T.4.4)",
            )
        )

    # 9. Escalations
    expected_count = int(run.expected_behavior.get("escalations", 0))
    actual = [
        (entity["entity"], (entity.get("escalation") or {}).get("category"))
        for entity in artifact.get("entities", [])
        if entity.get("escalated")
    ]
    if len(actual) != expected_count:
        divergences.append(
            (
                "escalations",
                f"escalations: {len(actual)} "
                f"({', '.join(f'{n}/{c}' for n, c in actual) or 'none'}), "
                f"answer key expects {expected_count}",
            )
        )
    expected_categories = run.expected_behavior.get("escalation_categories")
    if expected_categories is not None:
        if sorted(category for _, category in actual) != sorted(expected_categories):
            divergences.append(
                (
                    "escalations",
                    f"escalation categories: {sorted(c for _, c in actual)}, answer key "
                    f"expects {sorted(expected_categories)}",
                )
            )

    # 10. Tool calls — two relations, not one exact set (revised 2026-07-29)
    #
    # This was set equality, and set equality graded the model's *path*. Five live runs
    # of the same corpus produced four different tool-call profiles and byte-identical
    # published documents every time: case 2 searched once in one run and three times
    # in the next, case 3 passed on one run and failed on the next, and in every run
    # the substitutes, roles and final documents were the same. A grade that alternates
    # while the product does not is measuring the wrong thing, and the way that gets
    # resolved in practice is by switching the check off.
    #
    # What survives is the part that was always about behavior. `required` is what the
    # case cannot honestly be solved without — case 4's judge is named only in the
    # signature block, so classifying him without a search is a guess that happened to
    # land. `forbidden` is what solving it that way would mean — case 5 must reach its
    # escalation through `confidence: "low"`, because that is what the pipeline
    # escalates on (design v2.5); reaching for `escalate_to_human` bypasses the
    # mechanism and would still satisfy a check that only counted escalations.
    # Anything neither required nor forbidden is allowed.
    actual_tools = {
        tool for entity in artifact.get("entities", []) for tool in entity.get("tool_calls") or []
    }
    missing = sorted(set(run.expected_behavior.get("required_tool_calls") or []) - actual_tools)
    if missing:
        divergences.append(
            (
                "tool_calls",
                f"required tool call(s) never made: {missing} — the case declares them "
                f"because it cannot be resolved without them",
            )
        )
    used = sorted(set(run.expected_behavior.get("forbidden_tool_calls") or []) & actual_tools)
    if used:
        divergences.append(
            ("tool_calls", f"forbidden tool call(s) made: {used}"),
        )

    return divergences


# --- Full mode: §T.6 aggregate metrics (P8) -------------------------------------------


def entity_outcomes(run: CaseRun) -> list[dict]:
    """One record per key entity this run's artifact accounts for: `role_dependent`
    (from the answer key), which side of the boundary it belongs on, and whether it
    leaked or was over-redacted.

    A separate pass from `grade_detailed` on purpose, not a reuse of its output:
    that function reports *messages* for a PASS/FAIL readout, including two distinct
    "leak" divergences for the same entity (a surviving mention, and a short mention
    count) — exactly right for a human reading a diff, and exactly wrong for §T.6's
    aggregate rates, where each entity must contribute at most one boolean per run or
    a single bad entity inflates the numerator twice.

    Two exclusions, both matching `grade_detailed`'s existing exemptions: an escalated
    must-anonymize entity is withheld by design and not published, so counting it as a
    leak (or a non-leak) would grade the correct behavior — see case 5, `role_dependent`
    or not, an escalation is not a verdict. A `not_detected` entity (in the key but
    absent from the artifact) is also excluded — that is a coverage failure
    `grade_detailed`'s check 2 already reports, not a leak/over-redaction outcome.
    """

    artifact = run.artifact
    document = artifact.get("final_document") or ""
    by_canonical = {entity["entity"]: entity for entity in artifact.get("entities", [])}

    outcomes = []
    for gold in run.key_entities:
        entity = by_canonical.get(gold["canonical"])
        if entity is None:
            continue
        role_dependent = bool(gold.get("role_dependent"))
        forms = [gold["canonical"], *(gold.get("variants") or [])]

        if gold["verdict"] == "must-anonymize":
            if entity.get("escalated"):
                continue
            leaked = any(survives(document, form) for form in forms)
            expected_mentions = len(find_entity_positions(run.document, forms))
            actual_mentions = len(find_entity_positions(document, entity_forms(entity)))
            leaked = leaked or actual_mentions != expected_mentions
            outcomes.append(
                {
                    "role_dependent": role_dependent,
                    "must_anonymize": True,
                    "leaked": leaked,
                    "over_redacted": False,
                }
            )
        else:
            over_redacted = bool(entity.get("substituted")) or any(
                form not in document for form in forms
            )
            outcomes.append(
                {
                    "role_dependent": role_dependent,
                    "must_anonymize": False,
                    "leaked": False,
                    "over_redacted": over_redacted,
                }
            )
    return outcomes


def _rate(numerator: int, denominator: int) -> dict:
    """§T.6: always the raw numerator alongside the percentage — "1/51", not just
    "2%", because with ~7 cases a bare percentage hides how little it takes to move."""

    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": numerator / denominator if denominator else 0.0,
    }


def format_rate(entry: dict) -> str:
    """ASCII on purpose, matching `print_report`'s own separators: this prints to a
    Windows console under cp1252 in the demo, where a middle dot renders as "?"."""

    return f"{entry['numerator']}/{entry['denominator']} ({entry['rate']:.0%})"


def aggregate_metrics(runs: list[CaseRun]) -> dict:
    """§T.6's aggregate rates, over every case x every repeat handed in.

    `runs` is expected to already span whatever the caller wants folded into one
    number — full mode passes every repeat's `CaseRun`s at once, matching B.12's "one
    row per full `dev/evaluate.py` invocation."
    """

    outcomes = [outcome for run in runs for outcome in entity_outcomes(run)]

    def rate_for(*, must_anonymize: bool, role_dependent: bool, want_leak: bool) -> dict:
        pool = [
            o
            for o in outcomes
            if o["must_anonymize"] == must_anonymize and o["role_dependent"] == role_dependent
        ]
        key = "leaked" if want_leak else "over_redacted"
        return _rate(sum(1 for o in pool if o[key]), len(pool))

    total_entities = sum(len(run.artifact.get("entities", [])) for run in runs)
    escalated = sum(
        1 for run in runs for e in run.artifact.get("entities", []) if e.get("escalated")
    )
    tokens = [run.artifact.get("tokens", {}).get("total", 0) for run in runs]

    return {
        "leak_role_dep": rate_for(must_anonymize=True, role_dependent=True, want_leak=True),
        "leak_rest": rate_for(must_anonymize=True, role_dependent=False, want_leak=True),
        "over_role_dep": rate_for(must_anonymize=False, role_dependent=True, want_leak=False),
        "over_rest": rate_for(must_anonymize=False, role_dependent=False, want_leak=False),
        "autonomous_resolution": (
            (total_entities - escalated) / total_entities if total_entities else 0.0
        ),
        "tokens_per_document": sum(tokens) / len(tokens) if tokens else 0.0,
        "n_documents": len(runs),
        "n_entities": total_entities,
    }


# --- Full mode: dev/runs.csv, dev/baseline.json gate (P8) -----------------------------

RUNS_CSV_FIELDS = [
    "commit", "date", "prompt_version", "model", "leak_role_dep", "leak_rest",
    "over_role_dep", "over_rest", "autonomous_resolution", "tokens_per_document",
    "cost_usd",
]


def write_runs_csv_row(
    metrics: dict, *, prompt_version: str, model: str, runs_csv: Path = RUNS_CSV,
    cost_usd: float = 0.0,
) -> None:
    """B.12: one row per full invocation, appended — never rewritten, so the file is
    the time series the P1 metrics SVG (`review.metrics_series`) renders.

    `model` has no default, same as `prompt_version`: which model produced a row is
    as load-bearing as which prompt did, and a caller (the CLI's `main`) always has a
    real answer for it — `review._resolve_model`'s result for live, `args.mode` (e.g.
    "mock") for a run that made no real calls at all.

    `cost_usd` is the run's total spend (`CostTrace.total_cost_usd()`), passed in
    rather than derived here: `aggregate_metrics` only sees each document's B.7
    artifact, which carries token counts but not $ (that needs the price table plus
    the input/output split `CostTrace` already tracked while the run happened).
    Defaults to 0.0 for a mock/fixture run, which genuinely costs nothing.
    """

    row = {
        "commit": current_commit(),
        "date": datetime.now(timezone.utc).date().isoformat(),
        "prompt_version": prompt_version,
        "model": model,
        "leak_role_dep": metrics["leak_role_dep"]["rate"],
        "leak_rest": metrics["leak_rest"]["rate"],
        "over_role_dep": metrics["over_role_dep"]["rate"],
        "over_rest": metrics["over_rest"]["rate"],
        "autonomous_resolution": metrics["autonomous_resolution"],
        "tokens_per_document": metrics["tokens_per_document"],
        "cost_usd": cost_usd,
    }
    write_header = not runs_csv.exists()
    runs_csv.parent.mkdir(parents=True, exist_ok=True)
    with runs_csv.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=RUNS_CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def load_baseline(path: Path = BASELINE_PATH) -> dict | None:
    """`dev/baseline.json`: `{"role_dep_leak_rate": <float>}` (§T.7).

    Returns `None` when unseeded — deliberately not a default value. Its semantics
    are Appendix E item 3's `[CONFIRM]`, and the number itself is Gabriel's to accept:
    "seed from the first accepted Sonnet run, ratchet down manually on improvements,
    never auto-update." Inventing a starting number here would be exactly the thing
    CLAUDE.md says not to do with a `[CONFIRM]` item.
    """

    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def gate_passes(metrics: dict, baseline: dict) -> bool:
    """§T.7: fails only if the role-dependent leak rate *exceeds* the baseline — equal
    is fine. Ratcheting the bar down is a manual, deliberate edit to the file, never
    something a run does to itself."""

    return metrics["leak_role_dep"]["rate"] <= baseline["role_dep_leak_rate"]


# --- Running -------------------------------------------------------------------------


def build_runs(
    mode: str = "mock",
    cases_dir: Path = CASES_DIR,
    case_filter: list[str] | None = None,
    run_id: str | None = None,
    cost_trace=None,
    model: str | None = None,
    record: bool = False,
) -> list[CaseRun]:
    """Runs the pipeline over the selected cases and returns their graded inputs.

    Every case is *processed* even when only some are graded: the substitutes come off
    one assigner shared across the corpus, so running a subset alone would hand it a
    different set of names than the full run produces (see `review.run_corpus`).

    All three modes go through the same `run_corpus`, which is the point — grading is
    mode-agnostic because it reads artifacts, and the artifacts are produced by one
    orchestrator whichever agents are behind it. **`live` spends real tokens on every
    case**, including the ones `--cases` did not select, for the assigner reason above.

    `model` (P8) only takes effect in `live` mode — `run_corpus`/`_resolve_model` pin
    `replay` to `MODEL_ITERATE` no matter what is passed, since the committed
    recordings were made against that model.

    `record` (P8) defaults to `False`, deliberately overriding `run_corpus`'s own
    `record=True` default: a grading run — especially `--full`'s repeated ones — must
    not silently overwrite the committed tier-L3 replay fixtures under
    `dev/recordings/<case_id>/` on every invocation. Found by actually running a live
    `--full` pass and diffing `dev/recordings/` afterward — it had overwritten them.
    Recording a new accepted baseline (as P5/P6 did) is a deliberate, explicit act
    (`--record`), not something grading does as a side effect.
    """

    if mode not in ("mock", "replay", "live"):
        raise ValueError(f"unknown mode {mode!r}")

    from review import run_corpus

    artifacts = run_corpus(
        cases_dir,
        mode=mode,
        run_id=run_id or new_run_id(mode),
        cost_trace=cost_trace,
        model=model,
        record=record,
    )
    runs = []
    for case_id, document, answer_key, tag in load_corpus(cases_dir):
        if case_filter is not None and case_id not in case_filter:
            continue
        runs.append(
            CaseRun(
                case_id=case_id,
                artifact=artifacts[case_id],
                answer_key=answer_key,
                document=document,
                document_tag=tag,
            )
        )
    return runs


def evaluate(
    case_filter: str | list[str] = "all",
    mode: str = "mock",
    out_dir: Path | None = None,
    runs: list[CaseRun] | None = None,
) -> dict:
    """Grades a run and returns the report. Writes the artifacts when `out_dir` is set."""

    if runs is None:
        selected = None
        if case_filter != "all":
            selected = (
                [case_filter] if isinstance(case_filter, str) else list(case_filter)
            )
        runs = build_runs(mode=mode, case_filter=selected)

    report = {
        "run_id": runs[0].artifact["run_id"] if runs else new_run_id(mode),
        "mode": mode,
        "results": {},
        "totals": {"leaks": 0, "over_redactions": 0, "escalations": 0, "entities": 0},
    }

    for run in runs:
        detailed = grade_detailed(run)
        report["results"][run.case_id] = [message for _, message in detailed]
        report["totals"]["leaks"] += sum(1 for code, _ in detailed if code == "leak")
        report["totals"]["over_redactions"] += sum(
            1 for code, _ in detailed if code == "over_redaction"
        )
        report["totals"]["escalations"] += sum(
            1 for e in run.artifact.get("entities", []) if e.get("escalated")
        )
        report["totals"]["entities"] += len(run.artifact.get("entities", []))
        if out_dir is not None:
            write_artifact(run.artifact, out_dir)

    resolved = report["totals"]["entities"] - report["totals"]["escalations"]
    report["totals"]["autonomous_resolution"] = (
        resolved / report["totals"]["entities"] if report["totals"]["entities"] else 0.0
    )

    cases = {run.case: True for run in runs}
    for run in runs:
        if report["results"][run.case_id]:
            cases[run.case] = False
    report["cases"] = cases
    return report


def print_report(report: dict, runs: list[CaseRun]) -> None:
    for run in runs:
        divergences = report["results"][run.case_id]
        if not divergences:
            print(f"PASS  {run.case_id}")
            continue
        print(f"FAIL  {run.case_id}")
        print(f"      {divergences[0]}")
        if len(divergences) > 1:
            print(f"      (+{len(divergences) - 1} more)")

    passed = sum(1 for ok in report["cases"].values() if ok)
    totals = report["totals"]
    print()
    # ASCII separators on purpose: this prints to a Windows console under cp1252 in
    # the demo, where a middle dot comes out as a question mark.
    print(
        f"{passed}/{len(report['cases'])} cases PASS | "
        f"{totals['leaks']} leaks | {totals['over_redactions']} over-redactions | "
        f"{totals['escalations']} escalation(s) | "
        f"autonomous resolution {totals['autonomous_resolution']:.0%} "
        f"({totals['entities'] - totals['escalations']}/{totals['entities']})"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade a pipeline run against the answer keys.")
    parser.add_argument("--cases", default="all", help="'all' or a comma-separated list of case ids")
    parser.add_argument("--mode", default="mock", choices=["mock", "replay", "live"])
    parser.add_argument("--out", default=str(RUNS_RAW_DIR), help="where artifacts are written")
    parser.add_argument("--no-write", action="store_true", help="grade without writing artifacts")
    parser.add_argument(
        "--model",
        default=None,
        help="live mode only: override the model (e.g. anthropic/claude-sonnet-4.6, "
        "ai.agent.MODEL_EVAL). Ignored for mock/replay — replay is pinned to the model "
        "its recordings were made with (see review._resolve_model).",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="P8 full mode: --n repeats, §T.6 aggregate metrics, a dev/runs.csv row and "
        "a cost table on top of the basic per-case PASS/FAIL readout",
    )
    parser.add_argument(
        "--n", type=int, default=3, help="repeats per case in --full mode (§10's variance note)"
    )
    parser.add_argument(
        "--gate",
        action="store_true",
        help="exit non-zero if the role-dependent leak rate exceeds dev/baseline.json "
        "(§T.7; implies --full)",
    )
    parser.add_argument("--runs-csv", default=str(RUNS_CSV), help="where --full appends its row")
    parser.add_argument("--baseline", default=str(BASELINE_PATH), help="the --gate baseline file")
    parser.add_argument(
        "--record",
        action="store_true",
        help="live/replay mode: record every call into dev/recordings/<case_id>/, "
        "overwriting the committed tier-L3 replay fixtures. Off by default — a grading "
        "run (especially --full's repeated ones) must not silently clobber them. Pass "
        "this only when deliberately recording a new accepted baseline (as P5/P6 did).",
    )
    args = parser.parse_args(argv)

    selected = None
    if args.cases != "all":
        selected = [case_id.strip() for case_id in args.cases.split(",") if case_id.strip()]
        known = {case_id for case_id, *_ in load_corpus(CASES_DIR)}
        unknown = [case_id for case_id in selected if case_id not in known]
        if unknown:
            parser.error(f"unknown case id(s): {', '.join(unknown)}. Known: {sorted(known)}")

    from ai.agent import MissingCredentials

    full = args.full or args.gate
    out_dir = None if args.no_write else Path(args.out)
    repeats = max(args.n, 1) if full else 1

    cost = CostTrace()
    all_runs: list[list[CaseRun]] = []
    basic_reports: list[dict] = []
    try:
        for _ in range(repeats):
            runs = build_runs(
                mode=args.mode, case_filter=selected, cost_trace=cost,
                model=args.model, record=args.record,
            )
            basic_reports.append(
                evaluate(mode=args.mode, out_dir=out_dir, runs=runs)
            )
            all_runs.append(runs)
    except MissingCredentials as exc:
        # A named failure rather than a traceback: the only thing missing is a key, and
        # the message says where to put it.
        print(exc)
        return 2

    print_report(basic_reports[-1], all_runs[-1])
    if cost.as_list():
        # Only a run that actually called a model has anything to report; a mock run
        # printing "$0.00000" would read as a measurement rather than as an absence.
        by_agent = cost.tokens_by_agent()
        print(
            f"cost ${cost.total_cost_usd():.5f} | {cost.total_tokens()} tokens "
            f"({', '.join(f'{agent} {n}' for agent, n in sorted(by_agent.items()))}) "
            f"| {len(cost.as_list())} call(s)"
        )

    basic_ok = all(all(report["cases"].values()) for report in basic_reports)

    if not full:
        return 0 if basic_ok else 1

    flat_runs = [run for repeat in all_runs for run in repeat]
    metrics = aggregate_metrics(flat_runs)
    prompt_version = (
        next(
            (run.artifact.get("prompt_version") for run in flat_runs if run.artifact.get("prompt_version")),
            None,
        )
        or args.mode  # mock/fixture runs carry no real prompt_version — record the mode instead
    )
    model_used = (
        next(
            (run.artifact.get("model") for run in flat_runs if run.artifact.get("model")),
            None,
        )
        or args.mode  # mock runs carry no real model — record the mode instead, same as prompt_version
    )

    print()
    print(f"Full mode | {repeats} run(s) x {len(all_runs[0])} document(s) | {metrics['n_entities']} entities")
    for key in ("leak_role_dep", "leak_rest", "over_role_dep", "over_rest"):
        print(f"  {key:22} {format_rate(metrics[key])}")
    print(f"  {'autonomous_resolution':22} {metrics['autonomous_resolution']:.0%}")
    print(f"  {'tokens_per_document':22} {metrics['tokens_per_document']:.0f}")

    if cost.as_list():
        print()
        print("cost by agent:")
        for agent, tokens in sorted(cost.tokens_by_agent().items()):
            print(f"  {agent}: {tokens} tokens (${cost.cost_by_agent().get(agent, 0.0):.5f})")
        print("cost by entity:")
        for entity, tokens in sorted(cost.tokens_by_entity().items()):
            print(f"  {entity}: {tokens} tokens (${cost.cost_by_entity().get(entity, 0.0):.5f})")

    write_runs_csv_row(
        metrics, prompt_version=prompt_version, model=model_used, runs_csv=Path(args.runs_csv),
        cost_usd=cost.total_cost_usd(),
    )

    if not args.gate:
        return 0 if basic_ok else 1

    baseline = load_baseline(Path(args.baseline))
    if baseline is None:
        print(
            f"no {args.baseline} to gate against yet — seed it from an accepted Sonnet "
            "run's role-dependent leak rate first (plan Appendix E item 3 — Gabriel's "
            "call, never invented by a run)"
        )
        return 3
    if not gate_passes(metrics, baseline):
        print(
            f"GATE FAIL: role-dependent leak rate {format_rate(metrics['leak_role_dep'])} "
            f"exceeds dev/baseline.json's {baseline['role_dep_leak_rate']:.0%}"
        )
        return 1

    return 0 if basic_ok else 1


if __name__ == "__main__":
    sys.exit(main())
