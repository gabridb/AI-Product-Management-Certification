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
