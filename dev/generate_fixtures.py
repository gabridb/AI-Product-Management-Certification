"""Derives dev/fixtures/*.json B.7 instances from dev/cases/*/answer_key.json.

Plan P0: "one per case derived mechanically from its answer key ... the fixture
*is* the artifact the pipeline will later produce for that case."

**Rewired onto core/ in Phase 2 (2026-07-27).** Until then this module carried its
own substitute heuristic — a title-preserving first/last swap, explicitly labelled
a P0 placeholder for the algorithm core/substitutes.py would implement. Now that
the real one exists, keeping the placeholder would break the phase that follows:
P3 replaces the fixture-loaded initial state with a live pipeline run and asserts
it is "pixel-equivalent to the derived fixture", which can only hold if the fixture
was derived by the same code. The heuristic also emitted a two-token name for every
entity regardless of shape, which collapsed "MICHAEL ANTHONY REYES" and
"MICHAEL REYES" onto one substitute and made the substitution irreversible — see
core/substitutes.py's module docstring.

The one thing that stays local is the **shared assigner across the whole pass**:
one `SubstituteAssigner` serves all 8 documents so no two cases draw the same
fictitious name (Appendix G.3, guarded by test_generate_fixtures.py). At runtime
each document gets its own assigner — cross-document collisions only matter here,
where a reader compares cases side by side.

Run: python dev/generate_fixtures.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from core.replace import (  # noqa: E402
    apply_replacements,
    build_mapping,
    entity_forms,
    find_entity_positions,
)
from core.schemas import validate_results_artifact  # noqa: E402
from core.substitutes import SubstituteAssigner, load_names  # noqa: E402

CASES_DIR = REPO_ROOT / "dev" / "cases"
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"

FIXED_TIMESTAMP = "2026-07-19T00:00:00Z"
FIXED_COMMIT = "fixture-seed"


def escalated_entities(expected_behavior: dict, entities: list[dict]) -> dict[str, dict]:
    """canonical -> escalation, for the cases whose key says the role is unresolved.

    Derived from the key rather than from the case id (which is what this module
    keyed on until 2026-07-27): a key that declares
    `grading: "role_not_graded_when_escalated"` is saying its document deliberately
    leaves the role unresolvable, so the fixture must show the entity waiting on a
    human — `role` there records the resolution a clerk reaches, not an agent
    expectation (B.6, added 2026-07-27).
    """

    if expected_behavior.get("grading") != "role_not_graded_when_escalated":
        return {}
    categories = list(expected_behavior.get("escalation_categories") or [])
    count = int(expected_behavior.get("escalations", 0))
    if len(categories) != count or count > len(entities):
        raise ValueError(
            f"key declares {count} escalation(s) and {len(categories)} category(ies) over "
            f"{len(entities)} entities — cannot derive which entity escalates"
        )
    reasons = {
        "low_confidence": "the document does not resolve this attribute; agent confidence low",
        "indeterminate_gender": "no grammatical marks in the surrounding text resolve gender",
        "exhausted_list": "names.json substitute list exhausted for this document",
        "role_not_detected": "no basis for any role in the surrounding text",
        "unknown_role": "emitted a label outside PRECEDENCE",
        "max_turns": "no resolution after MAX_TURNS turns",
    }
    return {
        entity["canonical"]: {"category": category, "reason": reasons[category]}
        for entity, category in zip(entities[:count], categories)
    }


def build_fixture(
    fixture_id: str,
    document_text: str,
    entities: list[dict],
    expected_behavior: dict,
    assigner: SubstituteAssigner,
) -> dict:
    escalations_by_entity = escalated_entities(expected_behavior, entities)

    result_entities: list[dict] = []
    for key_entity in entities:
        canonical = key_entity["canonical"]
        escalation = escalations_by_entity.get(canonical)

        substitute = None
        # An escalated entity is waiting on a human: it is not auto-substituted,
        # whatever its (provisional) role says. Same rule core/pipeline.py and
        # RealReviewService apply — see review.py's _rebuild.
        if key_entity["verdict"] == "must-anonymize" and escalation is None:
            substitute = assigner.assign(
                gender=key_entity["gender"], structure=key_entity["structure"]
            )

        result_entities.append(
            {
                "entity": canonical,
                "detected_roles": [key_entity["role"]],
                "gender": key_entity["gender"],
                "structure": key_entity["structure"],
                "title": key_entity.get("title"),
                "variants": list(key_entity["variants"]),
                "justification": key_entity.get("note") or "Derived from answer key (fixture).",
                "confidence": "low" if escalation else "high",
                "tool_calls": list(expected_behavior.get("expected_tool_calls", [])),
                "turns": 1,
                "escalated": escalation is not None,
                "escalation": escalation,
                "positions": [],
                "substitute": substitute,
                "substituted": substitute is not None,
                "clerk_action": None,
            }
        )

    final_document = apply_replacements(document_text, build_mapping(result_entities))
    # Positions index final_document (post-substitution) — the only document text
    # B.7 exposes to the UI (Appendix E item 9, resolved 2026-07-21).
    for entity in result_entities:
        entity["positions"] = find_entity_positions(final_document, entity_forms(entity))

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
        "escalations": [
            {
                "entity": entity["entity"],
                "category": entity["escalation"]["category"],
                "reason": entity["escalation"]["reason"],
            }
            for entity in result_entities
            if entity["escalated"]
        ],
        "tokens": {"agent1": 0, "agent2_by_entity": {}, "total": 0},
        "context_chars_per_call": [],
        "approved_by": None,
        "approved_at": None,
    }


def _write(path: Path, fixture: dict) -> None:
    path.write_text(
        json.dumps(fixture, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def generate_all() -> list[Path]:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    # Shared across the whole generation pass (not reset per case) so unrelated
    # entities don't collide on the same substitute name (Appendix G.3).
    assigner = SubstituteAssigner(load_names())

    for case_dir in sorted(CASES_DIR.iterdir()):
        if not case_dir.is_dir():
            continue
        key = json.loads((case_dir / "answer_key.json").read_text(encoding="utf-8"))
        doc_id = key["doc_id"]

        if (case_dir / "document_a.txt").exists():
            for suffix in ("a", "b"):
                text = (case_dir / f"document_{suffix}.txt").read_text(encoding="utf-8")
                entities = [e for e in key["entities"] if e.get("document") == suffix]
                # Per-document expectations when the key declares them (B.6
                # by_document extension, 2026-07-27); the root block otherwise.
                behavior = key["expected_behavior"].get("by_document", {}).get(
                    suffix, key["expected_behavior"]
                )
                out_path = FIXTURES_DIR / f"{doc_id}_{suffix}.json"
                _write(out_path, build_fixture(f"{doc_id}_{suffix}", text, entities, behavior, assigner))
                written.append(out_path)
        else:
            text = (case_dir / "document.txt").read_text(encoding="utf-8")
            out_path = FIXTURES_DIR / f"{doc_id}.json"
            _write(
                out_path,
                build_fixture(doc_id, text, key["entities"], key["expected_behavior"], assigner),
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
