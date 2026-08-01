"""Tests for `.env` loading (`ai/clients.load_env_file`), added 2026-07-29.

Written before the implementation, per CLAUDE.md's test-first rule. All L1 (`unit`).

**No new dependency.** `python-dotenv` would do this, but the plan's stack pins (§1)
list `flask`, `anthropic` and `pytest`, and this repo already has a precedent for
choosing a hand-written reader over an unpinned library — `core/schemas.py` validates
the Appendix B contracts in plain Python rather than adding `jsonschema`, and says so
in its docstring. Twenty lines here buys the same ergonomics with no supply-chain
surface, and the parsing rules are pinned below rather than assumed.

The one rule worth stating twice: **a real environment variable always wins over the
file.** Exporting a key for one command in order to test something is a deliberate
act, and a `.env` that silently overrode it would be a debugging trap.
"""

import pytest

# `ENV_FILE`/`load_env_file` come from `ai.clients`, never from the `ai.agent` front
# door, which deliberately does not re-export them: `load_env_file` reads `ENV_FILE` as
# `ai.clients`'s own global at call time, so redirecting a re-exported copy would be a
# silent no-op — and this file's last two tests are what prove the redirect bites.
from ai.clients import ENV_FILE, MissingCredentials, build_client, load_env_file
from ai.config import REPO_ROOT


def write_env(tmp_path, body: str):
    path = tmp_path / ".env"
    path.write_text(body, encoding="utf-8")
    return path


# --- Parsing ------------------------------------------------------------------------


@pytest.mark.unit
def test_reads_a_simple_assignment(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    load_env_file(write_env(tmp_path, "OPENROUTER_API_KEY=sk-or-v1-abc\n"))

    import os

    assert os.environ["OPENROUTER_API_KEY"] == "sk-or-v1-abc"


@pytest.mark.unit
def test_a_real_environment_variable_wins(tmp_path, monkeypatch):
    """The file fills gaps; it never overrides. `OPENROUTER_API_KEY=... python ...`
    for one command has to keep working even with a `.env` on disk."""

    monkeypatch.setenv("OPENROUTER_API_KEY", "from-the-shell")
    loaded = load_env_file(write_env(tmp_path, "OPENROUTER_API_KEY=from-the-file\n"))

    import os

    assert os.environ["OPENROUTER_API_KEY"] == "from-the-shell"
    assert "OPENROUTER_API_KEY" not in loaded, "it should report what it actually set"


@pytest.mark.unit
def test_comments_blank_lines_and_whitespace_are_ignored(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OTHER", raising=False)
    load_env_file(
        write_env(
            tmp_path,
            "# the key OpenRouter issued\n"
            "\n"
            "   \n"
            "  OPENROUTER_API_KEY = sk-or-v1-spaced  \n"
            "OTHER=2\n",
        )
    )

    import os

    assert os.environ["OPENROUTER_API_KEY"] == "sk-or-v1-spaced"
    assert os.environ["OTHER"] == "2"


@pytest.mark.unit
@pytest.mark.parametrize(
    "line, expected",
    [
        ('OPENROUTER_API_KEY="sk-or-v1-dq"', "sk-or-v1-dq"),
        ("OPENROUTER_API_KEY='sk-or-v1-sq'", "sk-or-v1-sq"),
        ("export OPENROUTER_API_KEY=sk-or-v1-exported", "sk-or-v1-exported"),
        ("OPENROUTER_API_KEY=sk-or-v1-with=equals", "sk-or-v1-with=equals"),
    ],
)
def test_tolerates_the_shapes_people_actually_paste(tmp_path, monkeypatch, line, expected):
    """Quotes, a copied `export` prefix, and `=` inside the value — all things that
    turn up when a key is pasted from a docs page or a shell snippet."""

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    load_env_file(write_env(tmp_path, line + "\n"))

    import os

    assert os.environ["OPENROUTER_API_KEY"] == expected


@pytest.mark.unit
def test_a_malformed_line_is_skipped_not_raised(tmp_path, monkeypatch):
    """A stray line must not take down a live run — the file is a convenience, and
    the named `MissingCredentials` error is a better failure than a parse error."""

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    load_env_file(write_env(tmp_path, "this line has no equals sign\nOPENROUTER_API_KEY=ok\n"))

    import os

    assert os.environ["OPENROUTER_API_KEY"] == "ok"


@pytest.mark.unit
def test_a_missing_file_is_a_no_op(tmp_path):
    assert load_env_file(tmp_path / "nope" / ".env") == {}


# --- Wiring -------------------------------------------------------------------------


@pytest.mark.unit
def test_build_client_picks_the_key_up_from_the_file(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("ai.clients.ENV_FILE", write_env(tmp_path, "OPENROUTER_API_KEY=sk-or-v1-f\n"))

    assert build_client().auth_headers == {"Authorization": "Bearer sk-or-v1-f"}


@pytest.mark.unit
def test_build_client_still_refuses_when_the_file_has_no_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("ai.clients.ENV_FILE", write_env(tmp_path, "SOMETHING_ELSE=1\n"))

    with pytest.raises(MissingCredentials) as excinfo:
        build_client()
    assert ".env" in str(excinfo.value), "the error should name the file it looked in"


# --- The guards that keep the key out of the repo ------------------------------------


@pytest.mark.unit
def test_the_default_env_file_is_the_repo_root_one():
    """The other half of the autouse isolation fixture: it is only meaningful if the
    real default is the file it is redirecting away from."""

    assert ENV_FILE == REPO_ROOT / ".env"


@pytest.mark.unit
def test_env_file_loading_is_isolated_under_test(request):
    """And this half proves the redirect is actually in force, so a real `.env` in
    Gabriel's checkout can never decide whether the suite passes."""

    import ai.clients

    assert ai.clients.ENV_FILE != REPO_ROOT / ".env"
    assert not ai.clients.ENV_FILE.exists()


@pytest.mark.unit
def test_dotenv_is_gitignored():
    """A key in the working tree is only safe while git refuses to stage it."""

    import subprocess

    result = subprocess.run(
        ["git", "check-ignore", ".env"], cwd=REPO_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, ".env is NOT gitignored — a pasted key could be committed"


@pytest.mark.unit
def test_the_example_file_is_committed_and_holds_no_real_key(tmp_path, monkeypatch):
    """`.env.example` documents the variable name; it must never hold a usable key.

    Checked by *parsing* it rather than grepping the text for `sk-or-v1-`: the file's
    own comments explain what a key looks like, and a substring scan flags that as a
    leak. Loading it and asserting the value is empty tests the thing that matters.
    """

    example = REPO_ROOT / ".env.example"
    assert example.exists(), "the template is what makes .env discoverable"

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    loaded = load_env_file(example)
    assert "OPENROUTER_API_KEY" in loaded, "the template must document the variable"
    assert loaded["OPENROUTER_API_KEY"] == "", "a real key is committed in .env.example"
