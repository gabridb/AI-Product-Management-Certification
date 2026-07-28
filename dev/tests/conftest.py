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

    import review

    monkeypatch.setattr(review, "LEARNING_PATH", tmp_path / "learning.json")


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
