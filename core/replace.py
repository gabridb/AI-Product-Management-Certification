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

from core.substitutes import variant_map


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
