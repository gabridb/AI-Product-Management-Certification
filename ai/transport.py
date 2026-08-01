"""4.3 Transport: response shape, cost wrapper, recorder, replay.

Everything between an agent and a client lives here, and nothing here knows which
agent is calling or which wire format answered.

The response objects (`Message`, `TextBlock`, `ToolUseBlock`, `Usage`) are a minimal
stand-in for the Anthropic SDK's: the loop touches only `.content`, `.stop_reason` and
`.usage`, so a real SDK message and a replayed one are interchangeable without an
adapter. They exist because replay has to *reconstruct* a response from JSON, which
the SDK's own types are not built for — and because `ai/clients.py`'s non-Anthropic
client builds one out of a completely different response body.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from ai.config import PRICES_PATH


# --- The response shape --------------------------------------------------------------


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


def tool_uses(response) -> list:
    """The `tool_use` blocks of a response, whoever built it.

    Every agent in this package reads its answer out of a forced or emitted tool call,
    so this is the one place that knows how a tool call is spelled in a response.
    """

    return [block for block in getattr(response, "content", []) if getattr(block, "type", "") == "tool_use"]


# --- Cost (B.11) ---------------------------------------------------------------------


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


# --- Echoing the model's own turns back ----------------------------------------------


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


# --- Recording and replay (B.8) ------------------------------------------------------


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
