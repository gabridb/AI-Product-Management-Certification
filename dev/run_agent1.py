"""Phase 5's exit criterion, made runnable: `ClaudeAgent1` against the real cases.

    python dev/run_agent1.py --cases case_01_happy_path,case_03_boundary_self_represented
    python dev/run_agent1.py --cases case_01_happy_path --repeat 3   # detection stability

The plan's exit for P5 is two claims that only a live run can settle (plan §"Phase 5"):

1. Over cases 1 and 3, Agent 1 finds **every** name the answer key declares — people
   *and* legal entities. Case 3's legal entity matters specifically: it has to reach
   Agent 2, because that is what preserves it.
2. Case 1 run three times is stable in what it detects.

This script checks both and prints what it cost. It **records every call** through the
P4.3 `Recorder` into `dev/recordings/<case_id>/agent1/`, which is what seeds test tier
L3 — replay integration in CI at zero token cost. Commit the recordings once a case
comes back green.

Grading here is deliberately narrow: it compares detected names against the key's
declared entities under the same §T.6 normal form the rest of the system uses, and
says nothing about roles. Roles are Agent 2's job and land in P6. Note the keys are
still `_draft: true` — this reports agreement with them, it does not bless them.

Needs `OPENROUTER_API_KEY` in the environment. Never commit it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ai.agent import (  # noqa: E402
    MODEL_ITERATE,
    RECORDINGS_DIR,
    ClaudeAgent1,
    MissingCredentials,
    Recorder,
    build_client,
)
from core.registry import CostTrace, normalize  # noqa: E402
from review import load_corpus  # noqa: E402


def declared_entities(answer_key: dict, document_tag: str | None) -> list[dict]:
    """The key entities belonging to this one document of a (possibly multi-doc) case."""

    entities = answer_key.get("entities") or []
    if document_tag is None:
        return list(entities)
    return [e for e in entities if e.get("document") == document_tag]


def declared_names(answer_key: dict, document_tag: str | None) -> dict[str, str]:
    """normalized canonical -> canonical, for the entities this document should yield."""

    return {
        normalize(e["canonical"]): e["canonical"]
        for e in declared_entities(answer_key, document_tag)
    }


def run_one(case_id: str, document: str, key: dict, tag: str | None, *, record: bool) -> dict:
    cost = CostTrace()
    client = build_client()
    if record:
        client = Recorder(client, RECORDINGS_DIR / case_id, agent="agent1")

    payload = ClaudeAgent1(client, cost_trace=cost).report_names(document)

    found = {normalize(item["canonical_name"]): item for item in payload["entities"]}
    expected = declared_names(key, tag)

    # Variants count as finding the entity: B.1's dedup folds a detected name equal to
    # an existing canonical *or* variant, so a model that reports "Mr. Reyes" as the
    # canonical has still found MICHAEL ANTHONY REYES as far as the pipeline cares.
    reachable = set(found)
    for item in payload["entities"]:
        reachable.update(normalize(v) for v in item["variants"])

    missed = [canonical for norm, canonical in expected.items() if norm not in reachable]
    extra = [
        item["canonical_name"]
        for norm, item in found.items()
        if norm not in expected
        and not any(normalize(v) in expected for v in item["variants"])
    ]

    # The leak check, and the reason it is separate from `missed`. Finding an entity is
    # not the same as finding every way it is written: the first live run (2026-07-29)
    # reported "Officer MARCUS KOWALSKI" and no variants, which *located* the witness
    # while leaving his 8 "Officer Kowalski" mentions invisible to the replacement
    # engine. A must-anonymize entity whose short form is missing is a leak, not a
    # near-miss, so it is graded on every declared surface form — and only for entities
    # the key says must be anonymized, since a preserved name losing a variant costs
    # nothing.
    unreached_forms = []
    for declared in declared_entities(key, tag):
        if declared.get("verdict") != "must-anonymize":
            continue
        for form in [declared["canonical"], *(declared.get("variants") or [])]:
            if normalize(form) not in reachable:
                unreached_forms.append(f"{declared['canonical']} :: {form!r}")

    return {
        "case_id": case_id,
        "found": [item["canonical_name"] for item in payload["entities"]],
        "mentions": sum(len(item["positions"]) for item in payload["entities"]),
        "missed": missed,
        "extra": extra,
        "unreached_forms": unreached_forms,
        "cost_usd": cost.total_cost_usd(),
        "tokens": cost.total_tokens(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ClaudeAgent1 (P5) against the real cases.")
    parser.add_argument(
        "--cases",
        default="case_01_happy_path,case_03_boundary_self_represented",
        help="'all' or a comma-separated list of case ids (default: the two P5 grades)",
    )
    parser.add_argument("--repeat", type=int, default=1, help="runs per case (stability check)")
    parser.add_argument("--no-record", action="store_true", help="skip dev/recordings/")
    args = parser.parse_args(argv)

    corpus = {case_id: (doc, key, tag) for case_id, doc, key, tag in load_corpus()}
    wanted = list(corpus) if args.cases == "all" else args.cases.split(",")
    unknown = [c for c in wanted if c not in corpus]
    if unknown:
        parser.error(f"unknown case id(s): {', '.join(unknown)}. Known: {', '.join(corpus)}")

    print(f"model: {MODEL_ITERATE}  |  recording: {not args.no_record}\n")
    total_cost, failures, per_case_runs = 0.0, 0, {}

    for case_id in wanted:
        document, key, tag = corpus[case_id]
        for run in range(1, args.repeat + 1):
            try:
                result = run_one(case_id, document, key, tag, record=not args.no_record)
            except MissingCredentials as exc:
                print(f"  {exc}")
                return 2
            total_cost += result["cost_usd"]
            per_case_runs.setdefault(case_id, []).append(tuple(sorted(result["found"])))

            ok = not result["missed"] and not result["unreached_forms"]
            failures += 0 if ok else 1
            label = f"{case_id}" + (f" (run {run}/{args.repeat})" if args.repeat > 1 else "")
            print(f"{'PASS' if ok else 'FAIL'}  {label}")
            print(f"      found {len(result['found'])} entities / {result['mentions']} mentions"
                  f"  ·  ${result['cost_usd']:.5f}  ·  {result['tokens']} tokens")
            if result["missed"]:
                print(f"      MISSED (in the key, not detected): {', '.join(result['missed'])}")
            for leak in result["unreached_forms"]:
                print(f"      LEAK  must-anonymize form never reported: {leak}")
            if result["extra"]:
                # Not a failure: keys are exhaustive over named entities (B.6), but a
                # real document has color names a key may deliberately not track.
                print(f"      extra (detected, not in the key): {', '.join(result['extra'])}")

    unstable = {case: runs for case, runs in per_case_runs.items() if len(set(runs)) > 1}
    if args.repeat > 1:
        print()
        for case_id, runs in per_case_runs.items():
            print(f"{'UNSTABLE' if case_id in unstable else 'stable  '}  {case_id}: "
                  f"{len(set(runs))} distinct detection set(s) over {len(runs)} runs")

    print(f"\n{len(wanted)} case(s) · {failures} with missed entities · "
          f"{len(unstable)} unstable · ${total_cost:.5f} total")
    return 1 if (failures or unstable) else 0


if __name__ == "__main__":
    raise SystemExit(main())
