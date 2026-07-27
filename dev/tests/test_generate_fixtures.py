"""Tier L0/unit: properties every generated fixture must hold.

Originally (2026-07-21) this file guarded the three bugs found in
`dev/generate_fixtures.py`'s own substitute heuristic (plan Appendix G). In Phase 2
that heuristic was deleted: the generator now runs on `core/substitutes.py` and
`core/replace.py`, so G.2 (case-insensitive bare-token matching) and the positional
swap are unit-tested at their real home in `dev/tests/test_substitutes.py`, and the
descending-length / single-pass discipline in `dev/tests/test_replace.py`.

What stays here is what only the *generated artifacts* can show:

G.1  positions index `final_document` (post-substitution), per the plan's Appendix
     E item 9 resolution, not the original document.
G.3  no two cases draw the same fictitious name — the generator shares one
     `SubstituteAssigner` across the whole pass for exactly this reason.

Plus two properties added with the Phase 2 rewiring: fixtures must be reproducible
(re-running the generator changes nothing) and substitutes must be isomorphic to the
name they replace, which is what keeps the substitution reversible.
"""

import json
from pathlib import Path

import pytest

from core.replace import entity_forms
from dev.generate_fixtures import generate_all

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"
NAMES = json.loads((REPO_ROOT / "names.json").read_text(encoding="utf-8"))


# --- G.3: one substitute pool across the whole generation pass -------------

def test_generated_fixtures_have_no_substitute_collisions():
    """The real regression: case_01/02/03's defendants and case_06's witness must
    not all resolve to the same fictitious name (Appendix G.3)."""

    substitutes_by_case = {}
    for path in sorted(FIXTURES_DIR.glob("case_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for entity in data["entities"]:
            if entity["substituted"]:
                substitutes_by_case.setdefault(entity["substitute"], []).append(path.stem)

    collisions = {name: cases for name, cases in substitutes_by_case.items() if len(cases) > 1}
    assert collisions == {}, collisions


def test_every_substitute_component_comes_from_names_json():
    """No invented names: `names.json` is a jurist-approvable artifact and the
    assigner may only hand out what is in it (CLAUDE.md)."""

    approved = set(NAMES["female_first_names"]) | set(NAMES["male_first_names"]) | set(NAMES["surnames"])
    for path in sorted(FIXTURES_DIR.glob("case_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for entity in data["entities"]:
            if entity["substituted"]:
                unapproved = set(entity["substitute"].split()) - approved
                assert unapproved == set(), f"{path.stem}: {unapproved}"


# --- isomorphism (Phase 2) --------------------------------------------------

def test_generated_substitutes_are_isomorphic_to_the_name_they_replace(all_ui_fixtures):
    """Same number of first names, same number of surnames, same gender pool.

    Shape-matching is not cosmetic: it is what keeps the real -> substitute map
    injective, and injectivity is the only reason a substitution can be released
    later from `final_document` alone. Hand-authored `state_*` fixtures predate the
    rule and are exempt; the eight generated ones are not.
    """

    if not all_ui_fixtures["case_id"].startswith("case_"):
        return
    for entity in all_ui_fixtures["entities"]:
        if not entity["substituted"]:
            continue
        structure = entity["structure"]
        tokens = entity["substitute"].split()
        assert len(tokens) == structure["first_names"] + structure["surnames"], entity["entity"]
        pool = (
            NAMES["female_first_names"] if entity["gender"] == "female" else NAMES["male_first_names"]
        )
        for token in tokens[: structure["first_names"]]:
            assert token in pool, f"{entity['entity']}: {token} not in the {entity['gender']} pool"
        for token in tokens[structure["first_names"] :]:
            assert token in NAMES["surnames"]


# --- reproducibility --------------------------------------------------------

def test_regenerating_the_fixtures_changes_nothing(tmp_path, monkeypatch):
    """The checked-in fixtures must be exactly what the generator produces today.

    A drifted fixture is worse than a missing one: the UI tests read `dev/fixtures/`
    directly, so a stale artifact keeps a green suite while the running app serves
    something else (which is how a July-22 review state survived the answer-key
    corrections, 2026-07-27)."""

    import dev.generate_fixtures as generator

    before = {p.name: p.read_text(encoding="utf-8") for p in sorted(FIXTURES_DIR.glob("case_*.json"))}
    monkeypatch.setattr(generator, "FIXTURES_DIR", tmp_path)
    generate_all()
    after = {p.name: p.read_text(encoding="utf-8") for p in sorted(tmp_path.glob("case_*.json"))}
    assert after == before


# --- G.1: positions index final_document, not the original document --------

def test_entity_positions_point_at_the_correct_surface_form_in_final_document(all_ui_fixtures):
    text = all_ui_fixtures["final_document"]
    for entity in all_ui_fixtures["entities"]:
        forms = entity_forms(entity)
        for position in entity["positions"]:
            snippet = text[position : position + max(len(f) for f in forms)]
            assert any(snippet.startswith(form) for form in forms), (
                f"{all_ui_fixtures['case_id']}: entity {entity['entity']!r} position {position} "
                f"does not match any of {forms!r} (found {snippet[:40]!r})"
            )


def test_substituted_entity_original_name_absent_from_final_document(all_ui_fixtures):
    """A substituted entity's canonical/original variants must not survive at the
    recorded positions — that would mean positions were left pointing at
    pre-substitution offsets instead of the replaced text (Appendix G.1)."""

    text = all_ui_fixtures["final_document"]
    for entity in all_ui_fixtures["entities"]:
        if not entity["substituted"]:
            continue
        original_forms = [entity["entity"], *entity["variants"]]
        for position in entity["positions"]:
            snippet = text[position : position + max(len(f) for f in original_forms)]
            assert not any(snippet.startswith(form) for form in original_forms), (
                f"{all_ui_fixtures['case_id']}: entity {entity['entity']!r} position {position} "
                f"still shows the original name (found {snippet[:40]!r})"
            )
