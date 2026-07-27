"""Tests for core/substitutes.py (plan P2.2 — "the heavy piece of the phase").

Test-first per CLAUDE.md: written before core/substitutes.py exists. All L1
(`unit`), no key. Checklist covered (§T.3, core/substitutes.py row):

  · isomorphism — gender, first-name/surname counts, married-name ending
    (the *Elizabeth Carter Bennett -> Margaret Sullivan Bradford* shape)
  · variant derivation by positional component swap, title copied verbatim
    ("Mrs. Carter" -> "Mrs. Sullivan")
  · deterministic by order of appearance (same input twice -> same assignments)
  · exhausted list raises ListExhausted

Plus one property the plan does not name but the document core cannot do without:
the real->substitute variant map must be **injective**. B.7 stores only
`final_document`, so releasing a substitution (clerk re-tags an anonymized party as
must-not-touch) can only put the real text back by inverting that map. Two real
forms collapsing onto one substitute form makes that inversion ambiguous and the
original text unrecoverable — which is exactly what the P0 fixture heuristic did
("MICHAEL ANTHONY REYES" and "MICHAEL REYES" both -> "Richard Bradford").
"""

import pytest

from core import substitutes
from core.substitutes import IndeterminateGender, ListExhausted, SubstituteAssigner

# The design's worked example (plan Appendix A.4 / B.6): 1 first name, 2 surnames,
# the second of them a married surname.
CARTER_BENNETT = {"first_names": 1, "surnames": 2, "married_surname": True}
TWO_FIRST_ONE_SURNAME = {"first_names": 2, "surnames": 1, "married_surname": False}
ONE_ONE = {"first_names": 1, "surnames": 1, "married_surname": False}
FIRST_NAME_ONLY = {"first_names": 1, "surnames": 0, "married_surname": False}


@pytest.fixture
def names():
    return substitutes.load_names()


# ── name parsing ────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_split_canonical_uses_the_declared_structure():
    parts = substitutes.split_canonical("ELIZABETH CARTER BENNETT", CARTER_BENNETT)
    assert parts.first_names == ("ELIZABETH",)
    assert parts.surnames == ("CARTER", "BENNETT")
    assert parts.title is None


@pytest.mark.unit
def test_split_canonical_strips_a_leading_title():
    parts = substitutes.split_canonical("Mrs. ELIZABETH CARTER", ONE_ONE, title="Mrs.")
    assert parts.title == "Mrs."
    assert parts.first_names == ("ELIZABETH",)
    assert parts.surnames == ("CARTER",)


@pytest.mark.unit
def test_split_canonical_handles_a_first_name_only_person():
    """B.3 relaxed surnames to >= 0 (case 5's KATIA): faithfulness to the document
    outranks assuming a surname exists."""

    parts = substitutes.split_canonical("KATIA", FIRST_NAME_ONLY)
    assert parts.first_names == ("KATIA",)
    assert parts.surnames == ()


@pytest.mark.unit
def test_parse_substitute_falls_back_when_the_shape_does_not_match():
    """P0's fixture heuristic emitted a 2-token substitute for a {2,1} person.
    Reading it through the *real* structure would call "Richard" a first name and
    nothing a surname; the fallback splits on the last token instead, so already
    persisted artifacts stay invertible."""

    parts = substitutes.parse_substitute("Richard Bradford", TWO_FIRST_ONE_SURNAME)
    assert parts.first_names == ("Richard",)
    assert parts.surnames == ("Bradford",)


# ── assignment: isomorphism ─────────────────────────────────────────────────


@pytest.mark.unit
def test_assign_is_isomorphic_in_shape(names):
    assigner = SubstituteAssigner(names)
    substitute = assigner.assign(gender="female", structure=CARTER_BENNETT)
    tokens = substitute.split()
    assert len(tokens) == 3
    assert tokens[0] in names["female_first_names"]
    assert tokens[1] in names["surnames"]
    assert tokens[2] in names["surnames"]


@pytest.mark.unit
def test_assign_is_isomorphic_in_gender(names):
    assigner = SubstituteAssigner(names)
    female = assigner.assign(gender="female", structure=ONE_ONE)
    male = assigner.assign(gender="male", structure=ONE_ONE)
    assert female.split()[0] in names["female_first_names"]
    assert male.split()[0] in names["male_first_names"]


@pytest.mark.unit
def test_assign_mirrors_a_first_name_only_person(names):
    assigner = SubstituteAssigner(names)
    substitute = assigner.assign(gender="female", structure=FIRST_NAME_ONLY)
    assert substitute in names["female_first_names"]


@pytest.mark.unit
def test_assign_is_deterministic_by_order_of_appearance(names):
    sequence = [("male", TWO_FIRST_ONE_SURNAME), ("female", ONE_ONE), ("male", ONE_ONE)]
    first = [SubstituteAssigner(names).assign(gender=g, structure=s) for g, s in sequence]

    running = SubstituteAssigner(names)
    second = [running.assign(gender=g, structure=s) for g, s in sequence]
    again = SubstituteAssigner(names)
    third = [again.assign(gender=g, structure=s) for g, s in sequence]
    assert second == third
    # each fresh assigner restarts at the top of the list, so the *first* call of
    # each of those single-use assigners agrees with the running one's first call
    assert first[0] == second[0]


@pytest.mark.unit
def test_assign_never_reuses_a_name_within_a_document(names):
    assigner = SubstituteAssigner(names)
    assigned = [assigner.assign(gender="male", structure=ONE_ONE) for _ in range(5)]
    firsts = [s.split()[0] for s in assigned]
    surnames = [s.split()[1] for s in assigned]
    assert len(set(assigned)) == 5
    assert len(set(firsts)) == 5
    assert len(set(surnames)) == 5


@pytest.mark.unit
def test_assign_skips_names_already_in_use(names):
    """A rebuild seeds the assigner with the substitutes already standing in the
    document, so a newly-classified entity cannot be handed a name another entity
    is already wearing."""

    taken = SubstituteAssigner(names).assign(gender="male", structure=ONE_ONE)
    assigner = SubstituteAssigner(names, used=[taken])
    fresh = assigner.assign(gender="male", structure=ONE_ONE)
    assert fresh != taken
    assert fresh.split()[0] != taken.split()[0]
    assert fresh.split()[1] != taken.split()[1]


@pytest.mark.unit
def test_assign_raises_list_exhausted(names):
    """No collision-avoidance and no wraparound (design v2.8): the assigner walks
    the approved list once. Running off the end is `ListExhausted`, which the
    orchestrator turns into an `exhausted_list` escalation (B.5) — never a reused
    or invented name."""

    assigner = SubstituteAssigner(names)
    with pytest.raises(ListExhausted):
        for _ in range(len(names["male_first_names"]) + 1):
            assigner.assign(gender="male", structure=ONE_ONE)


@pytest.mark.unit
def test_assign_raises_list_exhausted_on_surnames_too(names):
    assigner = SubstituteAssigner(names)
    with pytest.raises(ListExhausted):
        # two surnames per call burns the 25-surname list before the first names
        for _ in range(len(names["surnames"]) // 2 + 2):
            assigner.assign(gender="female", structure=CARTER_BENNETT)


@pytest.mark.unit
def test_assign_refuses_an_indeterminate_gender(names):
    """`not_applicable` on a natural person is not a pool the assigner may guess
    from; it is B.5's `indeterminate_gender` escalation."""

    assigner = SubstituteAssigner(names)
    with pytest.raises(IndeterminateGender):
        assigner.assign(gender="not_applicable", structure=ONE_ONE)


@pytest.mark.unit
def test_assign_refuses_a_nameless_shape(names):
    """{0 first names, 0 surnames} is the legal_entity/institution shape (B.3) —
    below the BOUNDARY, so it is never substituted. Being asked anyway is a bug in
    the caller, not a name to invent."""

    assigner = SubstituteAssigner(names)
    with pytest.raises(ValueError):
        assigner.assign(
            gender="not_applicable",
            structure={"first_names": 0, "surnames": 0, "married_surname": False},
        )


# ── variant derivation ──────────────────────────────────────────────────────


@pytest.mark.unit
def test_variant_map_swaps_components_positionally():
    mapping = substitutes.variant_map(
        canonical="ELIZABETH CARTER BENNETT",
        variants=["ELIZABETH CARTER", "Mrs. Carter"],
        structure=CARTER_BENNETT,
        title="Mrs.",
        substitute="Margaret Sullivan Bradford",
    )
    assert mapping["ELIZABETH CARTER BENNETT"] == "Margaret Sullivan Bradford"
    assert mapping["ELIZABETH CARTER"] == "Margaret Sullivan"
    assert mapping["Mrs. Carter"] == "Mrs. Sullivan"


@pytest.mark.unit
def test_variant_map_keeps_the_substitute_spelled_as_names_json_spells_it():
    """The engine swaps components, it does not restyle them: a substitute drawn
    from `names.json` keeps that file's capitalization even where the real name it
    replaces was ALL CAPS (a case caption). `names.json` is a jurist-approvable
    artifact, and rewriting the approved spelling per occurrence would put a form
    in the document that nobody signed off on. Pinned because it is visible in
    every fixture ("STATE v. Richard Bradford") and reads like an oversight."""

    mapping = substitutes.variant_map(
        canonical="ELIZABETH CARTER BENNETT",
        variants=[],
        structure=CARTER_BENNETT,
        title=None,
        substitute="Margaret Sullivan Bradford",
    )
    assert mapping["ELIZABETH CARTER BENNETT"] == "Margaret Sullivan Bradford"


@pytest.mark.unit
def test_variant_map_copies_the_title_verbatim():
    mapping = substitutes.variant_map(
        canonical="MARCUS KOWALSKI",
        variants=["Officer Kowalski"],
        structure=ONE_ONE,
        title="Officer",
        substitute="Charles Bradford",
    )
    assert mapping["Officer Kowalski"] == "Officer Bradford"


@pytest.mark.unit
def test_variant_map_handles_a_bare_surname():
    mapping = substitutes.variant_map(
        canonical="DOROTHY MAE PRESTON",
        variants=["DOROTHY PRESTON", "Ms. Preston", "Preston"],
        structure=TWO_FIRST_ONE_SURNAME,
        title="Ms.",
        substitute="Margaret Eleanor Pemberton",
    )
    assert mapping["DOROTHY MAE PRESTON"] == "Margaret Eleanor Pemberton"
    assert mapping["DOROTHY PRESTON"] == "Margaret Pemberton"
    assert mapping["Ms. Preston"] == "Ms. Pemberton"
    assert mapping["Preston"] == "Pemberton"


@pytest.mark.unit
def test_variant_map_handles_a_bare_first_name():
    mapping = substitutes.variant_map(
        canonical="DOROTHY MAE PRESTON",
        variants=["Dorothy"],
        structure=TWO_FIRST_ONE_SURNAME,
        title=None,
        substitute="Margaret Eleanor Pemberton",
    )
    assert mapping["Dorothy"] == "Margaret"


@pytest.mark.unit
def test_variant_map_of_an_isomorphic_substitute_is_injective():
    """The property the P0 heuristic broke: an isomorphic substitute keeps every
    real surface form distinguishable in the output, so `final_document` alone is
    enough to put the real names back."""

    mapping = substitutes.variant_map(
        canonical="MICHAEL ANTHONY REYES",
        variants=["MICHAEL REYES", "Mr. Reyes"],
        structure=TWO_FIRST_ONE_SURNAME,
        title="Mr.",
        substitute="Richard Thomas Sullivan",
    )
    assert mapping["MICHAEL ANTHONY REYES"] == "Richard Thomas Sullivan"
    assert mapping["MICHAEL REYES"] == "Richard Sullivan"
    assert mapping["Mr. Reyes"] == "Mr. Sullivan"
    assert len(set(mapping.values())) == len(mapping)


@pytest.mark.unit
def test_variant_map_never_repeats_a_component_when_clamping():
    """A legacy 2-token substitute cannot represent a 2-first-name canonical. It
    must clamp to the components it has ("Richard Bradford"), never stutter
    ("Richard Richard Bradford")."""

    mapping = substitutes.variant_map(
        canonical="MICHAEL ANTHONY REYES",
        variants=["Mr. Reyes"],
        structure=TWO_FIRST_ONE_SURNAME,
        title="Mr.",
        substitute="Richard Bradford",
    )
    assert mapping["MICHAEL ANTHONY REYES"] == "Richard Bradford"
    assert mapping["Mr. Reyes"] == "Mr. Bradford"


@pytest.mark.unit
def test_variant_map_leaves_an_unrecognized_form_on_the_full_substitute():
    """A variant whose tokens do not correspond to any canonical component (the
    agent reported something the structure does not explain) falls back to the
    whole substitute rather than emitting a half-anonymized form."""

    mapping = substitutes.variant_map(
        canonical="HELEN BRENNAN",
        variants=["the tenant Brennan-Wu"],
        structure=ONE_ONE,
        title=None,
        substitute="Susan Winslow",
    )
    assert mapping["the tenant Brennan-Wu"] == "Susan Winslow"


@pytest.mark.unit
def test_variant_map_of_a_first_name_only_person():
    mapping = substitutes.variant_map(
        canonical="KATIA",
        variants=[],
        structure=FIRST_NAME_ONLY,
        title=None,
        substitute="Margaret",
    )
    assert mapping == {"KATIA": "Margaret"}
