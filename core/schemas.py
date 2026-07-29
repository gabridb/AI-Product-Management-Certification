"""Appendix B data contracts (plan v1.7): dataclasses + hand-written validators.

No `jsonschema` dependency: the stack pins (plan §1) list only flask, pytest and
anthropic, so "JSON Schema validation" (tier L0) is implemented here as plain
Python functions returning a list of error strings (empty list = valid) rather
than declarative JSON Schema documents run through an external validator.

PRECEDENCE lives here, not in core/rules.py, because schemas.py must exist and
be validate-able from day one (P0) while core/rules.py's dominant_role() /
should_substitute() are a Phase 2 task (plan P2.1) built on top of this same
list — see Appendix A of the plan for the canonical role list this mirrors.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# Appendix A — the 16-role precedence list. Order is the policy; do not reorder.
PRECEDENCE = [
    "minor",
    "victim",
    "accused", "defendant", "plaintiff",
    "witness",
    "family_member",
    "guardian", "conservator",
    # BOUNDARY: above -> substitute, below -> preserve
    "expert_witness", "lawyer", "prosecutor",
    "clerk", "judge",
    "legal_entity", "institution",
]

# Appendix A — the boundary index. Same P0 rationale as PRECEDENCE above: answer
# keys must be checkable from day one, and "verdict agrees with role" is a B.6
# invariant, not a Phase 2 nicety. core/rules.py (P2.1) implements the canonical
# dominant_role()/should_substitute() on top of these two names rather than
# redefining them. A key that disagrees with this is rejected by
# validate_answer_key — the 2026-07-27 review found exactly that (an
# expert_witness marked must-anonymize) surviving a fully green suite.
BOUNDARY = PRECEDENCE.index("expert_witness")


def role_verdict(role: str) -> str:
    """The only verdict a given role may carry. Above the boundary -> substitute."""

    return "must-anonymize" if PRECEDENCE.index(role) < BOUNDARY else "must-not-touch"

GENDERS = {"female", "male", "not_applicable"}
CONFIDENCES = {"high", "low"}
VERDICTS = {"must-anonymize", "must-not-touch"}
ESCALATION_CATEGORIES = {
    "low_confidence", "indeterminate_gender", "exhausted_list",
    "role_not_detected", "unknown_role", "max_turns",
}
STATUSES = {"processing", "in_review", "approved"}
# Answer-key grading rules (expected_behavior.grading), added 2026-07-27. An
# escalation case deliberately makes a role unresolvable from the text, so the
# key's `role` records the resolution a human reaches, not a value the agent is
# expected to produce; grading such an entity on role exactly would mark a
# correctly-escalating agent wrong.
GRADING_RULES = {"role_not_graded_when_escalated"}
MODES = {"fixture", "mock", "replay", "live"}
CLERK_ACTIONS = {None, "corrected", "undone", "added"}


@dataclass
class Entity:
    """B.1 — produced by the Agent 1 layer."""

    canonical: str
    variants: list[str] = field(default_factory=list)
    positions: list[int] = field(default_factory=list)


@dataclass
class ClassificationResult:
    """B.4 — what the Agent2 interface returns (emit_classification + trace)."""

    entity: str
    detected_roles: list[str]
    gender: str
    structure: dict
    title: str | None
    variants: list[str]
    justification: str
    confidence: str
    tool_calls: list[str] = field(default_factory=list)
    turns: int = 0
    escalated: bool = False
    escalation: dict | None = None


class ReviewService(ABC):
    """B.13 — the UI<->domain port. FixtureReviewService (P1) / RealReviewService (P2/P3)."""

    @abstractmethod
    def load(self, case_id: str) -> dict: ...

    @abstractmethod
    def process(self, case_id: str | None, text: str | None) -> dict: ...

    @abstractmethod
    def correct_role(self, case_id: str, canonical: str, new_role: str) -> dict: ...

    @abstractmethod
    def undo(self, case_id: str, canonical: str) -> dict: ...

    def undoable(self, case_id: str) -> list[str]:
        """Canonical names with a correction still on the undo stack. Read-only.

        Concrete rather than abstract, and defaulting to "nothing": a service that
        keeps no history has nothing to pop, and an empty list is the honest answer
        for it. The UI needs to ask, because `undo` on an empty stack reverts nothing
        yet still stamps `clerk_action: "undone"` — a card that offered the button
        unconditionally would report an action that did not happen.
        """

        return []

    @abstractmethod
    def add_entity(self, case_id: str, text: str, positions: list[int]) -> dict: ...

    @abstractmethod
    def approve(self, case_id: str, clerk: str) -> dict: ...


def _require(data: dict, key: str, expected_type: type, errors: list[str], path: str) -> object:
    if key not in data:
        errors.append(f"{path}: missing required field '{key}'")
        return None
    value = data[key]
    if not isinstance(value, expected_type):
        errors.append(
            f"{path}.{key}: expected {expected_type.__name__}, got {type(value).__name__}"
        )
        return None
    return value


def _validate_structure(structure: object, path: str, errors: list[str]) -> None:
    if not isinstance(structure, dict):
        errors.append(f"{path}: 'structure' must be an object")
        return
    for field_name, field_type in (
        ("first_names", int), ("surnames", int), ("married_surname", bool)
    ):
        if field_name not in structure:
            errors.append(f"{path}.structure: missing '{field_name}'")
        elif not isinstance(structure[field_name], field_type):
            errors.append(f"{path}.structure.{field_name}: expected {field_type.__name__}")
    if isinstance(structure.get("first_names"), int) and structure["first_names"] < 0:
        errors.append(f"{path}.structure.first_names: must be >= 0")
    if isinstance(structure.get("surnames"), int) and structure["surnames"] < 0:
        errors.append(f"{path}.structure.surnames: must be >= 0")
    if structure.get("married_surname") and structure.get("surnames", 0) < 1:
        errors.append(f"{path}.structure: married_surname=true requires surnames >= 1")


def validate_answer_key_entity(entity: dict, index: int, multi_document: bool) -> list[str]:
    """Validates one entities[] item against B.6 plus the plan's two extensions
    (role_dependent already normative; the case_07 'document' tag is new in v1.7)."""

    errors: list[str] = []
    path = f"entities[{index}]"

    canonical = _require(entity, "canonical", str, errors, path)
    _require(entity, "variants", list, errors, path)

    verdict = _require(entity, "verdict", str, errors, path)
    if verdict is not None and verdict not in VERDICTS:
        errors.append(f"{path}.verdict: '{verdict}' not in {sorted(VERDICTS)}")

    role = _require(entity, "role", str, errors, path)
    if role is not None and role not in PRECEDENCE:
        errors.append(f"{path}.role: '{role}' not in PRECEDENCE")

    _require(entity, "role_dependent", bool, errors, path)

    gender = _require(entity, "gender", str, errors, path)
    if gender is not None and gender not in GENDERS:
        errors.append(f"{path}.gender: '{gender}' not in {sorted(GENDERS)}")

    if "structure" in entity:
        _validate_structure(entity["structure"], path, errors)
    else:
        errors.append(f"{path}: missing required field 'structure'")

    if "title" in entity and entity["title"] is not None and not isinstance(entity["title"], str):
        errors.append(f"{path}.title: must be a string or null")

    if role in ("legal_entity", "institution") and gender is not None and gender != "not_applicable":
        errors.append(f"{path}: legal_entity/institution must have gender='not_applicable'")

    if role in PRECEDENCE and verdict in VERDICTS:
        expected = role_verdict(role)
        if verdict != expected:
            side = "above" if expected == "must-anonymize" else "below"
            errors.append(
                f"{path}: role '{role}' sits {side} the BOUNDARY, so verdict must be "
                f"'{expected}', got '{verdict}'"
            )

    if multi_document:
        doc = entity.get("document")
        if doc not in ("a", "b"):
            errors.append(f"{path}.document: multi-document case requires 'a' or 'b', got {doc!r}")
    elif "document" in entity:
        errors.append(f"{path}.document: only valid on a multi-document (learning-pair) case")

    if canonical is None:
        pass  # already reported by _require
    return errors


def validate_answer_key(data: dict) -> list[str]:
    """B.6 answer_key.json validator. Returns [] if valid.

    Structural validity is independent of the draft/signed-off flag: an
    unsigned draft can still be well-formed. `_signed_off` gates *authority*
    (see CLAUDE.md's answer-key authorship convention), not JSON shape.
    """

    errors: list[str] = []
    if not isinstance(data, dict):
        return ["root: answer key must be a JSON object"]

    _require(data, "doc_id", str, errors, "root")

    if "_draft" in data and not isinstance(data["_draft"], bool):
        errors.append("root._draft: must be a bool when present")
    if "_signed_off" in data and not isinstance(data["_signed_off"], bool):
        errors.append("root._signed_off: must be a bool when present")

    entities = _require(data, "entities", list, errors, "root")
    multi_document = data.get("doc_id") == "case_07_learning_pair"
    if entities is not None:
        if len(entities) == 0:
            errors.append("root.entities: must not be empty")
        for i, entity in enumerate(entities):
            if not isinstance(entity, dict):
                errors.append(f"entities[{i}]: must be an object")
                continue
            errors.extend(validate_answer_key_entity(entity, i, multi_document))

    behavior = _require(data, "expected_behavior", dict, errors, "root")
    if behavior is not None:
        _validate_expected_behavior(behavior, "root.expected_behavior", errors)

        # Multi-document cases need per-document expectations: case_07's whole
        # point is "A fails pre-learning, B passes post-learning", which a single
        # document-agnostic block cannot express (entities[] got a 'document' tag
        # in v1.7; expected_behavior did not). Added 2026-07-27.
        if multi_document:
            by_document = behavior.get("by_document")
            if not isinstance(by_document, dict):
                errors.append(
                    "root.expected_behavior.by_document: multi-document case requires an object "
                    "keyed by document tag"
                )
            else:
                if set(by_document) != {"a", "b"}:
                    errors.append(
                        f"root.expected_behavior.by_document: expected keys {{'a', 'b'}}, "
                        f"got {sorted(by_document)}"
                    )
                for tag, block in sorted(by_document.items()):
                    sub_path = f"root.expected_behavior.by_document.{tag}"
                    if not isinstance(block, dict):
                        errors.append(f"{sub_path}: must be an object")
                        continue
                    _validate_expected_behavior(block, sub_path, errors)
                    outcome = block.get("expected_outcome")
                    if outcome is not None and not isinstance(outcome, str):
                        errors.append(f"{sub_path}.expected_outcome: must be a string when present")
        elif "by_document" in behavior:
            errors.append(
                "root.expected_behavior.by_document: only valid on a multi-document "
                "(learning-pair) case"
            )

    return errors


def _validate_expected_behavior(behavior: dict, path: str, errors: list[str]) -> None:
    """The expected_behavior block, shared by the root and each by_document entry."""

    # Tool expectations are two relations, not one exact set (B.6, revised 2026-07-29).
    # `expected_tool_calls` used to be graded by set equality, which turned out to be
    # an assertion about the model's *path*: five live runs of the same corpus produced
    # four different tool-call profiles and byte-identical published documents every
    # time. `required` is what the case cannot be solved without; `forbidden` is what
    # solving it that way would mean; everything else is allowed, because the product
    # does not care and neither should the grade.
    for field in ("required_tool_calls", "forbidden_tool_calls"):
        tool_calls = _require(behavior, field, list, errors, path)
        if tool_calls is None:
            continue
        if not all(isinstance(t, str) for t in tool_calls):
            errors.append(f"{path}.{field}: all entries must be strings")
    required = behavior.get("required_tool_calls") or []
    forbidden = behavior.get("forbidden_tool_calls") or []
    if isinstance(required, list) and isinstance(forbidden, list):
        both = sorted(set(required) & set(forbidden))
        if both:
            errors.append(
                f"{path}: {both} listed as both required and forbidden — the case cannot "
                f"be passed either way"
            )

    escalations = _require(behavior, "escalations", int, errors, path)

    # Optional, added 2026-07-27: naming the categories makes an escalation case
    # gradeable on the escalation itself rather than on a role the document is
    # deliberately built to leave unresolvable (case_05).
    categories = behavior.get("escalation_categories")
    if categories is not None:
        if not isinstance(categories, list):
            errors.append(f"{path}.escalation_categories: must be a list when present")
        else:
            for category in categories:
                if category not in ESCALATION_CATEGORIES:
                    errors.append(
                        f"{path}.escalation_categories: '{category}' not in "
                        f"{sorted(ESCALATION_CATEGORIES)}"
                    )
            if isinstance(escalations, int) and len(categories) != escalations:
                errors.append(
                    f"{path}.escalation_categories: {len(categories)} categories listed but "
                    f"escalations={escalations}"
                )

    grading = behavior.get("grading")
    if grading is not None and grading not in GRADING_RULES:
        errors.append(f"{path}.grading: '{grading}' not in {sorted(GRADING_RULES)}")


def validate_results_entity(
    entity: dict, index: int, document_length: int | None = None
) -> list[str]:
    """One B.7 entities[] item: the B.4 ClassificationResult fields plus B.7's
    positions/substitute/substituted/clerk_action.

    Hardened 2026-07-27. Before that this checked only positions, clerk_action
    and substituted, so an entity carrying detected_roles=['not_a_role'],
    entity=None, gender='purple', confidence='maybe', escalated='yes' and
    substitute=123 validated clean — on the very shape Part II's pipeline output
    is checked against. `document_length`, when known, bounds-checks positions.
    """

    errors: list[str] = []
    path = f"entities[{index}]"

    _require(entity, "entity", str, errors, path)
    _require(entity, "justification", str, errors, path)
    _require(entity, "turns", int, errors, path)

    roles = _require(entity, "detected_roles", list, errors, path)
    if roles is not None:
        for role in roles:
            if role not in PRECEDENCE:
                errors.append(f"{path}.detected_roles: '{role}' not in PRECEDENCE")

    gender = _require(entity, "gender", str, errors, path)
    if gender is not None and gender not in GENDERS:
        errors.append(f"{path}.gender: '{gender}' not in {sorted(GENDERS)}")

    confidence = _require(entity, "confidence", str, errors, path)
    if confidence is not None and confidence not in CONFIDENCES:
        errors.append(f"{path}.confidence: '{confidence}' not in {sorted(CONFIDENCES)}")

    if "structure" in entity:
        _validate_structure(entity["structure"], path, errors)
    else:
        errors.append(f"{path}: missing required field 'structure'")

    if "title" not in entity:
        errors.append(f"{path}: missing required field 'title'")
    elif entity["title"] is not None and not isinstance(entity["title"], str):
        errors.append(f"{path}.title: must be a string or null")

    variants = _require(entity, "variants", list, errors, path)
    if variants is not None and not all(isinstance(v, str) for v in variants):
        errors.append(f"{path}.variants: all entries must be strings")

    tool_calls = _require(entity, "tool_calls", list, errors, path)
    if tool_calls is not None and not all(isinstance(t, str) for t in tool_calls):
        errors.append(f"{path}.tool_calls: all entries must be strings")

    positions = entity.get("positions")
    if not isinstance(positions, list):
        errors.append(f"{path}.positions: required list of ints")
    else:
        for position in positions:
            # bool is an int subclass; positions[] holds offsets, not flags.
            if not isinstance(position, int) or isinstance(position, bool) or position < 0:
                errors.append(f"{path}.positions: {position!r} is not a non-negative int")
            elif document_length is not None and position >= document_length:
                errors.append(
                    f"{path}.positions: offset {position} is past the end of "
                    f"final_document (length {document_length})"
                )

    escalated = entity.get("escalated")
    if not isinstance(escalated, bool):
        errors.append(f"{path}.escalated: required bool, got {escalated!r}")
    escalation = entity.get("escalation")
    if escalation is not None and not isinstance(escalation, dict):
        errors.append(f"{path}.escalation: must be an object or null")
    elif isinstance(escalation, dict):
        if escalation.get("category") not in ESCALATION_CATEGORIES:
            errors.append(
                f"{path}.escalation.category: '{escalation.get('category')}' not in "
                f"{sorted(ESCALATION_CATEGORIES)}"
            )
        if not isinstance(escalation.get("reason"), str):
            errors.append(f"{path}.escalation.reason: required string")
    if escalated is True and escalation is None:
        errors.append(f"{path}.escalation: required when escalated is true")
    if escalated is False and escalation is not None:
        errors.append(f"{path}.escalation: must be null when escalated is false")

    substitute = entity.get("substitute")
    if substitute is not None and not isinstance(substitute, str):
        errors.append(f"{path}.substitute: must be a string or null")
    substituted = entity.get("substituted")
    if not isinstance(substituted, bool):
        errors.append(f"{path}.substituted: required bool")
    elif substituted and not (isinstance(substitute, str) and substitute):
        # The P1 view-level correct_role could set substituted=True with no name
        # assigned; that state has no renderable substitute and must not persist.
        errors.append(f"{path}.substitute: required when substituted is true")

    clerk_action = entity.get("clerk_action")
    if clerk_action not in CLERK_ACTIONS:
        errors.append(
            f"{path}.clerk_action: {clerk_action!r} not in {sorted(str(a) for a in CLERK_ACTIONS)}"
        )

    return errors


def validate_results_artifact(data: dict) -> list[str]:
    """B.7 validator — the shape shared by pipeline output, live review state,
    and dev/fixtures/*.json (mode='fixture' for hand-authored UI states)."""

    errors: list[str] = []
    if not isinstance(data, dict):
        return ["root: results artifact must be a JSON object"]

    _require(data, "run_id", str, errors, "root")
    _require(data, "case_id", str, errors, "root")

    mode = _require(data, "mode", str, errors, "root")
    if mode is not None and mode not in MODES:
        errors.append(f"root.mode: '{mode}' not in {sorted(MODES)}")

    if "model" in data and data["model"] is not None and not isinstance(data["model"], str):
        errors.append("root.model: must be a string or null")
    if "prompt_version" in data and data["prompt_version"] is not None and not isinstance(
        data["prompt_version"], str
    ):
        errors.append("root.prompt_version: must be a string or null")

    _require(data, "commit", str, errors, "root")
    _require(data, "timestamp", str, errors, "root")

    status = _require(data, "status", str, errors, "root")
    if status is not None and status not in STATUSES:
        errors.append(f"root.status: '{status}' not in {sorted(STATUSES)}")

    _require(data, "final_document", str, errors, "root")

    document = data.get("final_document")
    document_length = len(document) if isinstance(document, str) else None

    entities = _require(data, "entities", list, errors, "root")
    if entities is not None:
        for i, entity in enumerate(entities):
            if not isinstance(entity, dict):
                errors.append(f"entities[{i}]: must be an object")
                continue
            errors.extend(validate_results_entity(entity, i, document_length))

    escalations = _require(data, "escalations", list, errors, "root")
    if escalations is not None:
        for i, esc in enumerate(escalations):
            if not isinstance(esc, dict):
                errors.append(f"escalations[{i}]: must be an object")
                continue
            category = esc.get("category")
            if category not in ESCALATION_CATEGORIES:
                errors.append(f"escalations[{i}].category: '{category}' not in {sorted(ESCALATION_CATEGORIES)}")

    # B.7 carries escalations twice: once on the entity, once in the root list
    # that dev/evaluate.py (P3) and dev/runs.csv's autonomous_resolution read.
    # They must describe the same set. Added 2026-07-27 after a code review
    # found FixtureReviewService.correct_role clearing the entity's escalation
    # on a clerk resolution while leaving the root entry in place, so a resolved
    # escalation kept counting as open with nothing objecting.
    if isinstance(entities, list) and isinstance(escalations, list):
        root_pairs = sorted(
            (esc.get("entity"), esc.get("category"))
            for esc in escalations
            if isinstance(esc, dict)
        )
        entity_pairs = sorted(
            (entity.get("entity"), (entity.get("escalation") or {}).get("category"))
            for entity in entities
            if isinstance(entity, dict) and entity.get("escalated")
        )
        if root_pairs != entity_pairs:
            errors.append(
                f"root.escalations: {root_pairs} disagrees with the escalated entities "
                f"{entity_pairs} — every escalated entity needs exactly one root entry"
            )

    tokens = _require(data, "tokens", dict, errors, "root")
    if tokens is not None:
        for key in ("agent1", "total"):
            if key not in tokens or not isinstance(tokens[key], int):
                errors.append(f"root.tokens.{key}: required int")
        if "agent2_by_entity" not in tokens or not isinstance(tokens["agent2_by_entity"], dict):
            errors.append("root.tokens.agent2_by_entity: required object")

    _require(data, "context_chars_per_call", list, errors, "root")

    if "approved_by" in data and data["approved_by"] is not None and not isinstance(
        data["approved_by"], str
    ):
        errors.append("root.approved_by: must be a string or null")
    if "approved_at" in data and data["approved_at"] is not None and not isinstance(
        data["approved_at"], str
    ):
        errors.append("root.approved_at: must be a string or null")

    return errors
