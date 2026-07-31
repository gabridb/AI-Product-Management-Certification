"""The agent boundary (plan §1, P3–P4) — contracts, mocks, tools, and the loop.

This is the only module in the system that will ever need a prompt, a model or a
token. Through Part I it needs none of them: `MockAgent1` and `MockAgent2` are
derived from `answer_key.json`, so **the mock is the spec** and cannot drift from
what the evaluator grades against, and everything Phase 4 adds is exercised against
a `ScriptedClient` instead of an API.

The split between the two agents is the design's: Agent 1 finds *names*, Agent 2
decides *roles*. Neither substitutes anything — every decision about what happens to
the text belongs to `core/`.

**What the mocks deliberately do not do.** `MockAgent2` never returns a pre-baked
`low_confidence` escalation: it returns `confidence: "low"` and lets
`core/pipeline.py` escalate, so the real escalation branch is what runs (§T.4.5). A
mock that emitted the finished escalation would leave that branch untested until the
first live run.

**Phase 4 adds every line the real agents will run, minus the prompt** (plan P4):
bounded context (4.1), the three tools (4.2), `call_with_cost` + the recorder/replay
pair (4.3), the classification loop (4.4), and the pattern generator (4.5). The
division of labor is worth stating once, because it is why both mock layers exist:
`MockAgent2` **bypasses** the loop and tests the pipeline *around* Agent 2;
`ScriptedClient` drives the loop and tests it *inside*. `ClaudeAgent2` (P6) is this
loop plus a real client and a real prompt — nothing more.

The response objects here (`Message`, `TextBlock`, `ToolUseBlock`, `Usage`) are a
minimal stand-in for the Anthropic SDK's: the loop touches only `.content`,
`.stop_reason` and `.usage`, so a real SDK message and a replayed one are
interchangeable without an adapter. They exist because replay has to *reconstruct* a
response from JSON, which the SDK's own types are not built for.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from core.learning import FEW_SHOT_SOFT_CAP, few_shot_block, load_patterns
from core.registry import DocumentRegistry, Trace, normalize
from core.replace import find_entity_positions, is_surface_form, name_tokens
from core.rules import PRECEDENCE, dominant_role
from core.schemas import CONFIDENCES, ESCALATION_CATEGORIES, GENDERS, ClassificationResult, Entity

REPO_ROOT = Path(__file__).resolve().parent.parent
PRICES_PATH = REPO_ROOT / "dev" / "prices.json"
RECORDINGS_DIR = REPO_ROOT / "dev" / "recordings"

# --- Pinned constants (plan §2) ------------------------------------------------------
# Provider: OpenRouter's Anthropic-compatible endpoint (its "Anthropic Skin"), chosen
# 2026-07-29. It speaks the Messages API wire format, so everything Phase 4 built —
# the loop, the tools, the recorder, replay — is unchanged; only the base URL, the
# auth header and the model IDs differ from calling Anthropic directly.
OPENROUTER_BASE_URL = "https://openrouter.ai/api"
# OpenRouter namespaces model IDs and spells the version with a dot: a first-party
# `claude-haiku-4-5` does not resolve there. Verified against its public catalogue.
MODEL_ITERATE = "anthropic/claude-haiku-4.5"
MODEL_EVAL = "anthropic/claude-sonnet-4.6"
# §2 pins temperature 0 on every agent call, for case 2's reproducibility. Both pinned
# models accept it — and that is now the *reason* they are pinned: `temperature` was
# removed from Opus 4.7/4.8/5 and Fable 5 (they answer 400), and Sonnet 5 rejects a
# non-default value. "Upgrading" either pin would break case 2 by construction.
TEMPERATURE = 0
MAX_TURNS = 5
MAX_TOKENS = 2048
CONTEXT_CHARS = 600
# Zone thresholds: first mention below 10% of the document is a header, above 85% is a
# signature block. [DEFAULT] per §2 — the signal case 4 needs, and nothing more.
HEADER_THRESHOLD = 0.10
SIGNATURES_THRESHOLD = 0.85
# FEW_SHOT_SOFT_CAP is imported from `core/learning.py`, not restated here: that module
# owns the cap because it owns the block that gets trimmed, and a second copy of a
# number that *is* policy is the thing that drifts (the reason `core/rules.py` imports
# PRECEDENCE rather than repeating it).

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
    reaches (B.6, 2026-07-27).

    An entity may name its own category with `escalates` (B.6 extension,
    2026-07-29), and that is the form to prefer. The original rule was positional —
    the first N entities take the N declared categories — which is well-defined only
    while the entity whose role is open happens to be the first one mentioned. Case 5
    stopped satisfying that the moment its open question moved off its opening
    paragraph, and positional attribution would have pinned the escalation on the
    wrong person while looking perfectly correct.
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

    named = {
        entity["canonical"]: entity["escalates"] for entity in entities if entity.get("escalates")
    }
    if named:
        if sorted(named.values()) != sorted(categories):
            raise ValueError(
                f"key names escalations {sorted(named.values())} on its entities but declares "
                f"{sorted(categories)} in expected_behavior — the two must agree"
            )
        return named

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
            # key expresses — the tool fields are per-document (B.6). The mock reports
            # exactly what the case *requires*, which is the honest minimum: it does
            # what the document cannot be solved without and nothing more, so mock mode
            # satisfies `required_tool_calls` and trips no `forbidden_tool_calls`.
            tool_calls=list(self._behavior.get("required_tool_calls") or []),
            turns=1,
            escalated=category is not None and category != "low_confidence",
            escalation=(
                {"category": category, "reason": ESCALATION_REASONS[category]}
                if category is not None and category != "low_confidence"
                else None
            ),
        )


# --- 5. ClaudeAgent1: the first real model call --------------------------------------


class MissingCredentials(RuntimeError):
    """No provider key in the environment. Raised at construction, not on the wire."""


ENV_FILE = REPO_ROOT / ".env"


def load_env_file(path: Path | None = None) -> dict[str, str]:
    """Load `KEY=VALUE` lines from `.env` into the environment. Returns what it set.

    `path` defaults to `ENV_FILE` **at call time**, not at definition time. Written
    as `path: Path = ENV_FILE` it would capture the module global once, at import,
    and every later reassignment — including the autouse fixture that keeps the test
    suite away from Gabriel's real `.env` — would silently do nothing.

    Hand-written rather than `python-dotenv`, following the precedent in
    `core/schemas.py`: the plan's stack pins (§1) list `flask`, `anthropic` and
    `pytest`, and this is twenty lines. Tolerates what people actually paste — a
    copied `export` prefix, surrounding quotes, spaces around `=`, `=` inside the
    value — and skips anything it cannot parse rather than raising, because the file
    is a convenience and `MissingCredentials` is a better failure than a parse error.

    **A real environment variable always wins.** Running one command with
    `OPENROUTER_API_KEY=... python ...` is a deliberate act; a `.env` that silently
    overrode it would be a debugging trap.
    """

    loaded: dict[str, str] = {}
    try:
        text = Path(ENV_FILE if path is None else path).read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError, OSError):
        return loaded

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not name or name in os.environ:
            continue
        os.environ[name] = value
        loaded[name] = value
    return loaded


class NoNamesReported(RuntimeError):
    """The model answered without calling `report_names`.

    Unreachable with `tool_choice` forcing the tool — which is precisely why it
    raises instead of returning an empty payload. "No names found" and "the agent
    did not answer" are the same JSON, and the first of them publishes a document
    unredacted.
    """


def _openrouter_api_key(api_key: str | None = None) -> str:
    """The one credential lookup both OpenRouter clients share: `.env` first
    (`load_env_file` never overrides a real environment variable), then
    `OPENROUTER_API_KEY`. Raised at construction, not on the wire, so a missing key
    fails before any tokens could be spent."""

    load_env_file()
    key = api_key or os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise MissingCredentials(
            f"OPENROUTER_API_KEY is not set, and no key was found in {ENV_FILE}. "
            f"Put `OPENROUTER_API_KEY=sk-or-v1-...` in that file (it is gitignored; "
            f"copy .env.example) or export it in the shell. Live mode cannot be faked: "
            f"agents_for_mode('live') refuses to fall back to the mocks."
        )
    return key


def build_client(api_key: str | None = None, base_url: str = OPENROUTER_BASE_URL):
    """The Anthropic SDK pointed at OpenRouter's Anthropic-compatible endpoint.

    `auth_token` and nothing else, deliberately. The SDK sends `Authorization:
    Bearer` for `auth_token` and `X-Api-Key` for `api_key`; sending both gets the
    request rejected, and passing `api_key=""` — the shape OpenRouter's own Claude
    Code instructions use for the *environment variable* — is what actually produces
    both headers here. Leaving `api_key` alone means a stray `ANTHROPIC_API_KEY` from
    some other project sitting in the environment is harmless (pinned by a test).

    Only for `anthropic/*` model ids — OpenRouter's Anthropic-compatible endpoint is a
    pass-through for Anthropic models specifically, not a universal translator. Every
    other model in `dev/prices.json` goes through `OpenRouterChatClient` instead; see
    `build_client_for`, the one place that decides which client a model needs.
    """

    import anthropic

    return anthropic.Anthropic(base_url=base_url, auth_token=_openrouter_api_key(api_key))


# --- OpenRouter's general chat-completions API (non-Anthropic models) ---------------
# `build_client`, above, only reaches OpenRouter's *Anthropic-compatible* endpoint,
# which speaks the Messages API wire format but exists only as a pass-through for
# `anthropic/*` models (see dev/prices.json's `_non_anthropic_note`). The
# google/*, qwen/* rows in that file sit behind OpenRouter's other endpoint —
# its general, OpenAI-compatible chat-completions API — a different wire format
# entirely: `tools` nests under `function`/`parameters` instead of a bare
# `name`/`input_schema`, tool calls come back as `choices[0].message.tool_calls`
# instead of content blocks, and a tool's answer is its own `role: "tool"` message
# instead of a `tool_result` content block grouped into the next user turn.
#
# Translating at the request/response boundary — rather than teaching the loop,
# `ToolBox`, or the three tool schemas two wire formats — is what the existing
# design already invites: every caller in this module only ever produces Anthropic
# Messages-shaped kwargs and only ever reads `Message.content`/`.stop_reason`/
# `.usage` off whatever comes back (see this module's docstring). `OpenRouterChatClient`
# below is the only place that knows the other format exists.

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"

_FINISH_REASON_MAP = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}


class OpenRouterAPIError(RuntimeError):
    """A non-2xx response from OpenRouter's chat-completions endpoint."""


def _openai_tool(tool: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
        },
    }


def _openai_tool_choice(tool_choice: dict | None):
    """Anthropic forces a tool with `{"type": "tool", "name": ...}`; every real call
    site in this module either sends that or omits `tool_choice` altogether (never
    Anthropic's own `{"type": "auto"}`), so those are the only two shapes to handle —
    omitted maps to omitted, since OpenAI's default is already "auto" with tools
    present."""

    if tool_choice is None:
        return None
    return {"type": "function", "function": {"name": tool_choice["name"]}}


def _openai_messages(system: str | None, messages: list[dict]) -> list[dict]:
    """Anthropic message history -> OpenAI's, block by block.

    The one structural difference that matters: Anthropic groups a turn's tool
    results into a single `user` message (a list of `tool_result` blocks); OpenAI
    wants one `role: "tool"` message per result instead. Everything else — plain
    string turns, an assistant's text-plus-`tool_use` turn — maps close to 1:1.
    """

    out: list[dict] = []
    if system:
        out.append({"role": "system", "content": system})
    for message in messages:
        role, content = message["role"], message["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
            tool_calls = [
                {
                    "id": b.get("id", ""),
                    "type": "function",
                    "function": {
                        "name": b.get("name", ""),
                        "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False),
                    },
                }
                for b in content
                if b.get("type") == "tool_use"
            ]
            entry: dict = {"role": "assistant", "content": text or None}
            if tool_calls:
                entry["tool_calls"] = tool_calls
            out.append(entry)
            continue
        # role == "user": each block becomes its own message.
        for block in content:
            if block.get("type") == "tool_result":
                body = block.get("content", "")
                if block.get("is_error"):
                    body = f"ERROR: {body}"
                out.append(
                    {"role": "tool", "tool_call_id": block.get("tool_use_id", ""), "content": body}
                )
            elif block.get("type") == "text":
                out.append({"role": "user", "content": block.get("text", "")})
    return out


def openai_request_body(kwargs: dict) -> dict:
    """The Anthropic Messages-shaped kwargs every prompt in this module builds
    (`model`, `system`, `messages`, `tools`, `tool_choice`, `temperature`,
    `max_tokens`), translated into an OpenRouter chat-completions request body."""

    body: dict = {"model": kwargs["model"], "messages": _openai_messages(kwargs.get("system"), kwargs["messages"])}
    if "max_tokens" in kwargs:
        body["max_tokens"] = kwargs["max_tokens"]
    if "temperature" in kwargs:
        body["temperature"] = kwargs["temperature"]
    if kwargs.get("tools"):
        body["tools"] = [_openai_tool(tool) for tool in kwargs["tools"]]
    tool_choice = _openai_tool_choice(kwargs.get("tool_choice"))
    if tool_choice is not None:
        body["tool_choice"] = tool_choice
    return body


def message_from_openai_response(data: dict, model: str) -> Message:
    """An OpenRouter chat-completions response body, as this module's own `Message`
    — the shape `call_with_cost`, `wire_block`, `Recorder`/`ReplayClient` and the
    loop already agree on, so nothing downstream of a client needs to know which
    wire format answered."""

    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    blocks: list = []
    text = msg.get("content")
    if text:
        blocks.append(TextBlock(text=text))
    for call in msg.get("tool_calls") or []:
        function = call.get("function") or {}
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            arguments = {}
        blocks.append(ToolUseBlock(name=function.get("name", ""), input=arguments, id=call.get("id", "")))
    usage = data.get("usage") or {}
    finish_reason = choice.get("finish_reason")
    return Message(
        content=blocks,
        stop_reason=_FINISH_REASON_MAP.get(finish_reason, finish_reason or "end_turn"),
        usage=Usage(
            input_tokens=int(usage.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage.get("completion_tokens", 0) or 0),
        ),
        model=data.get("model") or model,
    )


class OpenRouterChatClient:
    """`.messages.create(**kwargs)` — the same surface `build_client`'s Anthropic SDK
    client and every scripted/replay stand-in expose (`_Messages`) — backed by
    OpenRouter's general chat-completions API instead of its Anthropic-compatible one.
    A drop-in for `agents_for_mode`/`call_with_cost`/`Recorder`: this class is the only
    place that knows the wire format underneath is not the Messages API.
    """

    def __init__(
        self, api_key: str | None = None, base_url: str = OPENROUTER_CHAT_URL, timeout: float = 120.0,
        transport=None,
    ):
        import httpx

        self._base_url = base_url
        self._http = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={
                "Authorization": f"Bearer {_openrouter_api_key(api_key)}",
                "Content-Type": "application/json",
            },
        )
        self.messages = _Messages(self._create)

    def _create(self, **kwargs) -> Message:
        response = self._http.post(self._base_url, json=openai_request_body(kwargs))
        if response.status_code >= 400:
            raise OpenRouterAPIError(
                f"OpenRouter chat completions returned {response.status_code} for "
                f"model {kwargs.get('model')!r}: {response.text[:500]}"
            )
        return message_from_openai_response(response.json(), kwargs.get("model", ""))


def build_client_for(model: str, api_key: str | None = None):
    """Which client a model needs (P8-follow-up, 2026-07-31): `build_client`'s
    Anthropic SDK for `anthropic/*` model ids, `OpenRouterChatClient` for every other
    row `dev/prices.json` lists. One dispatch point so `agents_for_mode`,
    `review.run_corpus` and `LiveReviewService` never have to know which wire format a
    given model needs — they already only ever pass a model *string* around.
    """

    if model.startswith("anthropic/"):
        return build_client(api_key)
    return OpenRouterChatClient(api_key)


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
            (use for use in _tool_uses(response) if use.name == "report_names"), None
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


def agents_for_mode(
    mode: str,
    *,
    answer_key: dict | None = None,
    document_tag: str | None = None,
    run_id: str | None = None,
    client=None,
    case_id: str | None = None,
    recordings_dir: Path | None = None,
    patterns: list[dict] | None = None,
    model: str = MODEL_ITERATE,
    cost_trace=None,
    trace: Trace | None = None,
    prices: dict | None = None,
    record: bool = True,
) -> tuple[Agent1, Agent2]:
    """The startup switch (plan P3, completed in P6). Never falls back to the mocks.

    Three real modes now:

    * `mock` — the agents derived from the answer key. Untouched by P6, deliberately:
      `MockAgent2` still passing is what makes an L2 failure an orchestration bug by
      construction.
    * `replay` — the *same* `ClaudeAgent1`/`ClaudeAgent2` with a `ReplayClient` behind
      them. There is no `ReplayAgent` class and there should not be: replay is only
      worth anything if it exercises the code that ships.
    * `live` — the real client, wrapped in a `Recorder` whenever the caller says which
      case the recording belongs to. A live run that forgot to record spent real tokens
      for nothing, so recording is the default and `record=False` is the deliberate act.

    Learned patterns are loaded here rather than inside `ClaudeAgent2`, because this
    *is* Agent 2's startup — the moment the plan (P4.5/P6.1) says the few-shot slot is
    filled. Pass `patterns` explicitly to pin it; `[]` means run without learning.
    """

    if mode == "mock":
        if answer_key is None:
            raise ValueError("mock mode needs the answer key it derives from")
        return MockAgent1(answer_key, document_tag), MockAgent2(answer_key, document_tag)

    if mode not in ("replay", "live"):
        raise ValueError(f"unknown mode {mode!r}: expected one of 'mock', 'replay', 'live'")

    directory = Path(recordings_dir) if recordings_dir is not None else RECORDINGS_DIR
    if patterns is None:
        patterns = load_patterns()

    if mode == "replay":
        if case_id is None:
            raise ValueError(
                "replay mode needs a case_id: the recordings live under "
                "dev/recordings/<case_id>/<agent>/, and a ReplayClient with no directory "
                "behind it would fail at the first call as if the recording were "
                "exhausted rather than never found"
            )
        client1 = ReplayClient(directory / case_id, agent="agent1")
        client2 = ReplayClient(directory / case_id, agent="agent2")
    else:
        base = client if client is not None else build_client_for(model)
        if record and case_id is not None:
            client1 = Recorder(base, directory / case_id, agent="agent1")
            client2 = Recorder(base, directory / case_id, agent="agent2")
        else:
            client1 = client2 = base

    common = {"model": model, "cost_trace": cost_trace, "prices": prices, "trace": trace}
    return (
        ClaudeAgent1(client1, **common),
        ClaudeAgent2(client2, patterns=patterns, **common),
    )


# --- 4.1 Bounded context -------------------------------------------------------------


_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


def paragraph_bounds(document: str) -> list[tuple[int, int]]:
    """(start, end) of each paragraph, blank-line separated."""

    bounds, cursor = [], 0
    for match in _PARAGRAPH_BREAK.finditer(document):
        bounds.append((cursor, match.start()))
        cursor = match.end()
    bounds.append((cursor, len(document)))
    return [(start, end) for start, end in bounds if end > start]


def surrounding_paragraph(document: str, position: int, context_chars: int = CONTEXT_CHARS) -> str:
    """The text around `position`: ± `context_chars`, cut back to paragraph boundaries.

    Whole paragraphs when they fit inside the window, a hard character window when
    they do not — a single paragraph longer than the window must not drag the whole
    document into the prompt. That is the §T.8 anti-theater guard's real content:
    `search_in_document` only means something if the agent was not handed the whole
    file to begin with, so on any document longer than 2 x `context_chars` this must
    return less than the document.
    """

    if not document:
        return ""
    position = max(0, min(position, len(document)))
    window_start = max(0, position - context_chars)
    window_end = min(len(document), position + context_chars)

    start, end = window_start, window_end
    for para_start, para_end in paragraph_bounds(document):
        if para_start <= position < para_end or para_start == position:
            start = para_start if para_start >= window_start else window_start
            end = para_end if para_end <= window_end else window_end
            break
    # Pull in whole neighbouring paragraphs while they still fit in the window.
    for para_start, para_end in paragraph_bounds(document):
        if para_end <= start and para_start >= window_start:
            start = min(start, para_start)
        if para_start >= end and para_end <= window_end:
            end = max(end, para_end)
    return document[start:end].strip("\n")


def zone_label(position: int, document_length: int) -> str:
    """`header` / `body` / `signatures` for a first-mention offset (§2 thresholds).

    Cheap, and exactly the signal case 4 turns on: a name that appears only in the
    closing block is the judge who signed, not a party.
    """

    if document_length <= 0:
        return "body"
    ratio = position / document_length
    if ratio < HEADER_THRESHOLD:
        return "header"
    if ratio > SIGNATURES_THRESHOLD:
        return "signatures"
    return "body"


# --- 4.2 The three tools -------------------------------------------------------------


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

TOOLS = [SEARCH_IN_DOCUMENT, LOOKUP_REGISTRY, ESCALATE_TO_HUMAN]


class ToolBox:
    """Executes the three tools against one document and its registry.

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


class UnknownTool(KeyError):
    """The model called a tool that is not on the list it was given."""


# --- 4.3 Transport: response shape, cost wrapper, recorder, replay --------------------


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def to_dict(self) -> dict:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


@dataclass
class TextBlock:
    text: str
    type: str = "text"

    def to_dict(self) -> dict:
        return {"type": "text", "text": self.text}


@dataclass
class ToolUseBlock:
    name: str
    input: dict
    id: str = "toolu_scripted"
    type: str = "tool_use"

    def to_dict(self) -> dict:
        return {"type": "tool_use", "id": self.id, "name": self.name, "input": self.input}


@dataclass
class Message:
    """The subset of an Anthropic message the loop reads."""

    content: list = field(default_factory=list)
    stop_reason: str = "end_turn"
    usage: Usage = field(default_factory=Usage)
    model: str | None = None

    def to_dict(self) -> dict:
        return {
            "content": [block.to_dict() for block in self.content],
            "stop_reason": self.stop_reason,
            "usage": self.usage.to_dict(),
            "model": self.model,
        }


def message_from_dict(data: dict) -> Message:
    """Rebuilds a `Message` from a recorded body (B.8)."""

    blocks: list = []
    for block in data.get("content") or []:
        if block.get("type") == "tool_use":
            blocks.append(
                ToolUseBlock(name=block["name"], input=block.get("input") or {}, id=block.get("id", ""))
            )
        else:
            blocks.append(TextBlock(text=block.get("text", "")))
    usage = data.get("usage") or {}
    return Message(
        content=blocks,
        stop_reason=data.get("stop_reason", "end_turn"),
        usage=Usage(
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
        ),
        model=data.get("model"),
    )


def response_to_dict(response) -> dict:
    """A recordable body from either our `Message` or a real SDK message."""

    for method in ("to_dict", "model_dump"):
        if hasattr(response, method):
            return getattr(response, method)()
    raise TypeError(f"cannot serialize a {type(response).__name__} response for recording")


class UnknownModelPrice(KeyError):
    """`dev/prices.json` has no row for the model a call used.

    Refused rather than priced at zero: a run that silently reports $0 is worse than
    one that stops, because the number ends up in `dev/runs.csv` and is believed.
    """


_PRICES: dict | None = None


def load_prices(path: Path = PRICES_PATH) -> dict:
    global _PRICES
    if _PRICES is None or path != PRICES_PATH:
        prices = json.loads(Path(path).read_text(encoding="utf-8"))
        if path == PRICES_PATH:
            _PRICES = prices
        return prices
    return _PRICES


def price_of(model: str, input_tokens: int, output_tokens: int, prices: dict | None = None) -> float:
    """B.11: tokens x `dev/prices.json`, in USD."""

    table = (prices if prices is not None else load_prices()).get("models") or {}
    if model not in table:
        raise UnknownModelPrice(
            f"no price row for {model!r} in dev/prices.json — add one (it is a [CONFIRM] "
            f"item, so use published figures) rather than letting the run report $0"
        )
    row = table[model]
    return (
        input_tokens * float(row["input_per_mtok"]) / 1_000_000
        + output_tokens * float(row["output_per_mtok"]) / 1_000_000
    )


def call_with_cost(client, *, agent: str, entity: str | None = None, cost_trace=None, prices=None, **kwargs):
    """B.11 — the wrapper every `messages.create` goes through.

    There is no unwrapped path on purpose: the cost table is only trustworthy if it is
    impossible to make a call that misses it, so P5's very first real request goes
    through here too.
    """

    if cost_trace is None:
        from core.registry import COST_TRACE

        cost_trace = COST_TRACE

    response = client.messages.create(**kwargs)
    usage = getattr(response, "usage", None)
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    cost_trace.append(
        agent=agent,
        entity=entity,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=price_of(kwargs.get("model", ""), input_tokens, output_tokens, prices),
    )
    return response


def wire_block(block) -> dict:
    """One assistant content block in the API's own wire form.

    The loop echoes the model's turns back in the next request, and *what class those
    echoes are* used to depend on who answered: `anthropic.types.TextBlock` live,
    this module's dataclass on replay. The two serialize differently (the SDK's
    carries `citations`/`caller`), so the same conversation hashed two ways and no
    multi-turn exchange could be replayed at all — found the first time a whole corpus
    was recorded (P6, 2026-07-29). Reducing every block to the wire form the API
    documents removes the dependency instead of teaching the hash about each class.

    Unknown block types are passed through as-is rather than raising: a live run must
    not die because a model grew a new block kind. It will not round-trip through
    `message_from_dict` (which rebuilds text and tool_use only), so replay fails on
    the hash — loudly, at the point where fidelity is actually the claim being made.
    """

    if isinstance(block, dict):
        get = block.get
    else:
        def get(key, default=None):
            return getattr(block, key, default)

    block_type = get("type", "text")
    if block_type == "tool_use":
        return {
            "type": "tool_use",
            "id": get("id", ""),
            "name": get("name", ""),
            "input": get("input") or {},
        }
    if block_type == "text":
        return {"type": "text", "text": get("text", "")}
    return block if isinstance(block, dict) else response_to_dict(block)


def assistant_turn(response) -> dict:
    """The model's turn, ready to be appended to the message history."""

    return {
        "role": "assistant",
        "content": [wire_block(block) for block in getattr(response, "content", [])],
    }


def request_hash(kwargs: dict) -> str:
    """A stable fingerprint of one request, for B.8's hash check.

    Strict about JSON on purpose. A `default=str` fallback here used to stringify the
    SDK's content-block objects, which made the bug `wire_block` fixes invisible: the
    hash stayed *computable* while quietly depending on a class name and a repr. A
    request that cannot be serialized is one whose fingerprint would not mean
    anything, so it raises where the unhashable value entered rather than surfacing
    later as an unexplained replay mismatch.
    """

    canonical = json.dumps(kwargs, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ReplayExhausted(RuntimeError):
    """The recording ran out before the loop stopped asking."""


class ReplayHashMismatch(RuntimeError):
    """The replayed request is not the one that was recorded.

    Raised rather than tolerated: replay's whole value is that it reproduces a run
    exactly, and a response served against a request it never answered is a
    reproduction of nothing.
    """


class _Messages:
    """The `.messages.create(...)` surface, so wrappers are drop-in for a real client."""

    def __init__(self, create):
        self.create = create


class Recorder:
    """Wraps a client and writes each exchange to `dev/recordings/<case>/<agent>/<n>.json`."""

    def __init__(self, client, directory: Path, agent: str = "agent2"):
        self._client = client
        self._directory = Path(directory) / agent
        self._index = 0
        self.messages = _Messages(self._create)

    def _create(self, **kwargs):
        response = self._client.messages.create(**kwargs)
        self._directory.mkdir(parents=True, exist_ok=True)
        (self._directory / f"{self._index:03d}.json").write_text(
            json.dumps(
                {"request_hash": request_hash(kwargs), "response": response_to_dict(response)},
                sort_keys=True, ensure_ascii=False, indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self._index += 1
        return response


class ReplayClient:
    """Serves recorded responses in call order (B.8)."""

    def __init__(self, directory: Path, agent: str = "agent2", check_hash: bool = True):
        self._paths = sorted((Path(directory) / agent).glob("*.json"))
        self._index = 0
        self._check_hash = check_hash
        self.messages = _Messages(self._create)

    def _create(self, **kwargs):
        if self._index >= len(self._paths):
            raise ReplayExhausted(
                f"recording holds {len(self._paths)} response(s); the loop asked for one more"
            )
        recorded = json.loads(self._paths[self._index].read_text(encoding="utf-8"))
        self._index += 1
        if self._check_hash and recorded.get("request_hash") != request_hash(kwargs):
            raise ReplayHashMismatch(
                f"request {self._index - 1} does not match what was recorded — the prompt, "
                f"the tools or the document changed since"
            )
        return message_from_dict(recorded["response"])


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


def _tool_uses(response) -> list:
    return [block for block in getattr(response, "content", []) if getattr(block, "type", "") == "tool_use"]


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
        uses = _tool_uses(response)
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


# --- 4.5 Pattern generation -----------------------------------------------------------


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


# --- Phase 6 — Agent 2: the prompt, and the loop with a real model behind it ----------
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


class MisclassifyingMockAgent2(MockAgent2):
    """`MockAgent2` with a deliberate wrong answer (P4.5).

    The deterministic stand-in for "the agent got it wrong", so the correction ->
    pattern -> few-shot cycle can be driven through the UI with no model in the loop.
    """

    def __init__(self, answer_key: dict, wrong_roles: dict[str, str], document_tag: str | None = None):
        super().__init__(answer_key, document_tag)
        self._wrong_roles = {normalize(name): role for name, role in wrong_roles.items()}

    def classify(self, entity: Entity, document: str, registry: DocumentRegistry | None = None):
        result = super().classify(entity, document, registry)
        wrong = self._wrong_roles.get(normalize(result.entity))
        if wrong is not None:
            result.detected_roles = [wrong]
            result.justification = f"Deliberately misclassified as {wrong} (P4.5 stand-in)."
        return result


# --- Phase 7 — ClaudePatternGenerator: the third LLM touchpoint (PRD A.16) -----------
#
# `generate(paragraph, wrong_role, correct_role) -> pattern_text` turns one concrete
# clerk correction into a rule that transfers to documents it has never seen. It is
# handed only the paragraph and the two roles — never the real->substitute mapping —
# and its output still has to clear `assert_pattern_clean` (core/learning.py) before
# anything is written: the paragraph it is shown can itself carry a *real* name
# (crossing the BOUNDARY un-substitutes an entity before `_learn_from_correction`
# runs, review.py), so the guard is what actually keeps a leak out, not the prompt.


class NoPatternGenerated(RuntimeError):
    """The model answered without calling `generate_pattern`, or with an empty one.

    Unreachable with `tool_choice` forcing the tool — raised rather than returning ""
    for the same reason `NoNamesReported` exists: a silently-empty pattern would teach
    nothing while `register_correction` reported success.
    """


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
            (use for use in _tool_uses(response) if use.name == "generate_pattern"), None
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
