"""The agent boundary (plan §1, P3) — contracts plus the mock implementations.

This is the only module in the system that will ever need a prompt, a model or a
token. In Phase 3 it needs none of them: `MockAgent1` and `MockAgent2` are derived
from `answer_key.json`, so **the mock is the spec** and cannot drift from what the
evaluator grades against. The Scripted/Replay implementations land in P4.3 and the
Claude ones in P5/P6, behind these same two ABCs.

The split between the two agents is the design's: Agent 1 finds *names*, Agent 2
decides *roles*. Neither substitutes anything — every decision about what happens to
the text belongs to `core/`.

**What the mocks deliberately do not do.** `MockAgent2` never returns a pre-baked
`low_confidence` escalation: it returns `confidence: "low"` and lets
`core/pipeline.py` escalate, so the real escalation branch is what runs (§T.4.5). A
mock that emitted the finished escalation would leave that branch untested until the
first live run.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from core.registry import DocumentRegistry, normalize
from core.replace import find_entity_positions
from core.schemas import ClassificationResult, Entity

# Escalation reasons for the categories a key can declare directly. `low_confidence`
# is absent on purpose — the pipeline writes that one, because the pipeline is what
# decides to escalate on a low-confidence classification.
ESCALATION_REASONS = {
    "indeterminate_gender": "no grammatical marks in the surrounding text resolve gender",
    "exhausted_list": "names.json substitute list exhausted for this document",
    "role_not_detected": "no basis for any role in the surrounding text",
    "unknown_role": "emitted a label outside PRECEDENCE",
    "max_turns": "no resolution after MAX_TURNS turns",
}


class UnknownEntity(KeyError):
    """`MockAgent2` was handed a name the answer key does not list.

    Keys are exhaustive over named persons and organizations (B.6), so in mock mode
    this is a caller bug. Answering "no role detected" instead would disguise it as a
    plausible-looking escalation.
    """


class Agent1(ABC):
    """Finds the names. Returns the B.2 `report_names` payload, nothing else."""

    @abstractmethod
    def report_names(self, document: str) -> dict:
        """-> {"entities": [{"canonical_name": str, "variants": [str], "positions": [int]}]}"""


class Agent2(ABC):
    """Decides one entity's role. Returns B.4, the only judgment in the system."""

    @abstractmethod
    def classify(
        self, entity: Entity, document: str, registry: DocumentRegistry | None = None
    ) -> ClassificationResult:
        ...


def declared_escalations(expected_behavior: dict, entities: list[dict]) -> dict[str, str]:
    """canonical -> escalation category, for a key that declares its role unresolvable.

    Read from the key rather than from the case id: a key carrying
    `grading: "role_not_graded_when_escalated"` is saying its document deliberately
    leaves a role unresolvable, so `role` there records the resolution a *human*
    reaches (B.6, 2026-07-27). Attribution is positional — the first N entities take
    the N declared categories — which is only well-defined because the plan requires
    a key's entities to be ordered by first mention (§2).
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
    return {
        entity["canonical"]: category for entity, category in zip(entities[:count], categories)
    }


def _entities_for(answer_key: dict, document_tag: str | None) -> list[dict]:
    """The key entities belonging to one document of a (possibly multi-document) case."""

    if document_tag is None:
        return list(answer_key.get("entities") or [])
    return [e for e in answer_key.get("entities") or [] if e.get("document") == document_tag]


def _behavior_for(answer_key: dict, document_tag: str | None) -> dict:
    """The `expected_behavior` block that governs one document (B.6 `by_document`)."""

    behavior = answer_key.get("expected_behavior") or {}
    if document_tag is None:
        return behavior
    return (behavior.get("by_document") or {}).get(document_tag, behavior)


class MockAgent1(Agent1):
    """Reports exactly the names the key declares, located in the document.

    Positions are searched for rather than stored in the key: B.1's offsets have to
    index the document that was actually handed over, and a stored offset would go
    stale the moment a case document is edited — which has happened repeatedly.
    """

    def __init__(self, answer_key: dict, document_tag: str | None = None):
        self._entities = _entities_for(answer_key, document_tag)

    def report_names(self, document: str) -> dict:
        return {
            "entities": [
                {
                    "canonical_name": entity["canonical"],
                    "variants": list(entity.get("variants") or []),
                    "positions": find_entity_positions(
                        document, [entity["canonical"], *(entity.get("variants") or [])]
                    ),
                }
                for entity in self._entities
            ]
        }


class MockAgent2(Agent2):
    """Reads the key's classification instead of inferring one.

    The three grammar fields (`gender`, `structure`, `title`) exist in the key for
    exactly this reason (P0): unisex names make inference underdetermined, so a mock
    that guessed them would be testing its own guess rather than the orchestrator.
    """

    def __init__(self, answer_key: dict, document_tag: str | None = None):
        entities = _entities_for(answer_key, document_tag)
        self._behavior = _behavior_for(answer_key, document_tag)
        self._escalations = declared_escalations(self._behavior, entities)
        self._by_name = {}
        for entity in entities:
            for form in [entity["canonical"], *(entity.get("variants") or [])]:
                self._by_name.setdefault(normalize(form), entity)

    def classify(
        self, entity: Entity, document: str, registry: DocumentRegistry | None = None
    ) -> ClassificationResult:
        declared = self._by_name.get(normalize(entity.canonical))
        if declared is None:
            raise UnknownEntity(
                f"{entity.canonical!r} is not in the answer key. Keys are exhaustive over "
                f"named entities (B.6), so in mock mode there is nothing to classify it as."
            )

        canonical = declared["canonical"]
        category = self._escalations.get(canonical)
        return ClassificationResult(
            entity=canonical,
            detected_roles=[declared["role"]],
            gender=declared["gender"],
            structure=dict(declared["structure"]),
            title=declared.get("title"),
            variants=list(declared.get("variants") or []),
            justification=declared.get("note") or "Read from the answer key (mock mode).",
            # An escalation case's confidence is what triggers the pipeline's own
            # escalation branch; everything else the key asserts, the mock asserts
            # confidently, because the key *is* the ground truth.
            confidence="low" if category == "low_confidence" else "high",
            # Attribution of a tool call to a particular entity is not something the
            # key expresses — `expected_tool_calls` is a per-document set (B.6). The
            # mock reports the whole set on every entity; the evaluator compares sets.
            tool_calls=list(self._behavior.get("expected_tool_calls") or []),
            turns=1,
            escalated=category is not None and category != "low_confidence",
            escalation=(
                {"category": category, "reason": ESCALATION_REASONS[category]}
                if category is not None and category != "low_confidence"
                else None
            ),
        )


def agents_for_mode(
    mode: str, *, answer_key: dict | None = None, document_tag: str | None = None, run_id: str | None = None
) -> tuple[Agent1, Agent2]:
    """The startup switch (plan P3). The same shape later selects the pattern generator.

    `replay` and `live` raise rather than silently falling back to the mocks: a run
    that thinks it called a model and did not would put a green evaluation against
    output no model produced.
    """

    if mode == "mock":
        if answer_key is None:
            raise ValueError("mock mode needs the answer key it derives from")
        return MockAgent1(answer_key, document_tag), MockAgent2(answer_key, document_tag)
    if mode == "replay":
        raise NotImplementedError(
            "ReplayAgent1/ReplayAgent2 arrive with the recorder in P4.3, and have "
            "nothing to replay until the first real runs in P5/P6"
        )
    if mode == "live":
        raise NotImplementedError(
            "ClaudeAgent1 lands in P5 and ClaudeAgent2 in P6 — Part II, behind the Part I gate"
        )
    raise ValueError(f"unknown mode {mode!r}: expected one of 'mock', 'replay', 'live'")
