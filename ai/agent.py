"""The agent boundary (plan §1, P3–P8) — the mode switch, and the package's front door.

This module is two things and nothing else: `agents_for_mode`, the startup switch that
decides which pair of agents a run gets, and a re-export of the `ai/` package's public
surface so every caller (`review.py`, `dev/evaluate.py`, `dev/run_agent1.py`, the test
suite) keeps importing from one stable place — the file §1 of the plan pins.

**The map.** What used to be one 2,000-line file is now one module per concern, split
along the seam the design already draws — Agent 1 finds *names*, Agent 2 decides
*roles*, the pattern generator turns a correction into a rule. Neither substitutes
anything: every decision about what happens to the text belongs to `core/`.

| module                  | what lives there                                          |
| ----------------------- | --------------------------------------------------------- |
| `ai/config.py`          | paths, the §2 pinned constants (models, temperature, turns) |
| `ai/clients.py`         | credentials, `.env`, both OpenRouter wire formats           |
| `ai/transport.py`       | 4.3 — response shape, prices, `call_with_cost`, record/replay |
| `ai/context.py`         | 4.1 — the bounded window Agent 2 works from                  |
| `ai/tools.py`           | 4.2 — every tool schema, and `ToolBox` which runs two of them |
| `ai/agent1.py`          | `Agent1`, its prompt, `ClaudeAgent1`                         |
| `ai/agent2.py`          | `Agent2`, B.3 validation, the 4.4 loop, its prompt, `ClaudeAgent2` |
| `ai/pattern_generator.py` | `PatternGenerator`, the stub, `ClaudePatternGenerator` (P7) |
| `ai/mocks.py`           | the answer-key agents — Part I's whole model layer            |

**Why the mocks still matter.** `MockAgent1`/`MockAgent2` are derived from
`answer_key.json`, so **the mock is the spec** and cannot drift from what the evaluator
grades against. `MockAgent2` still passing is what makes an L2 failure an orchestration
bug by construction. Two mock layers exist for two different jobs: `MockAgent2`
**bypasses** the loop and tests the pipeline *around* Agent 2; `ScriptedClient` drives
the loop and tests it *inside*. `ClaudeAgent2` is that loop plus a real client and a
real prompt — nothing more.
"""

from __future__ import annotations

from pathlib import Path

from core.learning import FEW_SHOT_SOFT_CAP, load_patterns
from core.registry import Trace

from ai.agent1 import (
    AGENT1_PROMPT_VERSION,
    AGENT1_SYSTEM,
    Agent1,
    ClaudeAgent1,
    NoNamesReported,
)
from ai.agent2 import (
    AGENT2_PROMPT_VERSION,
    AGENT2_SYSTEM,
    FEW_SHOT_SLOT,
    Agent2,
    ClaudeAgent2,
    agent2_prompt_version,
    build_agent2_system,
    classify,
    initial_context,
    merged_variants,
    validate_classification_output,
)
# `ENV_FILE` and `load_env_file` are **deliberately not re-exported.** `load_env_file`
# reads `ENV_FILE` as `ai.clients`'s own module global at call time, so a test that
# redirected a re-exported copy here (`monkeypatch.setattr(ai.agent, "ENV_FILE", ...)`)
# would be a silent no-op — and the autouse fixture that keeps the suite away from
# Gabriel's real `.env` depends on that redirect actually biting. Patch `ai.clients`.
from ai.clients import (
    OPENROUTER_CHAT_URL,
    MissingCredentials,
    OpenRouterAPIError,
    OpenRouterChatClient,
    build_client,
    build_client_for,
    message_from_openai_response,
    openai_request_body,
)
from ai.config import (
    CONTEXT_CHARS,
    HEADER_THRESHOLD,
    MAX_TOKENS,
    MAX_TURNS,
    MODEL_EVAL,
    MODEL_ITERATE,
    OPENROUTER_BASE_URL,
    PRICES_PATH,
    RECORDINGS_DIR,
    REPO_ROOT,
    SIGNATURES_THRESHOLD,
    TEMPERATURE,
)
from ai.context import paragraph_bounds, surrounding_paragraph, zone_label
from ai.mocks import (
    ESCALATION_REASONS,
    MisclassifyingMockAgent2,
    MockAgent1,
    MockAgent2,
    UnknownEntity,
    declared_escalations,
)
from ai.pattern_generator import (
    PATTERN_GENERATOR_SYSTEM,
    ClaudePatternGenerator,
    NoPatternGenerated,
    PatternGenerator,
    StubPatternGenerator,
)
from ai.tools import (
    EMIT_CLASSIFICATION,
    ESCALATE_TO_HUMAN,
    GENERATE_PATTERN,
    LOOKUP_REGISTRY,
    REPORT_NAMES,
    SEARCH_IN_DOCUMENT,
    TOOLS,
    ToolBox,
    UnknownTool,
)
from ai.transport import (
    Message,
    Recorder,
    ReplayClient,
    ReplayExhausted,
    ReplayHashMismatch,
    TextBlock,
    ToolUseBlock,
    UnknownModelPrice,
    Usage,
    assistant_turn,
    call_with_cost,
    load_prices,
    message_from_dict,
    price_of,
    request_hash,
    response_to_dict,
    tool_uses,
    wire_block,
)

__all__ = [
    # The switch this module owns
    "agents_for_mode",
    # Contracts and their implementations, by agent
    "Agent1", "ClaudeAgent1", "AGENT1_PROMPT_VERSION", "AGENT1_SYSTEM", "NoNamesReported",
    "Agent2", "ClaudeAgent2", "AGENT2_PROMPT_VERSION", "AGENT2_SYSTEM", "FEW_SHOT_SLOT",
    "build_agent2_system", "agent2_prompt_version", "classify", "initial_context",
    "merged_variants", "validate_classification_output",
    "PatternGenerator", "StubPatternGenerator", "ClaudePatternGenerator",
    "NoPatternGenerated", "PATTERN_GENERATOR_SYSTEM",
    # The answer-key agents
    "MockAgent1", "MockAgent2", "MisclassifyingMockAgent2", "UnknownEntity",
    "ESCALATION_REASONS", "declared_escalations",
    # Tools
    "SEARCH_IN_DOCUMENT", "LOOKUP_REGISTRY", "ESCALATE_TO_HUMAN", "EMIT_CLASSIFICATION",
    "REPORT_NAMES", "GENERATE_PATTERN", "TOOLS", "ToolBox", "UnknownTool",
    # Transport
    "Message", "TextBlock", "ToolUseBlock", "Usage", "message_from_dict",
    "response_to_dict", "tool_uses", "wire_block", "assistant_turn", "request_hash",
    "call_with_cost", "price_of", "load_prices", "UnknownModelPrice",
    "Recorder", "ReplayClient", "ReplayExhausted", "ReplayHashMismatch",
    # Clients
    "MissingCredentials", "build_client", "build_client_for", "OpenRouterChatClient",
    "OpenRouterAPIError", "OPENROUTER_CHAT_URL", "openai_request_body",
    "message_from_openai_response",
    # Bounded context
    "paragraph_bounds", "surrounding_paragraph", "zone_label",
    # Constants and paths
    "REPO_ROOT", "PRICES_PATH", "RECORDINGS_DIR", "OPENROUTER_BASE_URL",
    "MODEL_ITERATE", "MODEL_EVAL", "TEMPERATURE", "MAX_TURNS", "MAX_TOKENS",
    "CONTEXT_CHARS", "HEADER_THRESHOLD", "SIGNATURES_THRESHOLD", "FEW_SHOT_SOFT_CAP",
]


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

    `build_client_for` is called as this module's own global on purpose: that is what
    lets a test redirect client construction with
    `monkeypatch.setattr(ai.agent, "build_client_for", ...)` without a network.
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
