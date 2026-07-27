"""Substitute assignment and isomorphic variant generation (plan P2.2).

Two jobs, both pure structure — no judgment, no model (CLAUDE.md's guiding
principle). The agent decides *what role a person plays*; this module decides
*which approved name stands in for them* and *what that name looks like in every
place the real one appeared*.

**Isomorphism.** A substitute mirrors the shape the classifier reported: same
gender pool, same number of first names, same number of surnames (`married_surname`
is carried by that second surname — plan Appendix A.4's worked example,
*Elizabeth Carter Bennett -> Margaret Sullivan Bradford*). Shape-matching is not
cosmetic: it is what keeps the real->substitute map **injective**, and injectivity
is what makes the substitution reversible. B.7 persists only `final_document`, so
the only way to release a substitution later (P2.5, when a clerk re-tags an
anonymized party as must-not-touch) is to invert that map. `dev/generate_fixtures.py`'s
P0 heuristic always emitted a two-token name, which collapsed
"MICHAEL ANTHONY REYES" and "MICHAEL REYES" onto the same "Richard Bradford" and
made the original text unrecoverable.

**No collision-avoidance, no wraparound** (design v2.8): the assigner walks the
approved list once, in order of appearance. Running off the end raises
`ListExhausted`, which the orchestrator turns into an `exhausted_list` escalation
(B.5) — it never reuses a name and never invents one. `names.json` is a
jurist-approvable artifact; this module only consumes it.

The one addition to that rule is `used`: a rebuild seeds the assigner with the
substitutes already standing in the document so a newly-classified entity cannot
be handed a name another entity in the *same* document is already wearing. That is
not the semantic collision-avoidance v2.8 removed (which compared substitutes to
real names); it is the arithmetic that keeps one document's map injective.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
NAMES_PATH = REPO_ROOT / "names.json"

# Honorifics and forms of address that may lead a variant. They are copied into the
# substitute verbatim (plan P2.2: "Titles copy across as-is") — a title carries no
# personal data, and dropping it would change how the sentence reads.
TITLE_TOKENS = {
    "mr", "mrs", "ms", "miss", "dr", "prof", "hon", "judge", "justice",
    "officer", "sgt", "sergeant", "det", "detective", "atty", "counsel",
}


class ListExhausted(RuntimeError):
    """The approved substitute list ran out. -> `exhausted_list` escalation (B.5)."""


class IndeterminateGender(ValueError):
    """A natural person whose gender the classifier could not resolve.

    Not something to guess a pool for: it is B.5's `indeterminate_gender`
    escalation, i.e. a human decision.
    """


@dataclass(frozen=True)
class NameParts:
    """A name split into the components the positional swap maps across."""

    title: str | None
    first_names: tuple[str, ...]
    surnames: tuple[str, ...]


def load_names(path: Path = NAMES_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _key(token: str) -> str:
    """Comparison form for a single token: case- and punctuation-insensitive."""

    return token.casefold().strip(" .,;:'\"()")


def _is_title_token(token: str, title: str | None) -> bool:
    key = _key(token)
    return bool(key) and (key in TITLE_TOKENS or (title is not None and key == _key(title)))


def split_canonical(canonical: str, structure: dict, title: str | None = None) -> NameParts:
    """Splits a real name into first names and surnames using the *declared*
    structure (B.3), not a guess about which token looks like a surname."""

    tokens = canonical.split()
    leading_title = None
    if tokens and _is_title_token(tokens[0], title):
        leading_title = tokens[0]
        tokens = tokens[1:]
    count = min(int(structure.get("first_names", 0) or 0), len(tokens))
    return NameParts(leading_title, tuple(tokens[:count]), tuple(tokens[count:]))


def parse_substitute(substitute: str, structure: dict) -> NameParts:
    """Splits an already-assigned substitute back into components.

    Prefers the entity's declared structure, which is exact for anything this
    module assigned. Falls back to "last token is the surname" when the substitute
    does not have the declared shape — that is how a legacy P0-heuristic artifact
    (two tokens for a {2 first names, 1 surname} person) stays readable rather than
    being misparsed into a surname-less name.
    """

    tokens = substitute.split()
    first_count = int(structure.get("first_names", 0) or 0)
    surname_count = int(structure.get("surnames", 0) or 0)
    if first_count + surname_count == len(tokens) and tokens:
        return NameParts(None, tuple(tokens[:first_count]), tuple(tokens[first_count:]))
    if len(tokens) <= 1:
        return NameParts(None, tuple(tokens), ())
    return NameParts(None, tuple(tokens[:-1]), (tokens[-1],))


class SubstituteAssigner:
    """Hands out names from `names.json`, in list order, one document at a time."""

    def __init__(self, names: dict, used: Iterable[str] = ()):
        self._names = names
        self._cursors = {"female": 0, "male": 0, "surnames": 0}
        self._used: set[str] = set()
        for name in used:
            if name:
                self._used.update(str(name).split())

    @property
    def used(self) -> set[str]:
        return set(self._used)

    def assign(self, *, gender: str, structure: dict) -> str:
        first_count = int(structure.get("first_names", 0) or 0)
        surname_count = int(structure.get("surnames", 0) or 0)

        if first_count + surname_count == 0:
            raise ValueError(
                "cannot build a substitute for a name with no first names and no "
                "surnames — that is the legal_entity/institution shape (B.3), which "
                "sits below the BOUNDARY and is never substituted"
            )

        first_names: list[str] = []
        if first_count:
            if gender == "female":
                pool_key, pool = "female", self._names["female_first_names"]
            elif gender == "male":
                pool_key, pool = "male", self._names["male_first_names"]
            else:
                raise IndeterminateGender(
                    f"gender {gender!r} gives no first-name pool to draw from; this is "
                    f"an `indeterminate_gender` escalation (B.5), not a coin flip"
                )
            first_names = self._take(pool_key, pool, first_count)

        surnames = self._take("surnames", self._names["surnames"], surname_count)

        chosen = first_names + surnames
        self._used.update(chosen)
        return " ".join(chosen)

    def _take(self, pool_key: str, pool: list[str], count: int) -> list[str]:
        if count <= 0:
            return []
        taken: list[str] = []
        cursor = self._cursors[pool_key]
        while len(taken) < count:
            if cursor >= len(pool):
                self._cursors[pool_key] = cursor
                raise ListExhausted(
                    f"names.json's {pool_key} list is exhausted after {len(pool)} entries; "
                    f"escalate as `exhausted_list` rather than reusing a name"
                )
            candidate = pool[cursor]
            cursor += 1
            if candidate in self._used:
                continue
            taken.append(candidate)
        self._cursors[pool_key] = cursor
        return taken


def _component_slots(form: str, real: NameParts, title: str | None) -> tuple[str | None, list[tuple[str, int]]] | None:
    """Which components of the real name a surface form is made of.

    Returns (leading title or None, [("first"|"surname", index), ...]), or None if
    any token does not correspond to a component — the caller then falls back to
    the full substitute rather than emitting a half-anonymized string.
    """

    tokens = form.split()
    leading_title = None
    if tokens and _is_title_token(tokens[0], title):
        leading_title, tokens = tokens[0], tokens[1:]

    slots: list[tuple[str, int]] = []
    for token in tokens:
        key = _key(token)
        for index, first in enumerate(real.first_names):
            if key == _key(first):
                slots.append(("first", index))
                break
        else:
            for index, surname in enumerate(real.surnames):
                if key == _key(surname):
                    slots.append(("surname", index))
                    break
            else:
                return None
    if not slots:
        return None
    return leading_title, slots


def variant_map(
    canonical: str,
    variants: list[str],
    structure: dict,
    title: str | None,
    substitute: str,
) -> dict[str, str]:
    """real surface form -> substitute surface form, for the canonical and each variant.

    The rule (plan P2.2): map first-name -> first-name and surname -> surname by
    position, reconstruct the variant by swapping those components, copy titles
    verbatim. When the substitute has fewer components than the real name — only
    possible for a legacy non-isomorphic assignment — positions clamp onto the last
    available component and a repeat is dropped rather than stuttered.
    """

    real = split_canonical(canonical, structure, title)
    sub = parse_substitute(substitute, structure)

    mapping: dict[str, str] = {}
    for form in [canonical, *variants]:
        if not form:
            continue
        mapping[form] = _swap(form, real, sub, substitute, title)
    return mapping


def _swap(form: str, real: NameParts, sub: NameParts, substitute: str, title: str | None) -> str:
    parsed = _component_slots(form, real, title)
    if parsed is None:
        return substitute
    leading_title, slots = parsed

    words: list[str] = []
    for kind, index in slots:
        pool = sub.first_names if kind == "first" else sub.surnames
        if not pool:
            continue
        word = pool[min(index, len(pool) - 1)]
        if words and words[-1] == word:
            continue  # clamping collapsed two real positions onto one component
        words.append(word)
    if not words:
        return substitute
    if leading_title:
        words.insert(0, leading_title)
    return " ".join(words)
