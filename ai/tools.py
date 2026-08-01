"""4.2 The tools — every schema a model in this system can be handed, and the executor.

Six schemas, three audiences: `TOOLS` + `EMIT_CLASSIFICATION` are Agent 2's loop
(`ai/agent2.py`), `REPORT_NAMES` is Agent 1's single forced call (`ai/agent1.py`), and
`GENERATE_PATTERN` is the pattern generator's (`ai/pattern_generator.py`). They are
declared together because a tool schema is a contract with a model, and a contract is
easier to keep honest when they can be read side by side.

`ToolBox` executes only the two *read* tools. `escalate_to_human` and
`emit_classification` are terminal moves the loop interprets rather than runs, and
`report_names`/`generate_pattern` are answers, not actions.
"""

from __future__ import annotations

from ai.context import paragraph_bounds, zone_label
from core.registry import DocumentRegistry
from core.replace import find_entity_positions
from core.rules import PRECEDENCE
from core.schemas import CONFIDENCES, ESCALATION_CATEGORIES, GENDERS

SEARCH_IN_DOCUMENT = {
    "name": "search_in_document",
    "description": (
        "Find every occurrence of a name in the full document. Returns each hit with "
        "its surrounding paragraph and a zone label (header / body / signatures). Call "
        "this when the paragraph you were given does not establish the person's role — "
        "a name that appears only in the signature block is usually the official who "
        "signed the document, not a party to it."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "The name to look for."}},
        "required": ["name"],
        "additionalProperties": False,
    },
}

LOOKUP_REGISTRY = {
    "name": "lookup_registry",
    "description": (
        "Check whether this name has already been resolved earlier in this same "
        "document, and as what role. Call this before reasoning from scratch about a "
        "name you may have already seen."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "The name to look up."}},
        "required": ["name"],
        "additionalProperties": False,
    },
}

ESCALATE_TO_HUMAN = {
    "name": "escalate_to_human",
    "description": (
        "Hand this entity to a human clerk and stop working on it. Call this when the "
        "document genuinely does not settle the question — never to avoid a hard call "
        "you can make from the text."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "reason": {"type": "string", "description": "What could not be resolved, in one sentence."},
            "category": {"type": "string", "enum": sorted(ESCALATION_CATEGORIES)},
            "options": {
                "type": "array",
                "items": {"type": "string"},
                "description": "The readings you were weighing, for the clerk to choose between.",
            },
        },
        "required": ["reason", "category"],
        "additionalProperties": False,
    },
}

EMIT_CLASSIFICATION = {
    "name": "emit_classification",
    "description": (
        "Report your final decision for this entity. This ends your work on it. The "
        "three grammar fields (gender, structure, title) are what the substitute name "
        "is built from, so they describe the name as written in the document."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "entity": {"type": "string"},
            "detected_roles": {"type": "array", "items": {"type": "string", "enum": list(PRECEDENCE)}},
            "gender": {"type": "string", "enum": sorted(GENDERS)},
            "structure": {
                "type": "object",
                "properties": {
                    "first_names": {"type": "integer"},
                    "surnames": {"type": "integer"},
                    "married_surname": {"type": "boolean"},
                },
                "required": ["first_names", "surnames", "married_surname"],
                "additionalProperties": False,
            },
            "title": {"type": ["string", "null"]},
            "variants": {"type": "array", "items": {"type": "string"}},
            "justification": {"type": "string"},
            "confidence": {"type": "string", "enum": sorted(CONFIDENCES)},
        },
        "required": [
            "entity", "detected_roles", "gender", "structure", "title", "variants",
            "justification", "confidence",
        ],
        "additionalProperties": False,
    },
}

REPORT_NAMES = {
    "name": "report_names",
    "description": (
        "Report every named natural person and named organization in the document, "
        "grouping the surface forms that refer to the same entity. Copy each name "
        "exactly as it is written in the document, including capitalisation and any "
        "title, so it can be located in the text."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "canonical_name": {
                            "type": "string",
                            "description": "The fullest form of the name used in the document.",
                        },
                        "variants": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Every other surface form of the same entity: short forms, "
                                "title+surname, initials. Exclude the canonical name itself."
                            ),
                        },
                    },
                    # No `positions`. B.2's payload carries them, but they are filled in
                    # by `core/replace.find_entity_positions` against the document that
                    # was actually sent — locating a substring is arithmetic, not an
                    # interpretation of natural language, which is the seam CLAUDE.md
                    # draws. Asking the model for offsets would spend tokens on numbers
                    # we would have to re-derive before trusting them anyway.
                    "required": ["canonical_name", "variants"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["entities"],
        "additionalProperties": False,
    },
}

GENERATE_PATTERN = {
    "name": "generate_pattern",
    "description": (
        "Report the depersonalized structural rule that explains this correction, for "
        "reuse on future documents. It must name no person and no organization."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "pattern_text": {
                "type": "string",
                "description": (
                    "One sentence describing the structural or linguistic cue that "
                    "decides the role — never a name, real or fictitious."
                ),
            },
        },
        "required": ["pattern_text"],
        "additionalProperties": False,
    },
}

TOOLS = [SEARCH_IN_DOCUMENT, LOOKUP_REGISTRY, ESCALATE_TO_HUMAN]


class UnknownTool(KeyError):
    """The model called a tool that is not on the list it was given."""


class ToolBox:
    """Executes the two *read* tools against one document and its registry.

    `escalate_to_human` and `emit_classification` are terminal moves the loop
    interprets itself (see the module docstring), so `execute` only ever dispatches
    `search_in_document` and `lookup_registry`.

    Deliberately not a set of free functions: every tool call is scoped to the
    document being processed, and a tool that could reach a *different* document is a
    leak waiting to happen.
    """

    def __init__(self, document: str, registry: DocumentRegistry | None = None):
        self._document = document
        self._registry = registry if registry is not None else DocumentRegistry()

    def search_in_document(self, name: str) -> dict:
        """Every distinct paragraph the name appears in, with where and how often.

        **One entry per paragraph, not per occurrence.** Mentions cluster — a party is
        named three times in the sentence that describes what they did — and answering
        per occurrence returned the same paragraph three times running. On case 5,
        whose subject is named 20 times in a short order, that came back as 15,167
        characters of echoes, and the paragraph the case turns on (the Court declining
        to find her age) was lost among copies of the paragraphs around it. The agent
        answered confidently from the framing it had already been shown.

        Repetition is not evidence, and volume is the specific thing this tool exists
        to avoid: Agent 2 is given a bounded window precisely so it has to ask, and a
        search that hands back the document several times over gives that up.

        The unit is the **containing paragraph**, not `surrounding_paragraph`'s
        ±`CONTEXT_CHARS` window. The window is right for the opening context, where the
        agent has nothing else and neighbouring material is worth having; it is wrong
        here, because two mentions in one paragraph produce two *different* windows and
        deduplicating them removes almost nothing. Case 5 went from 20 entries to 14
        that way, and to 8 once the unit was the paragraph.
        """

        positions = find_entity_positions(self._document, [name])
        bounds = paragraph_bounds(self._document)
        hits: dict[tuple[int, int], dict] = {}
        for position in positions:
            span = next(
                ((s, e) for s, e in bounds if s <= position < e),
                (position, min(len(self._document), position + len(name))),
            )
            hit = hits.get(span)
            if hit is None:
                hits[span] = {
                    "position": position,
                    "zone": zone_label(position, len(self._document)),
                    "paragraph": self._document[span[0] : span[1]].strip("\n"),
                    "positions": [position],
                    "mentions": 1,
                }
                continue
            hit["positions"].append(position)
            hit["mentions"] += 1
        return {"name": name, "hits": list(hits.values()), "count": len(positions)}

    def lookup_registry(self, name: str) -> dict:
        record = self._registry.lookup(name)
        if record is None:
            return {"name": name, "found": False}
        return {
            "name": name,
            "found": True,
            "canonical": record.canonical,
            "role": record.role,
            "confidence": record.confidence,
            "justification": record.justification,
        }

    def execute(self, tool_name: str, tool_input: dict) -> dict:
        if tool_name == "search_in_document":
            return self.search_in_document(str(tool_input.get("name", "")))
        if tool_name == "lookup_registry":
            return self.lookup_registry(str(tool_input.get("name", "")))
        raise UnknownTool(tool_name)
