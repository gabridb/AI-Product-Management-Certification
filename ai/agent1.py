"""Agent 1 — finds the *names*. It decides nothing about what happens to them.

One call, one forced tool, no retry (P5). The split from Agent 2 is the design's:
identity is a finding, verified against the text; the role is a judgment.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ai.config import MAX_TOKENS, MODEL_ITERATE, TEMPERATURE
from ai.tools import REPORT_NAMES
from ai.transport import call_with_cost, tool_uses
from core.registry import Trace
from core.replace import find_entity_positions, is_surface_form, name_tokens


class Agent1(ABC):
    """Finds the names. Returns the B.2 `report_names` payload, nothing else."""

    @abstractmethod
    def report_names(self, document: str) -> dict:
        """-> {"entities": [{"canonical_name": str, "variants": [str], "positions": [int]}]}"""


class NoNamesReported(RuntimeError):
    """The model answered without calling `report_names`.

    Unreachable with `tool_choice` forcing the tool — which is precisely why it
    raises instead of returning an empty payload. "No names found" and "the agent
    did not answer" are the same JSON, and the first of them publishes a document
    unredacted.
    """


# Bumped on every edit, so `dev/runs.csv` stays interpretable (B.12).
#   a1.0 — first live run, 2026-07-29. Leaked: it folded titles into the canonical
#          name ("Officer MARCUS KOWALSKI") and then reported no variants, so the 8
#          "Officer Kowalski" mentions in case 1 were invisible to the replacement
#          engine — 8 of 9 mentions of a must-anonymize witness would have survived
#          into the published document.
#   a1.1 — titles are excluded from the canonical name and every distinct surface
#          form must be listed, with the short repeated form called out by name.
AGENT1_PROMPT_VERSION = "a1.1"

AGENT1_SYSTEM = """You find names in court documents. You do not decide what happens to them.

Report every named natural person and every named organization that appears in the \
document — parties, counsel, judges, witnesses, experts, court staff, companies, \
institutions.

Each entity gets ONE entry, with two parts:

- `canonical_name`: the person's own name, as the document spells it, WITHOUT any \
honorific or job title. Write "RENATA IBARRA", not "Judge RENATA IBARRA". Write \
"MARCUS KOWALSKI", not "Officer MARCUS KOWALSKI". Write "ELENA VOSS", not "Assistant \
District Attorney ELENA VOSS". Titles are recorded separately later; a canonical name \
carrying one cannot be matched against the same person's shorter mentions. For an \
organization, the canonical name includes its corporate suffix ("DELACROIX FARMS LLC").

- `variants`: EVERY other distinct way that same entity is written anywhere in the \
document, copied exactly. This includes the title-bearing forms you just excluded \
("Judge RENATA IBARRA", "Officer Kowalski", "Dr. Foss", "Mr. Reyes"), shortened forms \
("MICHAEL REYES" for "MICHAEL ANTHONY REYES"), and bare surnames.

Getting `variants` complete is the most important thing you do. A document usually \
names someone in full once and then refers to them briefly dozens of times — those \
brief forms are the bulk of the mentions, and any form you leave out is a mention that \
stays in the published document. Before you finish an entry, re-scan the document for \
that person and check that every way they are written appears either as the canonical \
name or in the variants list.

Rules:
- Copy every name character for character as the document writes it, including \
capitalisation and punctuation. What you report is searched for verbatim; a \
paraphrased, re-capitalised or normalised name cannot be found.
- List each distinct surface form once. Do not repeat the canonical name in variants, \
and do not list a form that does not appear in the document.
- Do not invent a fuller name than the document gives. If someone is only ever \
"KATIA", the canonical name is "KATIA".
- Do not report unnamed people ("the defendant", "the arresting officer"), the court \
itself, or place names.
- Report the entity even if you are unsure what role the person plays. Deciding roles \
is somebody else's job; missing a name, or missing one of its forms, is the failure \
that matters here."""


class ClaudeAgent1(Agent1):
    """Plain text in, a B.2 `report_names` payload out. One call, forced tool (P5).

    Forcing the tool is what removes free-text JSON parsing from the system. There is
    no retry: the plan is explicit that Agent 1's misses are accepted rather than
    mitigated, because the clerk's "add missed entity" flow already covers them — and
    a retry loop here would spend tokens re-asking a question the human can answer in
    one click.
    """

    def __init__(
        self,
        client,
        *,
        model: str = MODEL_ITERATE,
        cost_trace=None,
        prices: dict | None = None,
        trace: Trace | None = None,
        system: str = AGENT1_SYSTEM,
    ):
        self._client = client
        self._model = model
        self._cost_trace = cost_trace
        self._prices = prices
        self._trace = trace
        self._system = system

    def report_names(self, document: str) -> dict:
        response = call_with_cost(
            self._client,
            agent="agent1",
            entity=None,
            cost_trace=self._cost_trace,
            prices=self._prices,
            model=self._model,
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
            system=self._system,
            tools=[REPORT_NAMES],
            tool_choice={"type": "tool", "name": "report_names"},
            # The whole document, unlike Agent 2's bounded window: a name in a
            # paragraph that was never sent could not be found by any prompt.
            messages=[{"role": "user", "content": document}],
        )

        reported = next(
            (use for use in tool_uses(response) if use.name == "report_names"), None
        )
        if reported is None:
            raise NoNamesReported(
                f"{self._model} answered without calling report_names, though the tool "
                f"was forced. Refusing to report 'no names found' for a document that "
                f"was never actually read."
            )

        entities = []
        for item in (reported.input or {}).get("entities") or []:
            canonical = str(item.get("canonical_name") or "").strip()
            if not canonical:
                continue
            # A canonical that carries none of a name is not an entity. `"the
            # defendant"` reported as one would take a substitute and rewrite every
            # sentence that mentions the role.
            if not name_tokens(canonical):
                continue
            # Keep only forms that literally occur in the document **and** carry part
            # of the name. Occurring is not enough, and that gap was the second live
            # failure (P6): `"the defendant"` occurs 15 times and is not a name, so
            # every one of those sentences came back wearing a fictitious person.
            # A hallucinated name fails the first half — it has no positions, so it
            # would become a review card pinned to nothing and burn a substitute on
            # somebody who was never in the case.
            variants = [
                variant
                for variant in (str(v).strip() for v in item.get("variants") or [])
                if variant
                and variant != canonical
                and variant in document
                and is_surface_form(canonical, variant)
            ]
            positions = find_entity_positions(document, [canonical, *variants])
            if not positions:
                continue
            entities.append(
                {"canonical_name": canonical, "variants": variants, "positions": positions}
            )

        if self._trace is not None:
            self._trace.append(
                "agent1_report_names",
                model=self._model,
                reported=len(((reported.input or {}).get("entities")) or []),
                kept=len(entities),
                document_chars=len(document),
            )
        return {"entities": entities}
