"""The correction-learning plumbing (plan P4.5, B.9) — deterministic, no model.

One clerk correction becomes one depersonalized *pattern*: a sentence about the
structural cue that was misread, which is injected into Agent 2's prompt as a
few-shot example on later runs. The judgment in that sentence belongs to a
`PatternGenerator` (`ai/pattern_generator.py`); everything here is plumbing — generate, check,
write, format, inject.

**`assert_pattern_clean` is the most important function in this file.** The risk
table's worst entry is "correction pattern contains personal data" — a leak that
would be copied into every subsequent prompt and would outlive the document it came
from. So the guard runs at runtime *before* the write, not only in a test, and it
refuses on any doubt: it rejects the full surface forms of every registry entity, the
substitutes standing in for them, **and** the individual name tokens of both. That
over-rejects (an organization's ordinary word like "holdings" trips it), which is the
correct bias — a rejected pattern costs one lost learning opportunity, a leaked one
costs the thing the product exists to prevent.

`core/` never imports `ai/`: the generator is injected, so this module is testable
with a two-line stub and runs with no agent package at all.
"""

from __future__ import annotations

import json
import warnings
from datetime import datetime, timezone
from pathlib import Path

from core.registry import DocumentRegistry, normalize
from core.substitutes import TITLE_TOKENS

REPO_ROOT = Path(__file__).resolve().parent.parent
PATTERNS_PATH = REPO_ROOT / "learning.json"

# Above this many patterns the injected block is trimmed and a warning is raised —
# the design's §7 cost signal watching prompt inflation (plan §2, P4.5).
FEW_SHOT_SOFT_CAP = 15

MIN_TOKEN_LENGTH = 3


class PatternLeak(ValueError):
    """A generated pattern carries a name it must not. Never written, never injected."""


def _forbidden_terms(registry: DocumentRegistry) -> set[str]:
    """Every string a pattern may not contain, normalized (§T.6).

    Both sides of the substitution: the real names *and* the fictitious ones. A
    substitute is not personal data, but a pattern naming one would tie a published
    document back to a specific case, and it is noise in a prompt either way.
    """

    terms: set[str] = set()
    for record in registry:
        forms = [record.canonical, *record.variants]
        if record.substitute:
            forms.append(record.substitute)
        for form in forms:
            if not form:
                continue
            terms.add(normalize(form))
            for token in normalize(form).split():
                token = token.strip(".,;:'\"()")
                if len(token) >= MIN_TOKEN_LENGTH and token not in TITLE_TOKENS:
                    terms.add(token)
    return {term for term in terms if term}


def assert_pattern_clean(pattern_text: str, registry: DocumentRegistry) -> None:
    """§T.8's pattern-clean guard. Raises `PatternLeak` naming what it found."""

    haystack = f" {normalize(pattern_text)} "
    for term in sorted(_forbidden_terms(registry)):
        if f" {term} " in haystack or haystack.strip() == term:
            raise PatternLeak(
                f"generated pattern contains {term!r}, which belongs to an entity in this "
                f"document (or its substitute) — refusing to write it to learning.json"
            )


def load_patterns(path: Path | None = None) -> list[dict]:
    """The stored patterns, oldest first. `None` means the shipped `learning.json`.

    Resolved at call time, not bound as a default argument: written
    `path: Path = PATTERNS_PATH` the module constant would be captured at import and a
    test redirecting it would be silently inert — a trap this repo has already walked
    into once (`load_env_file`, 2026-07-29). It matters more here than it looks: from
    P6 the shipped file is read at Agent 2 startup, so an unisolated test would inject
    the real learned patterns into the prompt under test.
    """

    path = Path(path) if path is not None else PATTERNS_PATH
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _write_patterns(patterns: list[dict], path: Path) -> None:
    Path(path).write_text(
        json.dumps(patterns, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def register_correction(
    *,
    wrong_role: str,
    correct_role: str,
    paragraph: str,
    generator,
    registry: DocumentRegistry,
    path: Path | None = None,
) -> dict:
    """Turns one clerk correction into a stored pattern (B.9). Returns what was written.

    Order matters: generate -> **check** -> write. A guard that ran after the write
    would be a report rather than a gate.
    """

    if wrong_role == correct_role:
        raise ValueError("nothing was corrected: wrong_role and correct_role are the same")

    path = Path(path) if path is not None else PATTERNS_PATH
    pattern_text = generator.generate(paragraph, wrong_role, correct_role)
    assert_pattern_clean(pattern_text, registry)

    patterns = load_patterns(path)
    pattern = {
        "pattern_id": f"p{len(patterns) + 1:03d}",
        "wrong_role": wrong_role,
        "correct_role": correct_role,
        "pattern_text": pattern_text,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    patterns.append(pattern)
    _write_patterns(patterns, path)
    return pattern


def few_shot_block(patterns: list[dict], cap: int = FEW_SHOT_SOFT_CAP) -> str:
    """The patterns formatted for Agent 2's dedicated prompt slot, oldest first.

    Over the cap the block keeps the **most recent** `cap` patterns and warns. Keeping
    the newest is the useful half — but dropping any of them silently is exactly the
    drift the cost signal is meant to surface, so it is a warning, not a quiet trim.
    """

    if not patterns:
        return ""
    kept = patterns
    if len(patterns) > cap:
        warnings.warn(
            f"learning.json holds {len(patterns)} patterns, above the soft cap of {cap}; "
            f"injecting only the {cap} most recent. Prune or review them.",
            stacklevel=2,
        )
        kept = patterns[-cap:]
    lines = [
        f"- Previously misread as {p['wrong_role']}, correct role {p['correct_role']}: {p['pattern_text']}"
        for p in kept
    ]
    return "Corrections learned from earlier reviews:\n" + "\n".join(lines)


def registry_from_state(state: dict) -> DocumentRegistry:
    """A `DocumentRegistry` rebuilt from a persisted B.7 review state.

    The pipeline's live registry does not survive the request that built it, and the
    guard needs to know every name in *this* document before it can clear a pattern.
    """

    registry = DocumentRegistry()
    for entity in state.get("entities") or []:
        from core.rules import dominant_role

        registry.register(
            entity.get("entity", ""),
            substitute=entity.get("substitute"),
            role=dominant_role(entity.get("detected_roles") or []),
            justification=entity.get("justification", ""),
            confidence=entity.get("confidence", "high"),
            variants=list(entity.get("variants") or []),
        )
    return registry
