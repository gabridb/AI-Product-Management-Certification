"""Agent 2 — decides one entity's *role*. The only judgment in the system.

Three layers, in the order they were built:

* 4.4, the loop (`classify`) — bounded context in, up to `MAX_TURNS` turns, ending in
  a tool call or an escalation. `system` is the one thing it does not supply, which is
  what made it testable against `ScriptedClient` before a token was ever spent.
* B.3 validation (`validate_classification_output`) — deterministic, so "never
  silently fix" means handing the model its own errors back rather than guessing what
  it meant.
* P6, the prompt and `ClaudeAgent2` — the loop plus a client plus the prose below.
  Nothing more, and the plan says so in as many words.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod

from ai.config import MAX_TOKENS, MAX_TURNS, MODEL_ITERATE, TEMPERATURE
from ai.context import surrounding_paragraph, zone_label
from ai.tools import EMIT_CLASSIFICATION, TOOLS, ToolBox, UnknownTool
from ai.transport import assistant_turn, call_with_cost, tool_uses
from core.learning import few_shot_block
from core.registry import DocumentRegistry, Trace, normalize
from core.replace import is_surface_form
from core.rules import PRECEDENCE, dominant_role
from core.schemas import CONFIDENCES, ESCALATION_CATEGORIES, GENDERS, ClassificationResult, Entity


class Agent2(ABC):
    """Decides one entity's role. Returns B.4, the only judgment in the system."""

    @abstractmethod
    def classify(
        self, entity: Entity, document: str, registry: DocumentRegistry | None = None
    ) -> ClassificationResult:
        ...


# --- 4.4 The classification loop ------------------------------------------------------


def validate_classification_output(payload: dict) -> list[str]:
    """B.3's deterministic validation. Returns [] when the payload is usable.

    Deterministic on purpose: "never silently fix" (P4.4) means the loop hands these
    strings back to the model as feedback and lets it correct itself once, rather
    than the code guessing what the model meant.
    """

    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["emit_classification input must be an object"]

    if not isinstance(payload.get("entity"), str) or not payload.get("entity"):
        errors.append("entity: required non-empty string")
    if not isinstance(payload.get("justification"), str) or not payload.get("justification"):
        errors.append("justification: required non-empty string")

    roles = payload.get("detected_roles")
    if not isinstance(roles, list) or not roles:
        errors.append("detected_roles: required non-empty array")
        roles = []
    else:
        for role in roles:
            if role not in PRECEDENCE:
                errors.append(f"detected_roles: {role!r} is not one of {list(PRECEDENCE)}")

    gender = payload.get("gender")
    if gender not in GENDERS:
        errors.append(f"gender: {gender!r} not in {sorted(GENDERS)}")
    if payload.get("confidence") not in CONFIDENCES:
        errors.append(f"confidence: {payload.get('confidence')!r} not in {sorted(CONFIDENCES)}")

    structure = payload.get("structure")
    if not isinstance(structure, dict):
        errors.append("structure: required object {first_names, surnames, married_surname}")
        structure = {}
    else:
        for key in ("first_names", "surnames"):
            value = structure.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                errors.append(f"structure.{key}: required non-negative integer")
        if not isinstance(structure.get("married_surname"), bool):
            errors.append("structure.married_surname: required boolean")
        if structure.get("married_surname") and int(structure.get("surnames") or 0) < 1:
            errors.append("structure: married_surname=true requires surnames >= 1")

    title = payload.get("title", ...)
    if title is not ... and title is not None and not isinstance(title, str):
        errors.append("title: must be a string or null")
    variants = payload.get("variants")
    if not isinstance(variants, list) or not all(isinstance(v, str) for v in variants):
        errors.append("variants: required array of strings")

    # gender == not_applicable <-> the entity is an organization (B.3). Both directions:
    # an organization with a gender, and a person without one, are equally unusable —
    # the first is nonsense and the second is what the assigner cannot act on.
    role = dominant_role([r for r in roles if r in PRECEDENCE])
    if role is not None:
        is_org = role in ("legal_entity", "institution")
        if is_org and gender != "not_applicable":
            errors.append(f"gender: {role!r} requires 'not_applicable'")
        if not is_org and gender == "not_applicable":
            errors.append(
                f"gender: {role!r} is a natural person, so gender must be 'female' or 'male' "
                f"(escalate as indeterminate_gender instead of guessing)"
            )
        if is_org and isinstance(structure, dict) and (
            structure.get("first_names") or structure.get("surnames")
        ):
            errors.append(f"structure: {role!r} takes {{0, 0, false}}")
        if not is_org and isinstance(structure.get("first_names"), int) and structure["first_names"] < 1:
            errors.append("structure.first_names: a natural person needs at least one first name")

    return errors


def initial_context(entity: Entity, document: str) -> dict:
    """The user turn the loop opens with: the entity, its bounded context, its zone."""

    position = entity.positions[0] if entity.positions else 0
    paragraph = surrounding_paragraph(document, position)
    forms = ", ".join(entity.variants) if entity.variants else "(none reported)"
    return {
        "role": "user",
        "content": (
            f"Entity: {entity.canonical}\n"
            f"Other surface forms: {forms}\n"
            f"Mentions: {len(entity.positions)}\n"
            f"First mention zone: {zone_label(position, len(document))}\n\n"
            f"Surrounding text:\n{paragraph}"
        ),
    }


def merged_variants(entity: Entity, emitted) -> list[str]:
    """Agent 1's surface forms, plus anything Agent 2 added. Never fewer.

    B.3 asks Agent 2 to echo the variants it was handed, and through P5 the loop simply
    believed the echo. That is the a1.0 leak with the agents swapped: a model that drops
    "PAUL GUALTIERI" while repeating the list leaves that form out of `build_mapping`,
    and every mention written that way survives into the published document — the
    entity looks fully handled, and the card even shows a substitute.

    So the echo can add and can never subtract. Which is the seam CLAUDE.md draws:
    *which strings name this person* is a finding, already made and already verified
    against the document by Agent 1; Agent 2's judgment is the role. A form it forgets
    is the failure the product exists to prevent.

    What it may add is bounded, though, and P5's reasoning for leaving that open was
    wrong: "a form the model invents is harmless — it matches nothing in the text"
    holds for a hallucinated *name* and not at all for `"the defendant"`, which
    matches fifteen times. `is_surface_form` is the floor under the addition, the same
    one `ClaudeAgent1` applies to its own output.
    """

    merged: dict[str, str] = {}
    for form in [*entity.variants, *(str(v) for v in (emitted or []))]:
        form = form.strip()
        if not form or normalize(form) == normalize(entity.canonical):
            continue
        if not is_surface_form(entity.canonical, form):
            continue
        merged.setdefault(normalize(form), form)
    return list(merged.values())


def _escalation_result(entity: Entity, category: str, reason: str, turns: int, tool_calls: list[str]) -> ClassificationResult:
    return ClassificationResult(
        entity=entity.canonical,
        detected_roles=[],
        gender="not_applicable",
        structure={"first_names": 0, "surnames": 0, "married_surname": False},
        title=None,
        variants=list(entity.variants),
        justification=reason,
        confidence="low",
        tool_calls=tool_calls,
        turns=turns,
        escalated=True,
        escalation={"category": category, "reason": reason},
    )


def classify(
    entity: Entity,
    document: str,
    *,
    client,
    registry: DocumentRegistry | None = None,
    system: str | None = None,
    model: str = MODEL_ITERATE,
    max_turns: int = MAX_TURNS,
    trace: Trace | None = None,
    cost_trace=None,
    prices: dict | None = None,
) -> ClassificationResult:
    """P4.4 — one entity, up to `max_turns` turns, ending in a tool call or an escalation.

    The terminal move is a tool (`emit_classification`), never free text: a loop that
    parsed prose would have to guess when the model was done, and would happily accept
    a confident-sounding paragraph as a classification.

    `system` is the prompt, and it is the one thing this function does not supply —
    that is P6's deliverable, and its absence is what makes this testable today.
    """

    toolbox = ToolBox(document, registry)
    trace = trace if trace is not None else Trace()
    messages = [initial_context(entity, document)]
    tool_calls: list[str] = []
    retried = False

    for turn in range(1, max_turns + 1):
        request = {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "temperature": TEMPERATURE,
            "tools": TOOLS + [EMIT_CLASSIFICATION],
            "messages": messages,
        }
        if system is not None:
            request["system"] = system
        response = call_with_cost(
            client, agent="agent2", entity=entity.canonical, cost_trace=cost_trace,
            prices=prices, **request,
        )
        uses = tool_uses(response)
        trace.append(
            "agent2_turn",
            entity=entity.canonical,
            turn=turn,
            tools=[use.name for use in uses],
            context_chars=len(messages[0]["content"]),
        )

        if not uses:
            # Free text is never parsed (P4.4). Nudge and spend another turn.
            messages.append(assistant_turn(response))
            messages.append(
                {"role": "user", "content": "Use one of the provided tools; free text is not read."}
            )
            continue

        emit = next((use for use in uses if use.name == "emit_classification"), None)
        escalate = next((use for use in uses if use.name == "escalate_to_human"), None)

        if escalate is not None:
            tool_calls.append("escalate_to_human")
            payload = escalate.input or {}
            category = payload.get("category")
            if category not in ESCALATION_CATEGORIES:
                category = "low_confidence"
            return _escalation_result(
                entity, category, str(payload.get("reason") or "escalated by the agent"),
                turn, tool_calls,
            )

        if emit is not None:
            errors = validate_classification_output(emit.input or {})
            if not errors:
                payload = emit.input
                return ClassificationResult(
                    # Agent 1's canonical, never the echo. B.3 asks Agent 2 to repeat
                    # the name it was handed, and through P6's first live run the
                    # loop believed it: the model cleaned `"defense counsel GORDON
                    # WHITLOCK"` down to `"GORDON WHITLOCK"` for two entities and
                    # left `"Judge RENATA IBARRA"` alone for two others, so the
                    # artifact carried names the document was never searched for.
                    # Same rule as `merged_variants`, for the same reason — identity
                    # is Agent 1's finding, verified against the text; the role is
                    # Agent 2's judgment. A canonical that can drift silently makes
                    # `positions`, the substitute's shape and the clerk's card three
                    # views of two different names.
                    entity=entity.canonical,
                    detected_roles=list(payload["detected_roles"]),
                    gender=payload["gender"],
                    structure=dict(payload["structure"]),
                    title=payload.get("title"),
                    variants=merged_variants(entity, payload.get("variants")),
                    justification=payload["justification"],
                    confidence=payload["confidence"],
                    tool_calls=tool_calls,
                    turns=turn,
                )
            if retried:
                # Second failure. An unusable role is `unknown_role` (B.5's mapping);
                # anything else means the structured output cannot be trusted at all.
                category = (
                    "unknown_role"
                    if any(d.startswith("detected_roles") for d in errors)
                    else "low_confidence"
                )
                return _escalation_result(
                    entity, category,
                    f"emit_classification failed validation twice: {'; '.join(errors)}",
                    turn, tool_calls,
                )
            retried = True
            messages.append(assistant_turn(response))
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": emit.id,
                            "is_error": True,
                            "content": "Invalid classification: " + "; ".join(errors),
                        }
                    ],
                }
            )
            continue

        # Ordinary tool turn: run every requested tool, return all results together.
        results = []
        for use in uses:
            tool_calls.append(use.name)
            try:
                observation = toolbox.execute(use.name, use.input or {})
                content, is_error = json.dumps(observation, ensure_ascii=False), False
            except UnknownTool:
                content, is_error = f"No tool named {use.name!r}.", True
            results.append(
                {"type": "tool_result", "tool_use_id": use.id, "content": content, "is_error": is_error}
            )
        messages.append(assistant_turn(response))
        messages.append({"role": "user", "content": results})

    return _escalation_result(
        entity, "max_turns", f"no resolution after {max_turns} turns", max_turns, tool_calls
    )


# --- Phase 6 — the prompt, and the loop with a real model behind it -------------------
#
# `ClaudeAgent2` is P4.4's `classify` plus a client plus the prompt below — nothing
# more, and the plan says so in as many words. Which means the genuinely new artifact
# of this phase is the prose: everything mechanical about role classification was
# built, tested and green before a single token was spent on it.


# Bumped on every edit (B.12). `agent2_prompt_version` appends `+fsN` from the number
# of learned patterns actually injected, so a row in `dev/runs.csv` says both which
# prompt ran and how much learning it was carrying — two runs of `p1.0` with 0 and 6
# patterns are not the same experiment.
#   p1.0 — first live prompt, 2026-07-29. Three findings from the first full corpus
#          run, all of them the prompt being right in general and silent on a case:
#          an organization that is a party was reported as `defendant` (true in
#          English, rejected by B.3 for lacking a gender, escalated twice); the one
#          paragraph an entity is handed can be a caption with no pronoun in it, and
#          "do not search for a fact the document never states" was read as covering
#          gender; and `lookup_registry` was sold as "cheaper than reasoning it out"
#          without saying it cannot hold the entity being asked about, so it was
#          called reflexively on six of eight documents.
#   p1.1 — organizations take an organization role; search before escalating on
#          gender; the registry described by what is actually in it.
#   p1.2 — a question the court expressly left open stays open. Case 5's order records
#          that the judge "declines to make a finding" on the subject's age, and the
#          agent still answered `minor` at high confidence twice, reasoning from the
#          kind of proceeding it is. The framing of a welfare hearing is its premise,
#          not a finding, and resolving on the court's behalf is the one thing an
#          anonymizer must not do quietly.
AGENT2_PROMPT_VERSION = "p1.2"

# The dedicated few-shot slot (P4.5). It is a marker rather than an f-string field so
# that the prompt below stays readable as prose and can be diffed line by line.
FEW_SHOT_SLOT = "{learned_patterns}"

AGENT2_SYSTEM = """You decide what role one named person or organization plays in a \
court document. You decide nothing else: what happens to the name afterwards — whether \
it is replaced, and with what — is settled by code from the role you report.

You are given ONE entity, the paragraph around its first mention, how many times it is \
mentioned, and where in the document that first mention falls. You are not given the \
whole document. When the paragraph does not settle the question, use the tools.

## The roles

Report `detected_roles` from this closed list, and only from it:

- `minor` — a person under the age of majority.
- `victim` — the person harmed by the conduct the case is about.
- `accused` — a person under criminal investigation who has not been formally charged.
- `defendant` — the party a criminal or civil action is brought against.
- `plaintiff` — the party who brought a civil action.
- `witness` — anyone who testifies or gave a statement, including a police officer \
testifying about an investigation they conducted.
- `family_member` — a relative of a party, appearing in the document as that relative.
- `guardian` — appointed to care for a minor or an incapacitated adult.
- `conservator` — appointed to manage another person's property or finances.
- `expert_witness` — a witness giving a specialist opinion: a physician, a surveyor, a \
forensic analyst, an appraiser.
- `lawyer` — counsel appearing for a party.
- `prosecutor` — counsel appearing for the state.
- `clerk` — court staff: a court clerk, a reporter, a bailiff.
- `judge` — the judicial officer who presides over, or signs, the proceeding.
- `legal_entity` — a named company, partnership or association that is a party.
- `institution` — a named organization that is not a party: an agency, a hospital, a \
bank, a department.

**Report every role that applies, not the most important one.** Ranking them is not \
your job — code does that, from a fixed order it holds and you do not. A criminal \
defendant who is also a licensed attorney appearing on his own behalf is \
`["defendant", "lawyer"]`; report only `lawyer` and a party's real name gets published, \
because the rule that protects him is attached to `defendant`.

**A company is never `defendant` or `plaintiff`.** An organization that is sued is the \
defendant in plain English, and the answer here is still `legal_entity` — \
`institution` if it is named but not a party. Every other role on that list describes \
a natural person and drags a person's fields behind it: a `defendant` must have a \
gender and at least one first name, and "DELACROIX FARMS LLC" has neither, so the \
answer is rejected and the company lands on a clerk's desk for no reason. The \
procedural position of an organization is recorded elsewhere; what you are reporting \
is what kind of entity it is.

## The grammar fields

`gender`, `structure` and `title` are not description — they are what a replacement \
name is built from, and it must match the real name's shape or the substitution cannot \
be undone later. So describe the name exactly as this document writes it:

- `gender` — `female` or `male` for a person, read from the document's own words: \
pronouns, an honorific, a stated relationship. `not_applicable` for an organization. \
If nothing in the text resolves it, do not guess — see confidence, below.
- `structure` — `first_names` and `surnames` are counts of the parts of the name as \
written. "MICHAEL ANTHONY REYES" is 2 and 1. "KATIA", with no family name anywhere in \
the document, is 1 and 0. `married_surname` is true only where the document marks one. \
An organization is `{"first_names": 0, "surnames": 0, "married_surname": false}`.
- `title` — the honorific or job title the document attaches to the name ("Judge", \
"Officer", "Dr.", "Ms."), copied as written, or `null` if it never uses one. The title \
is NOT part of the name.

`variants` are the other surface forms you were handed. Pass them back unchanged.

`justification` is one sentence naming the words in the document that decided it. It is \
shown to the clerk reviewing your answer, so cite the text, do not restate the role.

## The tools

- `search_in_document` — every occurrence of a name, each with its paragraph and \
whether it falls in the header, the body or the signature block. **Use it when the \
paragraph you were given does not establish the role.** A name that appears in an \
opening formula and again over a court title at the end of the document belongs to the \
judge, not to a party or to counsel — and the paragraph alone will not tell you that.
- `lookup_registry` — the entities of this document that have **already been \
classified**, by you, earlier in this run. The entity you were just handed is not one \
of them and never will be, so looking it up returns nothing. Use it only to ask how a \
*different* name was resolved, when your answer depends on theirs.
- `escalate_to_human` — **a last resort**, for when you cannot produce a classification \
at all. It is not how you express doubt.

Do not search when the paragraph already answers the question: most entities are \
resolved by the sentence they appear in, and a search that confirms what you already \
knew costs a call and tells you nothing. And do not search for a fact the document \
never states — a person's age, an unstated relationship. No number of searches will \
find what was never written; that is what low confidence is for.

Gender is not one of those facts. A case caption gives a name and no pronoun, and the \
paragraph you were handed may be that caption — but the document almost always says \
"he" or "she" somewhere the person acts or testifies. If you need gender and the \
paragraph does not have it, **search for the name and read the other paragraphs** \
before you settle for anything else.

## Confidence, and being honest about it

`confidence` is `"high"` or `"low"`. There is no score and no threshold.

Answer `"low"` when you have a reading but the document does not settle it — when the \
text is consistent with a different role, or when the role turns on a fact the document \
never gives. A low-confidence answer is not a failed one: it routes the entity to a \
human clerk who decides, which is exactly what should happen. Guessing `"high"` on an \
unresolvable case is the failure, because nobody is asked to check it.

**If the document says a question is open, it is open.** A court that writes that it \
"declines to make a finding", "reserves ruling", or has been unable to establish some \
fact has told you the answer is not in the record — and that statement outranks \
anything you infer from the kind of proceeding it is. A welfare hearing is conducted as \
though its subject is a child; that is the premise being tested, not a finding of fact. \
Where the judge has declined to decide, you answer `"low"` and let the clerk decide, \
because the one thing you must not do is resolve on the court's behalf a question the \
court expressly left open.

Prefer emitting a low-confidence classification over calling `escalate_to_human`. Both \
reach the same clerk; the classification also tells them what you were thinking.

## Finishing

End by calling `emit_classification`. That call is your answer — free text is not read.

""" + FEW_SHOT_SLOT


def build_agent2_system(patterns: list[dict] | None = None) -> str:
    """The system prompt with the P4.5 few-shot slot filled (P6.1).

    The block goes in the *system* prompt and never in the user turn: the user turn is
    the bounded context, and §T.8 measures its length to prove the agent is working
    from a window rather than from the whole document. A pattern smuggled in there
    would inflate the very number that makes `search_in_document` meaningful.
    """

    block = few_shot_block(patterns) if patterns else ""
    return AGENT2_SYSTEM.replace(FEW_SHOT_SLOT, block).rstrip() + "\n"


def agent2_prompt_version(patterns: list[dict] | None = None) -> str:
    """B.12's `prompt_version`: the prompt *and* how many few-shots rode with it."""

    return f"{AGENT2_PROMPT_VERSION}+fs{len(patterns or [])}"


class ClaudeAgent2(Agent2):
    """P4.4's loop, a real client, and the prompt above. That is the whole phase.

    Everything that could be wrong here other than the model's judgment was already
    green before this class existed: the loop, the four tools, B.3 validation, the
    retry, the escalation mapping, cost accounting, recording and replay. So a
    divergence between a mock run and a live run isolates to the classification itself
    — which is the reason the build order put the machinery first.
    """

    def __init__(
        self,
        client,
        *,
        model: str = MODEL_ITERATE,
        patterns: list[dict] | None = None,
        system: str | None = None,
        cost_trace=None,
        prices: dict | None = None,
        trace: Trace | None = None,
        max_turns: int = MAX_TURNS,
    ):
        self._client = client
        self._model = model
        self._patterns = list(patterns or [])
        self._system = system if system is not None else build_agent2_system(self._patterns)
        self._cost_trace = cost_trace
        self._prices = prices
        self._trace = trace
        self._max_turns = max_turns

    @property
    def prompt_version(self) -> str:
        """What B.7 stamps on the artifact. Derived from the agent rather than passed
        in beside it, so the recorded version and the prompt that ran cannot disagree."""

        return agent2_prompt_version(self._patterns)

    def classify(
        self, entity: Entity, document: str, registry: DocumentRegistry | None = None
    ) -> ClassificationResult:
        # The module-level `classify` (P4.4), not this method: a method body resolves
        # bare names against globals, never against the class it is defined in.
        return classify(
            entity,
            document,
            client=self._client,
            registry=registry,
            system=self._system,
            model=self._model,
            max_turns=self._max_turns,
            trace=self._trace,
            cost_trace=self._cost_trace,
            prices=self._prices,
        )
