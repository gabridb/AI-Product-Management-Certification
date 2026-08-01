import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES_DIR = REPO_ROOT / "dev" / "cases"
FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"


def _case_ids() -> list[str]:
    return sorted(p.name for p in CASES_DIR.iterdir() if p.is_dir())


def _fixture_names() -> list[str]:
    return sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))


def _load_case(case_id: str) -> dict:
    case_dir = CASES_DIR / case_id
    answer_key = json.loads((case_dir / "answer_key.json").read_text(encoding="utf-8"))
    if (case_dir / "document.txt").exists():
        documents = {"default": (case_dir / "document.txt").read_text(encoding="utf-8")}
    else:
        documents = {
            "a": (case_dir / "document_a.txt").read_text(encoding="utf-8"),
            "b": (case_dir / "document_b.txt").read_text(encoding="utf-8"),
        }
    return {"case_id": case_id, "answer_key": answer_key, "documents": documents}


@pytest.fixture
def case():
    """case(case_id) -> {"case_id", "answer_key", "documents"}."""

    return _load_case


@pytest.fixture(params=_case_ids())
def all_cases(request) -> dict:
    return _load_case(request.param)


def _load_ui_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def ui_fixture():
    """ui_fixture(name) -> the parsed B.7 fixture dict for dev/fixtures/<name>.json."""

    return _load_ui_fixture


@pytest.fixture(params=_fixture_names())
def all_ui_fixtures(request) -> dict:
    return _load_ui_fixture(request.param)


# --- Phase 4 fixtures (§T.2) --------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolate_learning_json(tmp_path, monkeypatch):
    """Redirect the repo-root `learning.json` for **every** test (P4.5).

    Autouse rather than opt-in, because the leak this closes was found the moment the
    cycle was wired: `RealReviewService.correct_role` now writes a pattern, and the
    P1/P2/P3 tests that correct roles were suddenly teaching the shipped prompt — 12
    patterns landed in the real file on the first full run. Any future test that
    corrects a role would reintroduce it, so the guard belongs here and not in each
    test's setup. The same class of bug as the `dev/review_state/` leak the 2026-07-27
    review found.
    """

    import core.learning
    import review

    monkeypatch.setattr(review, "LEARNING_PATH", tmp_path / "learning.json")
    # Both halves, since P6: `review.LEARNING_PATH` is where a correction is *written*,
    # `core.learning.PATTERNS_PATH` is where Agent 2 *reads* its few-shots at startup.
    # Redirecting only the writer would leave `agents_for_mode` injecting the shipped
    # file's patterns into every prompt under test — the read side of the same leak.
    monkeypatch.setattr(core.learning, "PATTERNS_PATH", tmp_path / "learning.json")


@pytest.fixture(autouse=True)
def _isolate_env_file(tmp_path, monkeypatch):
    """Point `.env` loading at a path that does not exist, for **every** test.

    Autouse for the same reason `_isolate_learning_json` is: the moment a real `.env`
    exists in the repo root, any test that builds a client starts reading Gabriel's
    actual key — `test_build_client_refuses_without_a_key` would fail on his machine
    and pass in CI, the worst possible failure mode. Third time this repo has met this
    bug class (`dev/review_state/` 2026-07-27, `learning.json` 2026-07-28), so the
    guard goes here rather than in each test's setup.

    Verified load-bearing: with a real `.env` on disk and this fixture disabled, two
    tests fail. It only works because `load_env_file` resolves its default at call
    time — written with `path: Path = ENV_FILE`, this `setattr` would be inert.

    It patches **`ai.clients`**, the module that actually reads the global, and not the
    `ai.agent` front door: `ai/agent.py` deliberately does not re-export `ENV_FILE`, so
    redirecting a copy there would be inert for exactly the same reason.
    """

    import ai.clients

    monkeypatch.setattr(ai.clients, "ENV_FILE", tmp_path / "does-not-exist" / ".env")
    # And the environment variable itself, since P6. Blocking only the *file* left the
    # other half open, and it bit the moment `--mode live` became a real code path: a
    # `test_evaluate.py` test that expected a refusal instead built a client from a
    # stray shell variable and **sent a real HTTP request from the test suite**. A test
    # that wants a key sets one (`monkeypatch.setenv`) after this fixture has run; a
    # test that does not must not be able to reach the network by accident.
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)


class ScriptedClient:
    """A canned stand-in for the Anthropic client — the §T.2 fixture the P4 loop runs on.

    It answers `messages.create(**kwargs)` from a list of prepared responses and keeps
    every request it was handed, so a test can assert what the loop *sent* as well as
    what it did with the reply. Nothing here talks to a network; `ai.agent.Message` is
    the shared response shape, so a scripted reply and a replayed one are the same
    object type the real SDK's message duck-types as.
    """

    def __init__(self, responses):
        self._responses = list(responses)
        self.requests: list[dict] = []
        self.messages = _ScriptedMessages(self)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        if not self._responses:
            raise AssertionError(
                f"ScriptedClient ran out of responses after {len(self.requests)} call(s)"
            )
        return self._responses.pop(0)

    @property
    def call_count(self) -> int:
        return len(self.requests)


class _ScriptedMessages:
    def __init__(self, client):
        self._client = client

    def create(self, **kwargs):
        return self._client._create(**kwargs)


def tool_reply(name: str, payload: dict, *, block_id: str = "toolu_1", tokens=(100, 20)):
    """One assistant turn that calls a tool."""

    from ai.agent import Message, ToolUseBlock, Usage

    return Message(
        content=[ToolUseBlock(name=name, input=payload, id=block_id)],
        stop_reason="tool_use",
        usage=Usage(input_tokens=tokens[0], output_tokens=tokens[1]),
        model="claude-haiku-4-5",
    )


def text_reply(text: str, *, tokens=(100, 20)):
    """One assistant turn that says something instead of calling a tool."""

    from ai.agent import Message, TextBlock, Usage

    return Message(
        content=[TextBlock(text=text)],
        stop_reason="end_turn",
        usage=Usage(input_tokens=tokens[0], output_tokens=tokens[1]),
        model="claude-haiku-4-5",
    )


def sdk_reply(blocks, *, tokens=(100, 20)):
    """One assistant turn built from the **real SDK's** block classes.

    `tool_reply`/`text_reply` return `ai.agent.Message`, whose blocks are this repo's
    own dataclasses — the same classes `message_from_dict` rebuilds a recording into.
    That made every record/replay test agree by construction and hid a live-only bug
    (P6, 2026-07-29): a real `anthropic.types.TextBlock` carries a `citations` field
    and stringifies differently, so a request that put one in its message history
    hashed differently live than on replay. Any test that claims to reproduce a live
    exchange has to use these objects, not the stand-ins.

    `blocks` is a list of `("text", str)` / `("tool_use", name, payload, id)` tuples.
    """

    from anthropic.types import Message as SDKMessage
    from anthropic.types import TextBlock as SDKTextBlock
    from anthropic.types import ToolUseBlock as SDKToolUseBlock

    content = []
    for block in blocks:
        if block[0] == "text":
            content.append(SDKTextBlock(text=block[1], type="text"))
        else:
            _, name, payload, block_id = block
            content.append(
                SDKToolUseBlock(id=block_id, name=name, input=payload, type="tool_use")
            )
    return SDKMessage(
        id="msg_sdk",
        content=content,
        model="claude-haiku-4-5",
        role="assistant",
        stop_reason="tool_use" if any(b[0] == "tool_use" for b in blocks) else "end_turn",
        type="message",
        usage={"input_tokens": tokens[0], "output_tokens": tokens[1]},
    )


def valid_classification(**overrides) -> dict:
    """A B.3-valid `emit_classification` payload, for tests to break one field at a time."""

    payload = {
        "entity": "DOROTHY MAE PRESTON",
        "detected_roles": ["witness"],
        "gender": "female",
        "structure": {"first_names": 2, "surnames": 1, "married_surname": False},
        "title": "Ms.",
        "variants": ["Ms. Preston"],
        "justification": "testifies at the hearing",
        "confidence": "high",
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def scripted_client():
    """scripted_client([...responses]) -> ScriptedClient."""

    return ScriptedClient


@pytest.fixture
def fresh_registry():
    from core.registry import DocumentRegistry

    return DocumentRegistry()


@pytest.fixture
def tmp_learning(tmp_path):
    """An isolated learning.json, so a test never appends to the real one."""

    path = tmp_path / "learning.json"
    path.write_text("[]\n", encoding="utf-8")
    return path


@pytest.fixture
def misclassifying_mock_agent2():
    """misclassifying_mock_agent2(case_id, {canonical: wrong_role}) -> agent (P4.5)."""

    def build(case_id: str, wrong_roles: dict[str, str], document_tag: str | None = None):
        from ai.agent import MisclassifyingMockAgent2

        key = json.loads(
            (CASES_DIR / case_id / "answer_key.json").read_text(encoding="utf-8")
        )
        return MisclassifyingMockAgent2(key, wrong_roles, document_tag)

    return build
