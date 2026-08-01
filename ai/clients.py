"""Credentials and the two wire formats OpenRouter speaks.

Everything about *reaching* a model lives here and nowhere else: the key lookup, the
`.env` file, the Anthropic-compatible client, the chat-completions translation layer,
and `build_client_for` — the one dispatch point that decides which of the two a given
model id needs. No agent in this package knows a wire format exists.

**`ENV_FILE` is read as this module's own global at call time.** A test that redirects
it must patch `ai.clients.ENV_FILE`; `ai/agent.py` deliberately does not re-export it,
because a re-exported copy would make that redirect a silent no-op — and the autouse
fixture keeping the suite away from a real `.env` depends on the redirect biting.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ai.config import OPENROUTER_BASE_URL, REPO_ROOT
from ai.transport import Message, TextBlock, ToolUseBlock, Usage, _Messages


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
# non-anthropic rows in that file sit behind OpenRouter's other endpoint —
# its general, OpenAI-compatible chat-completions API — a different wire format
# entirely: `tools` nests under `function`/`parameters` instead of a bare
# `name`/`input_schema`, tool calls come back as `choices[0].message.tool_calls`
# instead of content blocks, and a tool's answer is its own `role: "tool"` message
# instead of a `tool_result` content block grouped into the next user turn.
#
# Translating at the request/response boundary — rather than teaching the loop,
# `ToolBox`, or the three tool schemas two wire formats — is what the existing
# design already invites: every caller in this package only ever produces Anthropic
# Messages-shaped kwargs and only ever reads `Message.content`/`.stop_reason`/
# `.usage` off whatever comes back (see `ai/transport.py`). `OpenRouterChatClient`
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
    site in this package either sends that or omits `tool_choice` altogether (never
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
    """The Anthropic Messages-shaped kwargs every prompt in this package builds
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
    """An OpenRouter chat-completions response body, as this package's own `Message`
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
