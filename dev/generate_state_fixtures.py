"""Derives the four case-based UI state fixtures from their regenerated case fixtures.

`dev/fixtures/state_*.json` are the *interaction* specification (plan P0): one B.7
artifact per screen the review UI has to render. Three of them
(`state_processing`, `state_golden_mixed`, `state_escalation_triad`) are invented
documents with no case behind them and stay hand-authored. The other four are the
same case documents at a different point in the review, and hand-patching them has
broken this repo three times (2026-07-21, 2026-07-22, 2026-07-27) — every time by a
character offset recomputed by hand after a substitute name changed length.

So they are derived here instead, through the same `rebuild_state` the running app
uses, which means a regenerated case fixture propagates automatically:

  state_publish_ready     case_01 after sign-off (the screen the demo ends on)
  state_add_missed_entity case_01 with Agent 1 having *missed* the arresting
                          officer — the key says he should have been caught — and
                          the clerk selecting his name in the document
  state_post_correction   case_06 after the clerk re-tags the witness
  state_post_undo         ... and then undoes it

Run: python dev/generate_state_fixtures.py   (after dev/generate_fixtures.py)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from core.replace import restore_original  # noqa: E402
from core.schemas import validate_results_artifact  # noqa: E402
from review import rebuild_state  # noqa: E402

FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
FIXED_TIMESTAMP = "2026-07-19T00:00:00Z"

MISSED_OFFICER = "Officer MARCUS KOWALSKI"


def _load(case_id: str) -> dict:
    return json.loads((FIXTURES_DIR / f"{case_id}.json").read_text(encoding="utf-8"))


def _rename(state: dict, fixture_id: str) -> dict:
    state["case_id"] = fixture_id
    state["run_id"] = f"fixture-{fixture_id}"
    return state


def _derive(base_case_id: str, fixture_id: str, mutate) -> dict:
    """Loads a case fixture, applies `mutate`, and re-runs the document core over it."""

    state = _rename(_load(base_case_id), fixture_id)
    # Captured before the mutation: releasing a substitution clears the mapping that
    # inverts it (see review.rebuild_state).
    original = restore_original(state["final_document"], state["entities"])
    mutate(state)
    rebuild_state(state, original)
    return state


def publish_ready() -> dict:
    def mutate(state: dict) -> None:
        state["status"] = "approved"
        state["approved_by"] = "clerk.demo"
        state["approved_at"] = FIXED_TIMESTAMP

    return _derive("case_01_happy_path", "state_publish_ready", mutate)


def add_missed_entity() -> dict:
    """Agent 1 missed the arresting officer; the clerk selects his name and adds it.

    Dropping him from `entities[]` is what makes the state honest: his name is then
    never substituted, so it stands in `final_document` for the clerk to select —
    which is exactly the flow the trigger in templates/partials/review_main.html
    drives. He comes back as a pending-classification card, no role, no substitute.
    """

    def mutate(state: dict) -> None:
        state["entities"] = [e for e in state["entities"] if e["entity"] != "MARCUS KOWALSKI"]

    state = _derive("case_01_happy_path", "state_add_missed_entity", mutate)

    position = state["final_document"].find(MISSED_OFFICER)
    if position == -1:
        raise ValueError(
            f"{MISSED_OFFICER!r} is not in case_01's document — the add-missed-entity "
            f"state has nothing for the clerk to select"
        )
    state["entities"].append(
        {
            "entity": MISSED_OFFICER,
            "detected_roles": [],
            "gender": "male",
            "structure": {"first_names": 1, "surnames": 1, "married_surname": False},
            "title": "Officer",
            "variants": [],
            "justification": "Clerk-added; pending classification.",
            "confidence": "low",
            "tool_calls": [],
            "turns": 0,
            "escalated": False,
            "escalation": None,
            "positions": [position],
            "substitute": None,
            "substituted": False,
            "clerk_action": "added",
        }
    )
    return state


def _corrected_case_06(fixture_id: str, clerk_action: str, role: str) -> dict:
    def mutate(state: dict) -> None:
        entity = next(e for e in state["entities"] if e["entity"] == "DOROTHY MAE PRESTON")
        entity["detected_roles"] = [role]
        entity["clerk_action"] = clerk_action

    return _derive("case_06_correction", fixture_id, mutate)


def post_correction() -> dict:
    return _corrected_case_06("state_post_correction", "corrected", "family_member")


def post_undo() -> dict:
    return _corrected_case_06("state_post_undo", "undone", "witness")


GENERATORS = {
    "state_publish_ready": publish_ready,
    "state_add_missed_entity": add_missed_entity,
    "state_post_correction": post_correction,
    "state_post_undo": post_undo,
}


def generate_all() -> list[Path]:
    written = []
    for fixture_id, generator in GENERATORS.items():
        path = FIXTURES_DIR / f"{fixture_id}.json"
        path.write_text(
            json.dumps(generator(), sort_keys=True, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        written.append(path)
    return written


if __name__ == "__main__":
    errors_found = False
    for path in generate_all():
        errors = validate_results_artifact(json.loads(path.read_text(encoding="utf-8")))
        if errors:
            errors_found = True
            print(f"INVALID {path.name}:")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"OK {path.name}")
    sys.exit(1 if errors_found else 0)
