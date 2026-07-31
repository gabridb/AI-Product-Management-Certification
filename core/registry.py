"""Document registry and trace structures (plan P2.4).

`DocumentRegistry` is the per-document memory the `lookup_registry` tool (P4.2)
queries: "have we already resolved this name in this file, and as what?" Its
`lookup` is tolerant to variants because the agent hands over whatever surface form
it found in the text, not the canonical — matching is done on the §T.6 normal form
(casefold -> NFD -> strip combining marks -> collapse whitespace), the same
normalization `dev/evaluate.py` uses for generous matching.

`Trace` and `CostTrace` are the two event lists the artifact carries: what the
agents did, and what it cost. They are plain append-only lists of JSON-serializable
dicts — the templates render them, `core/pipeline.py` (P3) fills them, and
`call_with_cost` (P4.3, B.11) is the only writer of the cost one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field

_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """§T.6: casefold -> NFD -> strip combining marks -> collapse whitespace."""

    decomposed = unicodedata.normalize("NFD", text.casefold())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WHITESPACE.sub(" ", stripped).strip()


@dataclass
class RegistryRecord:
    canonical: str
    substitute: str | None
    role: str | None
    justification: str
    confidence: str
    variants: list[str] = field(default_factory=list)


class DocumentRegistry:
    """canonical entity -> {substitute, role, justification, confidence, variants}."""

    def __init__(self) -> None:
        self._records: dict[str, RegistryRecord] = {}
        self._index: dict[str, str] = {}  # normalized surface form -> canonical

    def register(
        self,
        canonical: str,
        *,
        substitute: str | None,
        role: str | None,
        justification: str = "",
        confidence: str = "high",
        variants: list[str] | None = None,
    ) -> RegistryRecord:
        """Records one entity's resolution, replacing any earlier one.

        One document, one decision per entity: a clerk correction overwrites rather
        than stacking a second record a later lookup might win.
        """

        variants = list(variants or [])
        self._index = {key: name for key, name in self._index.items() if name != canonical}
        record = RegistryRecord(
            canonical=canonical,
            substitute=substitute,
            role=role,
            justification=justification,
            confidence=confidence,
            variants=variants,
        )
        self._records[canonical] = record
        for form in [canonical, *variants]:
            if form:
                self._index[normalize(form)] = canonical
        return record

    def lookup(self, name: str) -> RegistryRecord | None:
        canonical = self._index.get(normalize(name or ""))
        return self._records.get(canonical) if canonical else None

    def as_dict(self) -> dict:
        return {canonical: asdict(record) for canonical, record in self._records.items()}

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.lookup(name) is not None

    def __iter__(self):
        return iter(self._records.values())

    def __len__(self) -> int:
        return len(self._records)


class Trace:
    """Append-only list of what happened, one dict per event."""

    def __init__(self) -> None:
        self._events: list[dict] = []

    def append(self, event: str, **fields) -> dict:
        record = {"event": event, **fields}
        self._events.append(record)
        return record

    def as_list(self) -> list[dict]:
        # A copy: a template or an artifact writer holding the live list could
        # append to the trace by accident.
        return [dict(event) for event in self._events]

    def reset(self) -> None:
        self._events.clear()

    def __len__(self) -> int:
        return len(self._events)


class CostTrace(Trace):
    """B.11's cost events, keyed by agent / entity, plus the sums the UI renders."""

    def append(  # type: ignore[override]
        self,
        *,
        agent: str,
        entity: str | None,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> dict:
        return super().append(
            "llm_call",
            agent=agent,
            entity=entity,
            input_tokens=int(input_tokens),
            output_tokens=int(output_tokens),
            cost_usd=float(cost_usd),
        )

    def total_tokens(self) -> int:
        return sum(e["input_tokens"] + e["output_tokens"] for e in self._events)

    def total_cost_usd(self) -> float:
        return sum(e["cost_usd"] for e in self._events)

    def tokens_by_agent(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for event in self._events:
            totals[event["agent"]] = (
                totals.get(event["agent"], 0) + event["input_tokens"] + event["output_tokens"]
            )
        return totals

    def tokens_by_entity(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for event in self._events:
            if event["entity"] is None:
                continue
            totals[event["entity"]] = (
                totals.get(event["entity"], 0) + event["input_tokens"] + event["output_tokens"]
            )
        return totals

    def cost_by_agent(self) -> dict[str, float]:
        totals: dict[str, float] = {}
        for event in self._events:
            totals[event["agent"]] = totals.get(event["agent"], 0.0) + event["cost_usd"]
        return totals

    def cost_by_entity(self) -> dict[str, float]:
        totals: dict[str, float] = {}
        for event in self._events:
            if event["entity"] is None:
                continue
            totals[event["entity"]] = totals.get(event["entity"], 0.0) + event["cost_usd"]
        return totals


# Module-level instances the pipeline (P3) and the cost wrapper (P4.3) append to.
TRACE = Trace()
COST_TRACE = CostTrace()
