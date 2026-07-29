"""The replacement engine (plan P2.3) — string substitution over a document.

Two traps the plan names, and one it does not:

* **Descending length.** "ELIZABETH CARTER" is replaced before "Carter", or the
  short variant eats the long one and leaves "ELIZABETH Sullivan BENNETT".
* **Exact, case-sensitive match.** A differently-capitalized occurrence is Agent 1's
  job to report as an additional variant; the engine never guesses.
* **One pass, not a chain.** `str.replace` applied per pair rescans its own output,
  so a substitute containing another entity's real form would be replaced a second
  time. A single regex alternation, ordered longest-first, visits each character
  once.

`restore_original` is the inverse, needed by P2.5: B.7 persists only
`final_document`, so releasing a substitution can only put the real text back by
inverting the same map. That inversion is exact **iff** the map is injective, which
is what `core/substitutes.py`'s isomorphic assignment guarantees;
`invert_mapping` refuses rather than guessing when it is not.

**[DROPPED 2026-07-26]** No `PATTERNS` / `next_reserved`: identifier anonymization
(national ID, phone, license plate) was cut from scope entirely — this project
anonymizes names only. See CLAUDE.md and PRD Annex A.6.
"""

from __future__ import annotations

import re

from core.registry import normalize
from core.schemas import PRECEDENCE
from core.substitutes import TITLE_TOKENS, variant_map

# Words a surface form can contain without naming anybody. Three closed sets, none of
# them maintained here: the design's own 16-role precedence list broken into words (so
# "the defendant" and "the expert witness" are read as descriptions of a role rather
# than as names, and a role added to PRECEDENCE is covered without a second edit), the
# honorifics `core/substitutes.py` already copies across verbatim precisely because
# they carry no personal data, and the handful of English function words that would
# otherwise let a form match on "the" alone against an organization like
# "THE ESTATE OF ...".
#
# The cost is a surname that happens to be a title word — a witness named Justice
# would have one fewer name token than she has words. Nothing here rejects her; it
# only means a form has to carry some *other* part of her name to count.
NON_NAME_TOKENS = frozenset(
    {word for role in PRECEDENCE for word in role.split("_")}
    | set(TITLE_TOKENS)
    | {"the", "a", "an", "of", "and", "for", "in", "on", "to", "v", "vs"}
)

_WORDS = re.compile(r"[^\W\d_]+")


def name_tokens(text: str) -> set[str]:
    """The §T.6-normalized words in `text` that could belong to somebody's name.

    Single letters are not among them. An initial stands *for* a name word without
    being one, and counting it would make "Officer T. Kowalski" — the form the
    add-missed-entity demo is built on — fail to match "MARCUS KOWALSKI" over a
    letter that names nobody.
    """

    words = {word for word in _WORDS.findall(normalize(text)) if len(word) > 1}
    return words - NON_NAME_TOKENS


def is_surface_form(canonical: str, form: str) -> bool:
    """Is `form` a way of writing the name in `canonical`, and nothing more?

    The guard between "a shorter way of writing this person's name" and "a phrase
    that happens to refer to them". Both are true of `"the defendant"`, and only the
    first may be handed to `apply_replacements` — the engine replaces every
    occurrence of every form it is given, so accepting a role noun rewrites the whole
    document around it. The first live corpus run (P6, 2026-07-29) produced exactly
    that: 19 substituted mentions of a defendant named 4 times, and a §T.4.4
    collateral failure on 6 of 8 documents.

    The rule is containment, not overlap: every name word in `form` has to be one of
    the canonical's. Overlap was the first attempt and it is too generous by exactly
    the amount that matters — "the defendant property management company" shares
    *property* and *management* with "OAKRIDGE PROPERTY MANAGEMENT", so it would have
    been replaced as if it named the company. Containment costs nothing real: a form
    that adds words *around* the name ("Assistant District Attorney ELENA VOSS") is
    rejected here and still gets replaced, because the canonical matches inside it and
    a title is copied across verbatim anyway. What containment keeps is the form the
    canonical *cannot* reach — the bare surname, the shortened name — which is where
    the mentions actually are. Checked against all seven answer keys: every variant a
    human wrote satisfies it.

    Deliberately not symmetric with what a *human* would call a reference. Coreference
    is a judgment; comparing name words is arithmetic, and CLAUDE.md puts the
    arithmetic in `core/`. A form this rejects is a form the clerk can still add by
    hand — the flow the plan already relies on for Agent 1's misses — whereas a form
    it wrongly accepts is published text nobody can get back.
    """

    tokens = name_tokens(form)
    return bool(tokens and tokens <= name_tokens(canonical))


def fullest_name(forms: list[str]) -> str:
    """The form that carries the most of somebody's name, for B.1's canonical.

    "Fullest" measured in name words, then in the *absence* of everything else, then
    in characters. Plain length was the earlier rule and it is a proxy that a title
    breaks in the one direction that matters: "Officer MARCUS KOWALSKI" is six
    characters longer than "MARCUS KOWALSKI" and is not a fuller name, and a canonical
    wearing a rank cannot be matched against the same person's shorter mentions —
    which is the a1.0 leak, arrived at from the other end (P6, 2026-07-29).
    """

    def rank(form: str) -> tuple[int, int, int]:
        words = _WORDS.findall(normalize(form))
        names = name_tokens(form)
        return (len(names), -(len(words) - len(names)), len(form))

    return max(forms, key=rank)


def apply_replacements(document: str, mapping: dict[str, str]) -> str:
    """Replaces every key with its value in one left-to-right pass, longest first."""

    keys = [key for key in mapping if key]
    if not keys:
        return document
    pattern = re.compile("|".join(re.escape(key) for key in sorted(keys, key=len, reverse=True)))
    return pattern.sub(lambda match: mapping[match.group(0)], document)


def invert_mapping(mapping: dict[str, str]) -> dict[str, str]:
    """value -> key. Raises if two keys share a value: the document would then be
    unrecoverable, and silently picking one of the two rewrites the text."""

    inverted: dict[str, str] = {}
    for key, value in mapping.items():
        if value in inverted and inverted[value] != key:
            raise ValueError(
                f"replacement map is not injective: {inverted[value]!r} and {key!r} both "
                f"map to {value!r}, so the original text cannot be recovered from "
                f"final_document alone"
            )
        inverted[value] = key
    return inverted


def entity_variant_map(entity: dict) -> dict[str, str]:
    """The real -> substitute map for one B.7 entity, or {} if it is not substituted."""

    if not entity.get("substituted") or not entity.get("substitute"):
        return {}
    return variant_map(
        canonical=entity.get("entity", ""),
        variants=list(entity.get("variants") or []),
        structure=entity.get("structure") or {},
        title=entity.get("title"),
        substitute=entity["substitute"],
    )


def build_mapping(entities: list[dict]) -> dict[str, str]:
    """The document-wide real -> substitute map over every substituted entity."""

    mapping: dict[str, str] = {}
    for entity in entities:
        mapping.update(entity_variant_map(entity))
    return mapping


def restore_original(document: str, entities: list[dict]) -> str:
    """Undoes every substitution currently standing in `document`.

    Tolerates a non-injective map (a legacy P0-heuristic artifact) by resolving the
    ambiguity toward the *longest* real form, which is the canonical. That is lossy
    — "MICHAEL REYES" comes back as "MICHAEL ANTHONY REYES" — and is the reason
    fixtures are generated with isomorphic substitutes from Phase 2 onward.
    """

    mapping = build_mapping(entities)
    try:
        inverse = invert_mapping(mapping)
    except ValueError:
        inverse = {}
        for real, substitute in sorted(mapping.items(), key=lambda pair: len(pair[0]), reverse=True):
            inverse.setdefault(substitute, real)
    return apply_replacements(document, inverse)


def find_all(text: str, needle: str) -> list[int]:
    positions = []
    start = 0
    while needle:
        index = text.find(needle, start)
        if index == -1:
            break
        positions.append(index)
        start = index + 1
    return positions


def find_entity_positions(text: str, forms: list[str]) -> list[int]:
    """One position per physical mention, ascending.

    Forms are searched longest-first so a short variant that is itself a substring
    of a longer one already counted ("Preston" inside "Ms. Preston") does not
    double-count the same occurrence as two chips.
    """

    claimed: list[tuple[int, int]] = []
    for form in sorted({f for f in forms if f}, key=len, reverse=True):
        for start in find_all(text, form):
            end = start + len(form)
            if any(start < c_end and end > c_start for c_start, c_end in claimed):
                continue
            claimed.append((start, end))
    return sorted(start for start, _ in claimed)


def entity_forms(entity: dict) -> list[str]:
    """The surface forms an entity currently wears in `final_document`: the
    substitute's forms when it is substituted, the real ones when it is not."""

    mapping = entity_variant_map(entity)
    if mapping:
        return sorted(set(mapping.values()), key=len, reverse=True)
    forms = [entity.get("entity", ""), *(entity.get("variants") or [])]
    return sorted({f for f in forms if f}, key=len, reverse=True)
