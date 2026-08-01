"""The third LLM touchpoint (PRD A.16) — one correction becomes a reusable rule.

`generate(paragraph, wrong_role, correct_role) -> pattern_text` turns one concrete
clerk correction into a rule that transfers to documents it has never seen. It is
handed only the paragraph and the two roles — never the real->substitute mapping —
and its output still has to clear `assert_pattern_clean` (`core/learning.py`) before
anything is written: the paragraph it is shown can itself carry a *real* name
(crossing the BOUNDARY un-substitutes an entity before `_learn_from_correction`
runs, `review.py`), so the guard is what actually keeps a leak out, not the prompt.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ai.config import MODEL_ITERATE, TEMPERATURE
from ai.tools import GENERATE_PATTERN
from ai.transport import call_with_cost, tool_uses
from core.registry import Trace


class PatternGenerator(ABC):
    """B.9 — turns one correction into a depersonalized structural cue.

    It is handed the paragraph and the two roles, and **never** the real->substitute
    mapping. `assert_pattern_clean` (§T.8) is the floor under whatever it returns.
    """

    @abstractmethod
    def generate(self, paragraph: str, wrong_role: str, correct_role: str) -> str: ...


class StubPatternGenerator(PatternGenerator):
    """Part I's stand-in (P4.5): describes the correction without quoting the text.

    Quoting nothing is what makes it safe by construction — the real generator (P7)
    has to be *checked* clean, this one cannot be otherwise. It exists so the learning
    cycle is exercisable end to end before a model is involved.
    """

    def generate(self, paragraph: str, wrong_role: str, correct_role: str) -> str:
        return (
            f"An entity in this structural position was first read as {wrong_role} but is "
            f"{correct_role}. Re-read the surrounding sentence for the role-revealing verb "
            f"before deciding."
        )


class NoPatternGenerated(RuntimeError):
    """The model answered without calling `generate_pattern`, or with an empty one.

    Unreachable with `tool_choice` forcing the tool — raised rather than returning ""
    for the same reason `NoNamesReported` exists: a silently-empty pattern would teach
    nothing while `register_correction` reported success.
    """


PATTERN_GENERATOR_SYSTEM = """You turn one clerk's correction into a reusable rule for a \
future document. You are not deciding anyone's role — that is already settled. Your \
job is to say *why* the correct role is the right reading, in a way that transfers to a \
document you have never seen.

You are given a paragraph from a court document, the role it was first (wrongly) read \
as, and the role a human clerk corrected it to.

**The paragraph may contain a real person's name, or a fictitious name standing in for \
one.** Do not repeat it. Do not repeat any part of it — not a surname, not an \
honorific-plus-surname, not the fictitious name either. Name no one, in either \
direction. Everything you need to say is about the *structure* of the text, not about \
who is in it: what kind of phrase, what position in the document, what verb, what \
convention reveals the role. "A name introduced by a verb of testifying is a witness, \
not the court" is useful and names no one. "PRESTON was misread as a witness" is not — \
it repeats the exact thing this rule must never carry.

Write one sentence. Call `generate_pattern` with it. That call is your entire answer."""


class ClaudePatternGenerator(PatternGenerator):
    """P7 — one call, forced tool, the same shape as `ClaudeAgent1`'s single call.

    `assert_pattern_clean` is the floor this class is checked against (P4.5, §T.8),
    not a ceiling it is trusted to stay under on its own: the prompt above asks it not
    to name anyone, but the paragraph it is shown can carry a real name, so a clean
    prompt is not a substitute for the guard actually running on the output.
    """

    def __init__(
        self,
        client,
        *,
        model: str = MODEL_ITERATE,
        cost_trace=None,
        prices: dict | None = None,
        trace: Trace | None = None,
        system: str = PATTERN_GENERATOR_SYSTEM,
    ):
        self._client = client
        self._model = model
        self._cost_trace = cost_trace
        self._prices = prices
        self._trace = trace
        self._system = system

    def generate(self, paragraph: str, wrong_role: str, correct_role: str) -> str:
        response = call_with_cost(
            self._client,
            agent="pattern_generator",
            entity=None,
            cost_trace=self._cost_trace,
            prices=self._prices,
            model=self._model,
            max_tokens=512,
            temperature=TEMPERATURE,
            system=self._system,
            tools=[GENERATE_PATTERN],
            tool_choice={"type": "tool", "name": "generate_pattern"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Paragraph:\n{paragraph}\n\n"
                        f"Misclassified as: {wrong_role}\n"
                        f"Correct role: {correct_role}"
                    ),
                }
            ],
        )

        generated = next(
            (use for use in tool_uses(response) if use.name == "generate_pattern"), None
        )
        if generated is None:
            raise NoPatternGenerated(
                f"{self._model} answered without calling generate_pattern, though the "
                f"tool was forced."
            )
        pattern_text = str((generated.input or {}).get("pattern_text") or "").strip()
        if not pattern_text:
            raise NoPatternGenerated(
                f"{self._model} called generate_pattern with an empty pattern_text — "
                f"nothing to teach from a blank rule."
            )

        if self._trace is not None:
            self._trace.append(
                "pattern_generated",
                model=self._model,
                wrong_role=wrong_role,
                correct_role=correct_role,
                chars=len(pattern_text),
            )
        return pattern_text
