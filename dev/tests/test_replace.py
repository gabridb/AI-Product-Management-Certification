"""Tests for core/replace.py (plan P2.3 — the replacement engine).

Test-first per CLAUDE.md: written before core/replace.py exists. All L1 (`unit`),
no key. Checklist covered (§T.3, core/replace.py row):

  · descending-length ordering ("ELIZABETH CARTER" before "Carter")
  · exact case/accent match, no fuzzy
  · full-document diff: after replacing case 1's variants, every non-entity
    character is unchanged

Plus the inverse direction (`restore_original`), which P2.5 needs and the plan's
checklist does not name: B.7 stores only `final_document`, so releasing a
substitution has to recover the real text by inverting the same map.

**[DROPPED 2026-07-26]** No PATTERNS / next_reserved tests: identifier
anonymization (SSN, phone, plate) is out of scope entirely — names only.
"""

import json
from pathlib import Path

import pytest

from core import replace

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"

CASE_1_MAP = {
    "ELIZABETH CARTER BENNETT": "MARGARET SULLIVAN BRADFORD",
    "ELIZABETH CARTER": "MARGARET SULLIVAN",
    "Mrs. Carter": "Mrs. Sullivan",
    "Carter": "Sullivan",
}


@pytest.mark.unit
def test_longest_variant_replaces_first():
    """The trap the plan names: replacing "Carter" first would leave
    "ELIZABETH Sullivan BENNETT" and break the longer variant."""

    document = "ELIZABETH CARTER BENNETT appeared. ELIZABETH CARTER testified."
    out = replace.apply_replacements(document, CASE_1_MAP)
    assert out == "MARGARET SULLIVAN BRADFORD appeared. MARGARET SULLIVAN testified."


@pytest.mark.unit
def test_all_variants_of_all_mentions_are_replaced():
    document = (
        "IN RE ELIZABETH CARTER BENNETT\n\n"
        "Mrs. Carter filed the petition. ELIZABETH CARTER was present.\n"
        "Carter seeks relief."
    )
    out = replace.apply_replacements(document, CASE_1_MAP)
    for real in CASE_1_MAP:
        assert real not in out
    # four physical mentions, each carrying the substitute surname in the casing
    # the map assigned it (the engine does not restyle names — see test_substitutes)
    assert out.casefold().count("sullivan") == 4


@pytest.mark.unit
def test_replacement_output_is_not_itself_rescanned():
    """A single left-to-right pass, not a chain of str.replace: if a substitute
    contains a key, chaining would replace it a second time."""

    out = replace.apply_replacements("Ruiz testified.", {"Ruiz": "Marsh Ruiz", "Marsh": "Delaney"})
    assert out == "Marsh Ruiz testified."


@pytest.mark.unit
def test_matching_is_case_sensitive():
    """Exact match only. A differently-capitalized occurrence is Agent 1's job to
    report as an additional variant; the engine does not guess (plan P2.3)."""

    out = replace.apply_replacements("carter and CARTER and Carter", CASE_1_MAP)
    assert out == "carter and CARTER and Sullivan"


@pytest.mark.unit
def test_empty_mapping_is_the_identity():
    assert replace.apply_replacements("nothing to do", {}) == "nothing to do"


@pytest.mark.unit
def test_full_document_diff_touches_nothing_but_the_entity():
    """§T.3's diff test: strike the entity's forms out of both sides and what is
    left must be character-identical."""

    document = (
        "IN THE DISTRICT COURT\nCASE NO. 24-CV-07001\n\n"
        "ELIZABETH CARTER BENNETT v. CASCADE RETAIL HOLDINGS INC.\n\n"
        "Mrs. Carter alleges breach of a commercial lease. Carter seeks $18,500.\n"
    )
    out = replace.apply_replacements(document, CASE_1_MAP)

    stripped_in = document
    for real in sorted(CASE_1_MAP, key=len, reverse=True):
        stripped_in = stripped_in.replace(real, "\0")
    stripped_out = out
    for sub in sorted(CASE_1_MAP.values(), key=len, reverse=True):
        stripped_out = stripped_out.replace(sub, "\0")
    assert stripped_in == stripped_out


# ── inversion ───────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_invert_mapping_round_trips():
    document = "ELIZABETH CARTER BENNETT and Mrs. Carter and Carter."
    out = replace.apply_replacements(document, CASE_1_MAP)
    back = replace.apply_replacements(out, replace.invert_mapping(CASE_1_MAP))
    assert back == document


@pytest.mark.unit
def test_invert_mapping_rejects_a_non_injective_map():
    """Two real forms collapsing onto one substitute form makes the original text
    unrecoverable from `final_document` — the only document B.7 stores. Refusing
    loudly beats guessing which form stood at a given offset."""

    with pytest.raises(ValueError):
        replace.invert_mapping({"MICHAEL ANTHONY REYES": "Richard Bradford",
                                "MICHAEL REYES": "Richard Bradford"})


# ── entity-level helpers ────────────────────────────────────────────────────


ENTITIES = [
    {
        "entity": "DOROTHY MAE PRESTON",
        "variants": ["Ms. Preston", "Preston"],
        "structure": {"first_names": 2, "surnames": 1, "married_surname": False},
        "title": "Ms.",
        "substitute": "Margaret Eleanor Pemberton",
        "substituted": True,
    },
    {
        "entity": "OAKRIDGE PROPERTY MANAGEMENT",
        "variants": [],
        "structure": {"first_names": 0, "surnames": 0, "married_surname": False},
        "title": None,
        "substitute": None,
        "substituted": False,
    },
]


@pytest.mark.unit
def test_build_mapping_covers_only_substituted_entities():
    mapping = replace.build_mapping(ENTITIES)
    assert set(mapping) == {"DOROTHY MAE PRESTON", "Ms. Preston", "Preston"}
    assert "OAKRIDGE PROPERTY MANAGEMENT" not in mapping


@pytest.mark.unit
def test_restore_original_undoes_the_document():
    original = "DOROTHY MAE PRESTON, also Ms. Preston, also Preston, sued OAKRIDGE PROPERTY MANAGEMENT."
    final = replace.apply_replacements(original, replace.build_mapping(ENTITIES))
    assert "Preston" not in final
    assert replace.restore_original(final, ENTITIES) == original


@pytest.mark.unit
def test_find_entity_positions_does_not_double_count_a_nested_variant():
    """"Preston" is a substring of "Ms. Preston": counting both would give two
    chips over one physical mention."""

    text = "Ms. Preston testified. Preston was cross-examined."
    assert replace.find_entity_positions(text, ["Preston", "Ms. Preston"]) == [0, 23]


@pytest.mark.unit
def test_find_entity_positions_is_ascending():
    text = "Sullivan ... MARGARET SULLIVAN ... Sullivan"
    positions = replace.find_entity_positions(text, ["Sullivan", "MARGARET SULLIVAN"])
    assert positions == sorted(positions)


# ── the shipped artifacts round-trip ────────────────────────────────────────


def _fixtures():
    return sorted(FIXTURES_DIR.glob("*.json"))


@pytest.mark.unit
@pytest.mark.parametrize("path", _fixtures(), ids=lambda p: p.stem)
def test_every_fixture_round_trips_through_the_engine(path):
    """The invariant P2.5's rebuild rests on: for every shipped B.7 artifact,
    inverting the substitutions and re-applying them reproduces `final_document`
    byte for byte. If it does not, correcting one role would silently rewrite the
    rest of the document."""

    state = json.loads(path.read_text(encoding="utf-8"))
    final = state["final_document"]
    original = replace.restore_original(final, state["entities"])
    assert replace.apply_replacements(original, replace.build_mapping(state["entities"])) == final


@pytest.mark.unit
@pytest.mark.parametrize("path", _fixtures(), ids=lambda p: p.stem)
def test_every_fixture_map_is_injective(path):
    """The stronger form of the round-trip test above, and the one that bites.

    Round-tripping alone passes even on a collapsed map, because `restore_original`
    resolves the ambiguity toward the canonical and re-applying maps it straight
    back — the corruption is invisible from `final_document`'s side and shows up
    only in the *restored* text ("MICHAEL REYES" returning as "MICHAEL ANTHONY
    REYES"). Injectivity is what actually rules that out, and it is why fixtures
    are generated with isomorphic substitutes from Phase 2 on."""

    state = json.loads(path.read_text(encoding="utf-8"))
    mapping = replace.build_mapping(state["entities"])
    replace.invert_mapping(mapping)  # raises if two real forms share a substitute form


@pytest.mark.unit
@pytest.mark.parametrize("path", _fixtures(), ids=lambda p: p.stem)
def test_no_real_name_survives_a_restore_and_replace_cycle(path):
    """The restored document must actually carry the real names back — otherwise
    `restore_original` is a no-op that only *looks* like it inverted anything."""

    state = json.loads(path.read_text(encoding="utf-8"))
    original = replace.restore_original(state["final_document"], state["entities"])
    for entity in state["entities"]:
        if entity.get("substituted"):
            assert entity["entity"] in original, entity["entity"]
            assert entity["substitute"] not in original


# --- Name-bearing surface forms (P6, 2026-07-29) --------------------------------------
#
# The first live corpus run reported `"the defendant"`, `"the plaintiff"` and
# `"the witness"` as *variants*, and the engine dutifully replaced every occurrence
# with a fictitious name: 19 substituted mentions where the document has 4, and a
# published text reading "Richard Thomas Sullivan moved to suppress". P5's a1.1 fixed
# a leak by telling the model that short forms carry most of the mentions; this is
# that instruction over-generalized into role nouns, and it fails §T.4.4 on 6 of the
# 8 documents. Which strings name a person is Agent 1's finding — but whether a string
# carries any of that person's *name* is arithmetic, so it is checked here.


@pytest.mark.unit
@pytest.mark.parametrize(
    "canonical, form",
    [
        ("MICHAEL ANTHONY REYES", "MICHAEL REYES"),
        ("MICHAEL ANTHONY REYES", "Mr. Reyes"),
        ("DOROTHY MAE PRESTON", "Preston"),
        ("ADRIAN FOSS", "Dr. Foss"),
        ("Officer MARCUS KOWALSKI", "Officer Kowalski"),
        ("OAKRIDGE PROPERTY MANAGEMENT", "Oakridge"),
        # Accents and case are §T.6's business, not this check's.
        ("ROSALIND OYELARAN", "OYELARÁN"),
    ],
)
def test_a_form_carrying_a_name_token_is_a_surface_form(canonical, form):
    assert replace.is_surface_form(canonical, form)


@pytest.mark.unit
@pytest.mark.parametrize(
    "canonical, form",
    [
        ("MICHAEL ANTHONY REYES", "the defendant"),
        ("HELEN BRENNAN", "the plaintiff"),
        ("DOROTHY MAE PRESTON", "the witness"),
        ("OAKRIDGE PROPERTY MANAGEMENT", "the defendant"),
        # The trap a bare token-intersection would fall into: the title is shared,
        # the name is not, and "the Judge" occurs all over a ruling.
        ("Judge RENATA IBARRA", "the Judge"),
        ("ELENA VOSS", "the prosecutor"),
        ("ADRIAN FOSS", "the expert witness"),
        ("MALCOLM HARTLEY", ""),
        # Overlap is not enough, and this is the phrase that showed why: it shares
        # two words with the company and describes it rather than naming it.
        ("OAKRIDGE PROPERTY MANAGEMENT", "the defendant property management company"),
    ],
)
def test_a_role_descriptor_is_not_a_surface_form(canonical, form):
    assert not replace.is_surface_form(canonical, form)


@pytest.mark.unit
def test_a_form_that_wraps_the_name_in_extra_words_is_not_a_variant():
    """Rejected, and nothing is lost by rejecting it: `apply_replacements` finds the
    canonical *inside* the phrase, and `core/substitutes.variant_map` copies titles
    across verbatim, so the mention is covered either way. Listing it would only give
    the engine a longer key that means the same thing."""

    assert not replace.is_surface_form("ELENA VOSS", "Assistant District Attorney ELENA VOSS")
    assert replace.apply_replacements(
        "Assistant District Attorney ELENA VOSS appeared.", {"ELENA VOSS": "MARY SULLIVAN"}
    ) == "Assistant District Attorney MARY SULLIVAN appeared."


@pytest.mark.unit
def test_an_initial_stands_for_a_name_word_without_being_one():
    """"Officer T. Kowalski" is the form the add-missed-entity demo turns on, and
    under a literal word-for-word containment rule the "T" would sink it."""

    assert replace.is_surface_form("MARCUS KOWALSKI", "Officer T. Kowalski")
    assert replace.is_surface_form("DOROTHY MAE PRESTON", "D. PRESTON")


@pytest.mark.unit
def test_every_variant_in_every_answer_key_is_a_surface_form():
    """The rule is only defensible if it agrees with the humans who wrote the keys.

    This is the check that chose containment over overlap: run against all seven keys
    before the rule was tightened, and again after.
    """

    import json

    keys = sorted((REPO_ROOT / "dev" / "cases").glob("*/answer_key.json"))
    assert len(keys) == 7
    for path in keys:
        key = json.loads(path.read_text(encoding="utf-8"))
        for entity in key["entities"]:
            for variant in entity.get("variants") or []:
                assert replace.is_surface_form(entity["canonical"], variant), (
                    path.parent.name,
                    entity["canonical"],
                    variant,
                )


@pytest.mark.unit
def test_the_role_words_come_from_precedence_rather_than_a_hand_list():
    """A denylist maintained by hand is the thing that goes stale (the standing
    complaint about `BOILERPLATE_WORDS`). These words are the design's own closed
    16-role list, so a role added there is covered here without a second edit."""

    from core.schemas import PRECEDENCE

    for role in PRECEDENCE:
        for word in role.split("_"):
            assert word in replace.NON_NAME_TOKENS, role


@pytest.mark.unit
def test_a_canonical_with_no_name_token_of_its_own_is_not_a_name():
    """Reflexivity is the honest base case, and it doubles as the check on an entity
    whose *canonical* is a descriptor: "the defendant" does not name anybody, so it
    cannot be a surface form of itself and must never become an entity."""

    assert replace.is_surface_form("HELEN BRENNAN", "HELEN BRENNAN")
    assert not replace.is_surface_form("the defendant", "the defendant")
