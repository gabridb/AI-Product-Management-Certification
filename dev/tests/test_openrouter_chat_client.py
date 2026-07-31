"""Tests for `OpenRouterChatClient` and its translation layer (2026-07-31).

`build_client`'s Anthropic SDK client only reaches OpenRouter's Anthropic-compatible
endpoint, which is a pass-through for `anthropic/*` models. Every other row in
`dev/prices.json` (the google/*, qwen/* ones) sits behind OpenRouter's general,
OpenAI-compatible chat-completions API — a different wire format. This module tests
the translation at that boundary in isolation, the same way `test_claude_agent1.py`
tests the loop against `ScriptedClient`: no network, `httpx.MockTransport` standing in
for the real endpoint (§T.2's spirit, applied to a client rather than a loop).

Everything upstream of a client — the tool schemas, the loop, `call_with_cost`,
`Recorder`/`ReplayClient` — is untouched and already covered elsewhere; what's new
here is `openai_request_body` (Anthropic-shaped kwargs -> OpenAI JSON),
`message_from_openai_response` (OpenAI JSON -> this module's `Message`), and
`build_client_for`'s dispatch.
"""

import json

import httpx
import pytest

from ai.agent import (
    MissingCredentials,
    OpenRouterAPIError,
    OpenRouterChatClient,
    ToolUseBlock,
    build_client,
    build_client_for,
    message_from_openai_response,
    openai_request_body,
)

# --- openai_request_body: tools -------------------------------------------------------


@pytest.mark.unit
def test_tool_schema_translates_name_description_and_input_schema():
    tool = {
        "name": "search_in_document",
        "description": "Find every occurrence of a name.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    }
    body = openai_request_body({"model": "m", "messages": [], "tools": [tool]})
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "search_in_document",
                "description": "Find every occurrence of a name.",
                "parameters": tool["input_schema"],
            },
        }
    ]


@pytest.mark.unit
def test_no_tools_key_when_none_were_passed():
    body = openai_request_body({"model": "m", "messages": []})
    assert "tools" not in body


@pytest.mark.unit
def test_forced_tool_choice_translates_to_openai_function_choice():
    body = openai_request_body(
        {"model": "m", "messages": [], "tool_choice": {"type": "tool", "name": "report_names"}}
    )
    assert body["tool_choice"] == {"type": "function", "function": {"name": "report_names"}}


@pytest.mark.unit
def test_omitted_tool_choice_stays_omitted():
    """Every real call site in ai/agent.py either forces a tool or says nothing at
    all — never Anthropic's own `{"type": "auto"}`. OpenAI's default is already
    "auto" once tools are present, so omitting here is the correct translation, not
    a shortcut."""

    body = openai_request_body({"model": "m", "messages": [], "tools": [{"name": "x", "input_schema": {}}]})
    assert "tool_choice" not in body


# --- openai_request_body: messages ----------------------------------------------------


@pytest.mark.unit
def test_system_prompt_becomes_the_first_message():
    body = openai_request_body({"model": "m", "system": "You find names.", "messages": []})
    assert body["messages"][0] == {"role": "system", "content": "You find names."}


@pytest.mark.unit
def test_no_system_message_when_system_is_absent():
    body = openai_request_body({"model": "m", "messages": [{"role": "user", "content": "hi"}]})
    assert body["messages"] == [{"role": "user", "content": "hi"}]


@pytest.mark.unit
def test_plain_string_user_turn_passes_through():
    body = openai_request_body({"model": "m", "messages": [{"role": "user", "content": "Entity: X"}]})
    assert body["messages"] == [{"role": "user", "content": "Entity: X"}]


@pytest.mark.unit
def test_assistant_tool_use_block_becomes_a_tool_call():
    messages = [
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "toolu_1", "name": "search_in_document", "input": {"name": "X"}}],
        }
    ]
    body = openai_request_body({"model": "m", "messages": messages})
    assert body["messages"] == [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "toolu_1",
                    "type": "function",
                    "function": {"name": "search_in_document", "arguments": json.dumps({"name": "X"})},
                }
            ],
        }
    ]


@pytest.mark.unit
def test_assistant_text_and_tool_use_combine_into_one_message():
    messages = [
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Looking this up."},
                {"type": "tool_use", "id": "toolu_1", "name": "lookup_registry", "input": {"name": "X"}},
            ],
        }
    ]
    body = openai_request_body({"model": "m", "messages": messages})
    assert body["messages"][0]["content"] == "Looking this up."
    assert body["messages"][0]["tool_calls"][0]["function"]["name"] == "lookup_registry"


@pytest.mark.unit
def test_tool_result_block_becomes_its_own_tool_role_message():
    messages = [
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": '{"found": false}', "is_error": False}],
        }
    ]
    body = openai_request_body({"model": "m", "messages": messages})
    assert body["messages"] == [{"role": "tool", "tool_call_id": "toolu_1", "content": '{"found": false}'}]


@pytest.mark.unit
def test_multiple_tool_results_in_one_anthropic_turn_become_separate_messages():
    """Anthropic groups every tool's answer from one turn into a single user message;
    OpenAI wants one `role: "tool"` message per result instead."""

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "a", "is_error": False},
                {"type": "tool_result", "tool_use_id": "toolu_2", "content": "b", "is_error": False},
            ],
        }
    ]
    body = openai_request_body({"model": "m", "messages": messages})
    assert body["messages"] == [
        {"role": "tool", "tool_call_id": "toolu_1", "content": "a"},
        {"role": "tool", "tool_call_id": "toolu_2", "content": "b"},
    ]


@pytest.mark.unit
def test_tool_result_error_is_prefixed_since_openai_has_no_is_error_field():
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "Invalid classification: bad role", "is_error": True}
            ],
        }
    ]
    body = openai_request_body({"model": "m", "messages": messages})
    assert body["messages"][0]["content"] == "ERROR: Invalid classification: bad role"


# --- openai_request_body: scalars ------------------------------------------------------


@pytest.mark.unit
def test_max_tokens_and_temperature_pass_through():
    body = openai_request_body({"model": "m", "messages": [], "max_tokens": 2048, "temperature": 0})
    assert body["max_tokens"] == 2048
    assert body["temperature"] == 0


# --- message_from_openai_response ------------------------------------------------------


@pytest.mark.unit
def test_text_only_response_becomes_a_text_block():
    data = {
        "model": "qwen/qwen3.7-flash",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "hello"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2},
    }
    message = message_from_openai_response(data, "qwen/qwen3.7-flash")
    assert len(message.content) == 1
    assert message.content[0].text == "hello"
    assert message.stop_reason == "end_turn"
    assert message.usage.input_tokens == 10
    assert message.usage.output_tokens == 2
    assert message.model == "qwen/qwen3.7-flash"


@pytest.mark.unit
def test_tool_call_response_becomes_a_tool_use_block_with_parsed_arguments():
    data = {
        "model": "m",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "report_names", "arguments": json.dumps({"entities": []})},
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 1},
    }
    message = message_from_openai_response(data, "m")
    assert len(message.content) == 1
    block = message.content[0]
    assert isinstance(block, ToolUseBlock)
    assert block.name == "report_names"
    assert block.input == {"entities": []}
    assert block.id == "call_1"
    assert message.stop_reason == "tool_use"


@pytest.mark.unit
def test_malformed_tool_arguments_fall_back_to_an_empty_dict_rather_than_raising():
    data = {
        "model": "m",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "tool_calls": [
                        {"id": "call_1", "function": {"name": "report_names", "arguments": "{not json"}}
                    ]
                },
            }
        ],
    }
    message = message_from_openai_response(data, "m")
    assert message.content[0].input == {}


@pytest.mark.unit
def test_length_finish_reason_maps_to_anthropics_max_tokens():
    data = {"model": "m", "choices": [{"finish_reason": "length", "message": {"content": "cut off"}}]}
    assert message_from_openai_response(data, "m").stop_reason == "max_tokens"


@pytest.mark.unit
def test_unknown_finish_reason_passes_through():
    data = {"model": "m", "choices": [{"finish_reason": "content_filter", "message": {"content": "x"}}]}
    assert message_from_openai_response(data, "m").stop_reason == "content_filter"


# --- build_client_for: dispatch --------------------------------------------------------


@pytest.mark.unit
def test_anthropic_models_get_the_anthropic_sdk_client(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    client = build_client_for("anthropic/claude-haiku-4.5")
    assert type(client) is type(build_client())


@pytest.mark.unit
def test_non_anthropic_models_get_the_openrouter_chat_client(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    assert isinstance(build_client_for("qwen/qwen3.7-flash"), OpenRouterChatClient)


# --- OpenRouterChatClient: the actual HTTP call, mocked transport ---------------------


@pytest.mark.unit
def test_messages_create_posts_the_translated_body_and_parses_the_reply(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "qwen/qwen3.7-flash",
                "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            },
        )

    client = OpenRouterChatClient(transport=httpx.MockTransport(handler))
    response = client.messages.create(
        model="qwen/qwen3.7-flash", max_tokens=64, temperature=0,
        messages=[{"role": "user", "content": "hi"}],
    )

    assert captured["auth"] == "Bearer or-test-key"
    assert captured["body"]["model"] == "qwen/qwen3.7-flash"
    assert captured["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert response.content[0].text == "ok"
    assert response.usage.input_tokens == 3


@pytest.mark.unit
def test_messages_create_raises_a_named_error_on_a_bad_status(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text='{"error": "bad request"}')

    client = OpenRouterChatClient(transport=httpx.MockTransport(handler))
    with pytest.raises(OpenRouterAPIError):
        client.messages.create(model="qwen/qwen3.7-flash", messages=[{"role": "user", "content": "hi"}])


@pytest.mark.unit
def test_openrouter_chat_client_refuses_without_a_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(MissingCredentials) as excinfo:
        OpenRouterChatClient()
    assert "OPENROUTER_API_KEY" in str(excinfo.value)
