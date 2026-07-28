"""Tests for core/learning.py and the correction cycle (plan P4.5, §T.8).

The guard tested here is the one the risk table calls the worst possible failure: a
correction pattern that carries personal data would be copied into every subsequent
prompt and outlive the document it came from. So `assert_pattern_clean` is tested
adversarially — real name, bare surname, the *substitute*, and a title-cased variant
— not just on the happy path.

All L1 (`unit`), no key. Written before core/learning.py existed, per CLAUDE.md.
"""

import json

import pytest

from core.learning import (
    FEW_SHOT_SOFT_CAP,
    PatternLeak,
    assert_pattern_clean,
    few_shot_block,
    load_patterns,
    register_correction,
    registry_from_state,
)
from core.registry import DocumentRegistry

pytestmark = pytest.mark.unit


@pytest.fixture
def registry():
    registry = DocumentRegistry()
    registry.register(
        "DOROTHY MAE PRESTON",
        substitute="Eleanor Susan Winslow",
        role="witness",
        justification="testifies",
        confidence="high",
        variants=["DOROTHY PRESTON", "Ms. Preston", "Preston"],
    )
    registry.register(
        "OAKRIDGE PROPERTY MANAGEMENT",
        substitute=None,
        role="legal_entity",
        justification="captioned defendant",
        confidence="high",
        variants=["Oakridge Property Management"],
    )
    return registry


class Stub:
    """A generator that returns whatever it is told to, so the guard is what is tested."""

    def __init__(self, text):
        self.text = text
        self.seen = []

    def generate(self, paragraph, wrong_role, correct_role):
        self.seen.append((paragraph, wrong_role, correct_role))
        return self.text


# --- The pattern-clean guard (§T.8) --------------------------------------------------


def test_a_depersonalized_pattern_passes(registry):
    assert_pattern_clean(
        "A person introduced by a testimony verb in the body is a witness, not a party.",
        registry,
    )


@pytest.mark.parametrize(
    "leak",
    [
        "DOROTHY MAE PRESTON was misread as a party.",           # the canonical
        "The witness Preston was misread as a party.",           # a bare surname variant
        "Ms. Preston appears only in the body.",                 # a title-led variant
        "dorothy mae preston was misread.",                      # normalization defeats case
        "Eleanor Susan Winslow was misread as a party.",         # the *substitute*
        "Winslow appears only in the body.",                     # one token of the substitute
    ],
)
def test_a_pattern_carrying_a_name_is_refused(registry, leak):
    with pytest.raises(PatternLeak):
        assert_pattern_clean(leak, registry)


def test_the_guard_does_not_trip_on_an_honorific_alone(registry):
    """`Ms.` is a title, not personal data — a guard that rejected every honorific
    would reject nearly every useful pattern and get switched off."""

    assert_pattern_clean("A name introduced with an honorific in the caption is a party.", registry)


def test_the_guard_covers_organizations_too(registry):
    with pytest.raises(PatternLeak):
        assert_pattern_clean("OAKRIDGE PROPERTY MANAGEMENT is the defendant.", registry)


# --- register_correction (B.9) -------------------------------------------------------


def test_register_correction_writes_a_clean_pattern(tmp_learning, registry):
    generator = Stub("Re-read the sentence for the role-revealing verb.")

    pattern = register_correction(
        wrong_role="plaintiff", correct_role="witness",
        paragraph="Ms. Preston testified at the hearing.",
        generator=generator, registry=registry, path=tmp_learning,
    )

    assert pattern["wrong_role"] == "plaintiff"
    assert pattern["correct_role"] == "witness"
    assert pattern["pattern_id"] == "p001"
    assert set(pattern) == {"pattern_id", "wrong_role", "correct_role", "pattern_text", "created_at"}
    assert load_patterns(tmp_learning) == [pattern]


def test_register_correction_passes_only_the_paragraph_and_the_roles(tmp_learning, registry):
    """The generator never sees the real->substitute mapping (P4.5) — it cannot leak
    what it was not given."""

    generator = Stub("A structural cue, described.")

    register_correction(
        wrong_role="plaintiff", correct_role="witness", paragraph="A paragraph.",
        generator=generator, registry=registry, path=tmp_learning,
    )

    assert generator.seen == [("A paragraph.", "plaintiff", "witness")]


def test_a_leaking_pattern_is_never_written(tmp_learning, registry):
    """Generate -> check -> write. A guard that ran after the write would be a report."""

    generator = Stub("Ms. Preston was misread as a party.")

    with pytest.raises(PatternLeak):
        register_correction(
            wrong_role="plaintiff", correct_role="witness", paragraph="x",
            generator=generator, registry=registry, path=tmp_learning,
        )

    assert load_patterns(tmp_learning) == []


def test_register_correction_rejects_a_non_correction(tmp_learning, registry):
    with pytest.raises(ValueError):
        register_correction(
            wrong_role="witness", correct_role="witness", paragraph="x",
            generator=Stub("text"), registry=registry, path=tmp_learning,
        )


def test_patterns_accumulate_with_stable_ids(tmp_learning, registry):
    for index in range(3):
        register_correction(
            wrong_role="plaintiff", correct_role="witness", paragraph=f"p{index}",
            generator=Stub(f"Cue number {index}."), registry=registry, path=tmp_learning,
        )

    assert [p["pattern_id"] for p in load_patterns(tmp_learning)] == ["p001", "p002", "p003"]


def test_the_stub_generator_is_clean_by_construction(tmp_learning, registry):
    """Part I's generator quotes nothing from the document, so it cannot leak. The real
    one (P7) has to be *checked* clean — this one cannot be otherwise."""

    from ai.agent import StubPatternGenerator

    pattern = register_correction(
        wrong_role="plaintiff", correct_role="witness",
        paragraph="Ms. Preston, of Oakridge Property Management, testified.",
        generator=StubPatternGenerator(), registry=registry, path=tmp_learning,
    )

    assert "Preston" not in pattern["pattern_text"]
    assert "plaintiff" in pattern["pattern_text"] and "witness" in pattern["pattern_text"]


# --- Few-shot injection ---------------------------------------------------------------


def make_patterns(count):
    return [
        {
            "pattern_id": f"p{i:03d}", "wrong_role": "plaintiff", "correct_role": "witness",
            "pattern_text": f"Cue {i}.", "created_at": "2026-07-28T00:00:00Z",
        }
        for i in range(1, count + 1)
    ]


def test_no_patterns_means_no_block():
    assert few_shot_block([]) == ""


def test_the_block_lists_patterns_oldest_first():
    block = few_shot_block(make_patterns(3))

    assert block.index("Cue 1.") < block.index("Cue 2.") < block.index("Cue 3.")
    assert "plaintiff" in block and "witness" in block


def test_the_block_stays_within_the_soft_cap_and_warns_above_it():
    """The design's §7 cost signal: a prompt that grows without anyone noticing is the
    drift this cap exists to surface — so it warns rather than trimming silently."""

    patterns = make_patterns(FEW_SHOT_SOFT_CAP + 3)

    with pytest.warns(UserWarning, match="soft cap"):
        block = few_shot_block(patterns)

    assert block.count("Cue ") == FEW_SHOT_SOFT_CAP
    assert "Cue 18." in block  # the most recent are kept
    assert "Cue 1." not in block


def test_at_the_cap_exactly_there_is_no_warning():
    import warnings as warnings_module

    with warnings_module.catch_warnings():
        warnings_module.simplefilter("error")
        block = few_shot_block(make_patterns(FEW_SHOT_SOFT_CAP))

    assert block.count("Cue ") == FEW_SHOT_SOFT_CAP


# --- Rebuilding the registry from persisted state ------------------------------------


def test_the_correction_cycle_runs_end_to_end_through_the_service(tmp_path, tmp_learning, misclassifying_mock_agent2):
    """**P4's exit criterion.** With the misclassifying mock standing in for "the agent
    got it wrong": the wrong role reaches the review state, the clerk corrects it
    through the same `ReviewService` the UI calls, a clean pattern is persisted, and it
    is present in the assembled prompt slot on the next startup.

    No model anywhere in that sentence — which is the point of Part I.
    """

    import review
    from ai.agent import MockAgent1
    from core.pipeline import process

    case_id = "case_06_correction"
    document = (review.CASES_DIR / case_id / "document.txt").read_text(encoding="utf-8")
    key = json.loads((review.CASES_DIR / case_id / "answer_key.json").read_text(encoding="utf-8"))

    # 1. The agent misreads the witness as a party, and the document is anonymized on
    #    that reading — which is exactly the failure the clerk is there to catch.
    wrong = process(
        document, case_id=case_id,
        agent1=MockAgent1(key),
        agent2=misclassifying_mock_agent2(case_id, {"DOROTHY MAE PRESTON": "plaintiff"}),
    )
    assert next(e for e in wrong["entities"] if e["entity"] == "DOROTHY MAE PRESTON")[
        "detected_roles"
    ] == ["plaintiff"]

    service = review.RealReviewService(state_dir=tmp_path, learning_path=tmp_learning)
    service._write(case_id, wrong)

    # 2. The clerk corrects it through the service the UI calls.
    corrected = service.correct_role(case_id, "DOROTHY MAE PRESTON", "witness")
    assert next(e for e in corrected["entities"] if e["entity"] == "DOROTHY MAE PRESTON")[
        "detected_roles"
    ] == ["witness"]

    # 3. A pattern is persisted, and it is clean against this document's registry.
    patterns = load_patterns(tmp_learning)
    assert len(patterns) == 1
    assert (patterns[0]["wrong_role"], patterns[0]["correct_role"]) == ("plaintiff", "witness")
    assert_pattern_clean(patterns[0]["pattern_text"], registry_from_state(corrected))

    # 4. And it is in the prompt slot the next run assembles.
    block = few_shot_block(load_patterns(tmp_learning))
    assert patterns[0]["pattern_text"] in block


def test_a_correction_with_no_previous_role_teaches_nothing(tmp_path, tmp_learning):
    """Classifying a clerk-added entity for the first time is not a correction —
    nothing was misread, so there is no cue to learn."""

    import review

    service = review.RealReviewService(state_dir=tmp_path, learning_path=tmp_learning)
    text, offset = "Assistant District Attorney", None
    document = service.load("case_01_happy_path")["final_document"]
    offset = document.find(text)
    service.add_entity("case_01_happy_path", text, [offset])

    service.correct_role("case_01_happy_path", text, "prosecutor")

    assert load_patterns(tmp_learning) == []


def test_a_leaking_generator_does_not_break_the_clerks_correction(tmp_path, tmp_learning):
    """The correction is the operation that matters and it has already succeeded.
    Failing it because the optional learning step produced an unusable sentence would
    trade the important thing for the incidental one — but nothing is written."""

    import review

    service = review.RealReviewService(
        state_dir=tmp_path, learning_path=tmp_learning,
        pattern_generator=Stub("DOROTHY MAE PRESTON was misread."),
    )

    state = service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "family_member")

    assert next(e for e in state["entities"] if e["entity"] == "DOROTHY MAE PRESTON")[
        "detected_roles"
    ] == ["family_member"]
    assert load_patterns(tmp_learning) == []


def test_a_service_with_no_explicit_path_writes_to_the_shipped_learning_json(tmp_path):
    """The default target is the repo-root file the running app teaches — which is why
    conftest's autouse `_isolate_learning_json` redirects it for every test. Without
    that redirect a green suite would silently accumulate patterns in the file the
    demo ships with (it accumulated 12 on the first full run before the fixture
    existed). This asserts both halves: the default is `review.LEARNING_PATH`, and
    under test that path is not the real file."""

    import review

    service = review.RealReviewService(state_dir=tmp_path)

    assert service._learning_path == review.LEARNING_PATH
    assert review.LEARNING_PATH != review.REPO_ROOT / "learning.json"

    service.correct_role("case_06_correction", "DOROTHY MAE PRESTON", "family_member")

    assert len(load_patterns(review.LEARNING_PATH)) == 1
    assert load_patterns(review.REPO_ROOT / "learning.json") == []


def test_registry_from_state_carries_variants_and_substitutes():
    """The live registry does not survive the request that built it; the guard needs
    every name in *this* document before it can clear a pattern."""

    state = json.loads(
        (
            __import__("pathlib").Path(__file__).resolve().parent.parent
            / "fixtures" / "case_06_correction.json"
        ).read_text(encoding="utf-8")
    )

    registry = registry_from_state(state)

    record = registry.lookup("Ms. Preston")
    assert record is not None
    assert record.canonical == "DOROTHY MAE PRESTON"
    assert record.role == "witness"
    assert record.substitute == next(
        e["substitute"] for e in state["entities"] if e["entity"] == "DOROTHY MAE PRESTON"
    )
