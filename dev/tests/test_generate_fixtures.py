"""Tier L0/unit: regression coverage for the three bugs found in the
2026-07-21 code review of dev/generate_fixtures.py (plan Appendix G).

G.1 - positions must be computed against final_document (post-substitution),
      per the plan's Appendix E item 9 resolution, not the original document.
G.2 - variant_substitute()'s bare-token shortcut must be case-insensitive.
G.3 - pick_substitute() must not collide across unrelated entities when
      driven by a running counter shared across the whole generation pass.
"""

import json
from pathlib import Path

import pytest

from dev.generate_fixtures import pick_substitute, variant_substitute

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
NAMES = json.loads((REPO_ROOT / "names.json").read_text(encoding="utf-8"))


# --- G.2: case-insensitive bare-token matching -----------------------------

def test_variant_substitute_bare_surname_is_case_insensitive():
    assert variant_substitute("Preston", "DOROTHY MAE PRESTON", "Diane", "Hawthorne") == "Hawthorne"
    assert variant_substitute("PRESTON", "DOROTHY MAE PRESTON", "Diane", "Hawthorne") == "Hawthorne"


def test_variant_substitute_bare_first_name_is_case_insensitive():
    assert variant_substitute("Dorothy", "DOROTHY MAE PRESTON", "Diane", "Hawthorne") == "Diane"
    assert variant_substitute("DOROTHY", "DOROTHY MAE PRESTON", "Diane", "Hawthorne") == "Diane"


def test_variant_substitute_multi_token_variant_uses_full_substitute():
    assert variant_substitute("DOROTHY PRESTON", "DOROTHY MAE PRESTON", "Diane", "Hawthorne") == "Diane Hawthorne"


def test_variant_substitute_title_prefix_preserved():
    assert variant_substitute("Ms. Preston", "DOROTHY MAE PRESTON", "Diane", "Hawthorne") == "Ms. Hawthorne"


# --- G.3: running counter across the whole generation pass -----------------

def test_pick_substitute_sequential_indices_do_not_collide():
    results = [pick_substitute(i, "male", NAMES) for i in range(4)]
    assert len(set(results)) == len(results), results


def test_generated_fixtures_have_no_substitute_collisions():
    """The real regression: case_01/02/03's defendants and case_06's witness
    must not all resolve to the same fictitious name (Appendix G.3)."""

    substitutes_by_case = {}
    for path in sorted(FIXTURES_DIR.glob("case_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for entity in data["entities"]:
            if entity["substituted"]:
                substitutes_by_case.setdefault(entity["substitute"], []).append(path.stem)

    collisions = {name: cases for name, cases in substitutes_by_case.items() if len(cases) > 1}
    assert collisions == {}, collisions


# --- G.1: positions index final_document, not the original document --------

def _expected_forms(entity: dict) -> list[str]:
    canonical = entity["entity"]
    if not entity["substituted"]:
        return [canonical, *entity["variants"]]
    sub_first, sub_last = entity["substitute"].split(" ", 1)
    return [variant_substitute(form, canonical, sub_first, sub_last) for form in [canonical, *entity["variants"]]]


def test_entity_positions_point_at_the_correct_surface_form_in_final_document(all_ui_fixtures):
    text = all_ui_fixtures["final_document"]
    for entity in all_ui_fixtures["entities"]:
        forms = _expected_forms(entity)
        for position in entity["positions"]:
            snippet = text[position:position + max(len(f) for f in forms)]
            assert any(snippet.startswith(form) for form in forms), (
                f"{all_ui_fixtures['case_id']}: entity {entity['entity']!r} position {position} "
                f"does not match any of {forms!r} (found {snippet[:40]!r})"
            )


def test_substituted_entity_original_name_absent_from_final_document(all_ui_fixtures):
    """A substituted entity's canonical/original variants must not survive at
    the recorded positions - that would mean positions were left pointing at
    pre-substitution offsets instead of the replaced text (Appendix G.1)."""

    text = all_ui_fixtures["final_document"]
    for entity in all_ui_fixtures["entities"]:
        if not entity["substituted"]:
            continue
        original_forms = [entity["entity"], *entity["variants"]]
        for position in entity["positions"]:
            snippet = text[position:position + max(len(f) for f in original_forms)]
            assert not any(snippet.startswith(form) for form in original_forms), (
                f"{all_ui_fixtures['case_id']}: entity {entity['entity']!r} position {position} "
                f"still shows the original name (found {snippet[:40]!r})"
            )
