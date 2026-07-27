"""Derives dev/fixtures/*.json B.7 instances from dev/cases/*/answer_key.json.

Plan P0: "one per case derived mechanically from its answer key ... the fixture
*is* the artifact the pipeline will later produce for that case." The
substitute-assignment heuristic below is a deliberate P0 simplification for
fixture purposes only (title-preserving, first/last swap) — it is NOT the
frozen, unit-tested isomorphic algorithm that core/substitutes.py implements
in Phase 2; do not import from here into core/.

Run: python dev/generate_fixtures.py
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from core.schemas import validate_results_artifact  # noqa: E402

CASES_DIR = REPO_ROOT / "dev" / "cases"
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
NAMES_PATH = REPO_ROOT / "names.json"

TITLE_PREFIXES = ("Mr.", "Mrs.", "Ms.", "Dr.", "Judge", "Officer")
FIXED_TIMESTAMP = "2026-07-19T00:00:00Z"
FIXED_COMMIT = "fixture-seed"


def load_names() -> dict:
    return json.loads(NAMES_PATH.read_text(encoding="utf-8"))


def pick_substitute(index: int, gender: str, names: dict) -> tuple[str, str]:
    if gender == "male":
        pool = names["male_first_names"]
    elif gender == "female":
        pool = names["female_first_names"]
    else:
        pool = names["male_first_names"] + names["female_first_names"]
    first = pool[index % len(pool)]
    last = names["surnames"][(index * 3 + 1) % len(names["surnames"])]
    return first, last


def variant_substitute(variant: str, canonical: str, sub_first: str, sub_last: str) -> str:
    """P0 placeholder heuristic: title-preserving first/last swap. Not P2's
    real positional-component algorithm (that one handles multi-first-name
    structures and married-surname endings; see plan P2.3)."""

    for prefix in TITLE_PREFIXES:
        if variant.startswith(prefix + " "):
            return f"{prefix} {sub_last}"
    canonical_tokens = canonical.split()
    variant_tokens = variant.split()
    if len(variant_tokens) == 1:
        token = variant_tokens[0].casefold()
        if canonical_tokens and token == canonical_tokens[-1].casefold():
            return sub_last
        if canonical_tokens and token == canonical_tokens[0].casefold():
            return sub_first
    return f"{sub_first} {sub_last}"


def find_all(text: str, needle: str) -> list[int]:
    positions = []
    start = 0
    while True:
        idx = text.find(needle, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + 1
    return positions


def find_entity_positions(text: str, forms: list[str]) -> list[int]:
    """One position per physical mention. Forms are searched longest-first so a
    short variant that is itself a substring of a longer one already counted
    (e.g. 'Preston' inside 'Ms. Preston') doesn't double-count the same
    occurrence — mirrors the descending-length discipline of plan P2.4."""

    claimed: list[tuple[int, int]] = []
    for form in sorted(set(forms), key=len, reverse=True):
        for start in find_all(text, form):
            end = start + len(form)
            if any(start < c_end and end > c_start for c_start, c_end in claimed):
                continue
            claimed.append((start, end))
    return sorted(start for start, _ in claimed)


def build_fixture(case_id: str, fixture_id: str, document_text: str, entities: list[dict], expected_behavior: dict, names: dict, substitute_counter: Iterator[int]) -> dict:
    result_entities = []
    escalations = []

    # Descending-length replacement (longest variant first) avoids partial
    # replacements breaking longer variants (plan P2.4's known trap).
    replacements: list[tuple[str, str]] = []
    pending = []

    for ent in entities:
        canonical = ent["canonical"]
        variants = ent["variants"]
        role = ent["role"]
        verdict = ent["verdict"]
        gender = ent["gender"]

        escalated = case_id.startswith("case_05_escalation")
        substitute = None
        substituted = False
        final_forms = [canonical, *variants]

        if verdict == "must-anonymize" and not escalated:
            sub_first, sub_last = pick_substitute(next(substitute_counter), gender, names)
            substitute = f"{sub_first} {sub_last}"
            substituted = True
            all_forms = [canonical] + list(variants)
            final_forms = []
            for form in all_forms:
                new_form = variant_substitute(form, canonical, sub_first, sub_last)
                replacements.append((form, new_form))
                final_forms.append(new_form)

        escalation = None
        if escalated:
            escalation = {"category": "low_confidence", "reason": "age undocumented; could indicate a minor"}
            escalations.append({"entity": canonical, "category": "low_confidence", "reason": escalation["reason"]})

        pending.append({
            "canonical": canonical,
            "role": role,
            "gender": gender,
            "structure": ent["structure"],
            "title": ent.get("title"),
            "variants": variants,
            "note": ent.get("note"),
            "escalated": escalated,
            "escalation": escalation,
            "substitute": substitute,
            "substituted": substituted,
            "final_forms": final_forms,
        })

    # Longest-first so e.g. "ELIZABETH CARTER" replaces before bare "Carter".
    replacements.sort(key=lambda pair: len(pair[0]), reverse=True)
    final_document = document_text
    for old, new in replacements:
        final_document = final_document.replace(old, new)

    # Positions are computed against final_document (post-substitution) since
    # that is the only document text B.7 exposes to the UI (Appendix E item 9,
    # resolved 2026-07-21) — searching final forms for substituted entities,
    # original forms for untouched ones, all against the final, shared string.
    for rec in pending:
        positions = find_entity_positions(final_document, rec["final_forms"])
        result_entities.append({
            "entity": rec["canonical"],
            "detected_roles": [rec["role"]],
            "gender": rec["gender"],
            "structure": rec["structure"],
            "title": rec["title"],
            "variants": rec["variants"],
            "justification": rec["note"] or "Derived from answer key (fixture).",
            "confidence": "low" if rec["escalated"] else "high",
            "tool_calls": expected_behavior.get("expected_tool_calls", []),
            "turns": 1,
            "escalated": rec["escalated"],
            "escalation": rec["escalation"],
            "positions": positions,
            "substitute": rec["substitute"],
            "substituted": rec["substituted"],
            "clerk_action": None,
        })

    return {
        "run_id": f"fixture-{fixture_id}",
        "case_id": fixture_id,
        "mode": "fixture",
        "model": None,
        "prompt_version": None,
        "commit": FIXED_COMMIT,
        "timestamp": FIXED_TIMESTAMP,
        "status": "in_review",
        "final_document": final_document,
        "entities": result_entities,
        "escalations": escalations,
        "tokens": {"agent1": 0, "agent2_by_entity": {}, "total": 0},
        "context_chars_per_call": [],
        "approved_by": None,
        "approved_at": None,
    }


def generate_all() -> list[Path]:
    names = load_names()
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    # Shared across the whole generation pass (not reset per case) so unrelated
    # entities don't collide on the same substitute name (Appendix G.3).
    substitute_counter = itertools.count()

    for case_dir in sorted(CASES_DIR.iterdir()):
        if not case_dir.is_dir():
            continue
        key_path = case_dir / "answer_key.json"
        key = json.loads(key_path.read_text(encoding="utf-8"))
        doc_id = key["doc_id"]

        multi_doc_path_a = case_dir / "document_a.txt"
        if multi_doc_path_a.exists():
            for suffix, doc_path in (("a", multi_doc_path_a), ("b", case_dir / "document_b.txt")):
                text = doc_path.read_text(encoding="utf-8")
                entities = [e for e in key["entities"] if e.get("document") == suffix]
                # Per-document expectations when the key declares them (B.6
                # by_document extension, 2026-07-27); the root block otherwise.
                behavior = key["expected_behavior"].get("by_document", {}).get(
                    suffix, key["expected_behavior"]
                )
                fixture = build_fixture(doc_id, f"{doc_id}_{suffix}", text, entities, behavior, names, substitute_counter)
                out_path = FIXTURES_DIR / f"{doc_id}_{suffix}.json"
                out_path.write_text(
                    json.dumps(fixture, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                written.append(out_path)
        else:
            text = (case_dir / "document.txt").read_text(encoding="utf-8")
            fixture = build_fixture(doc_id, doc_id, text, key["entities"], key["expected_behavior"], names, substitute_counter)
            out_path = FIXTURES_DIR / f"{doc_id}.json"
            out_path.write_text(
                json.dumps(fixture, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            written.append(out_path)

    return written


if __name__ == "__main__":
    paths = generate_all()
    errors_found = False
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        errors = validate_results_artifact(data)
        if errors:
            errors_found = True
            print(f"INVALID {path.name}:")
            for e in errors:
                print(f"  - {e}")
        else:
            print(f"OK {path.name}")
    sys.exit(1 if errors_found else 0)
