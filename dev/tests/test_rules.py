"""Tests for core/rules.py (plan P2.1, Appendix A).

Test-first per CLAUDE.md: written before core/rules.py exists. All L1 (`unit`), no key.
The three sanity anchors the plan names verbatim (Appendix A, closing line) are the
first three tests; the rest close the boundary by exhaustion rather than by example,
since the ordering of PRECEDENCE *is* the policy and a silent reorder is the failure
mode that matters.
"""

import pytest

from core import rules
from core.schemas import PRECEDENCE, role_verdict


@pytest.mark.unit
def test_precedence_winner():
    assert rules.dominant_role(["accused", "lawyer"]) == "accused"


@pytest.mark.unit
def test_boundary_is_exact_at_expert_witness():
    assert rules.should_substitute("expert_witness") is False
    assert rules.should_substitute("conservator") is True


@pytest.mark.unit
def test_unknown_only_roles_return_none():
    assert rules.dominant_role(["something_weird"]) is None


@pytest.mark.unit
def test_no_roles_returns_none():
    assert rules.dominant_role([]) is None


@pytest.mark.unit
def test_unknown_roles_are_ignored_not_fatal():
    """An emitted label outside PRECEDENCE is dropped; the orchestrator escalates
    with `unknown_role` only when *nothing* known survives (B.5)."""

    assert rules.dominant_role(["something_weird", "judge"]) == "judge"


@pytest.mark.unit
def test_dominant_role_is_order_independent():
    assert rules.dominant_role(["lawyer", "minor"]) == "minor"
    assert rules.dominant_role(["minor", "lawyer"]) == "minor"


@pytest.mark.unit
def test_rules_does_not_keep_a_second_copy_of_the_list():
    """PRECEDENCE is a jurist-approvable artifact (CLAUDE.md). Two copies would let
    one drift; core/rules.py re-exports core/schemas.py's, it does not restate it."""

    assert rules.PRECEDENCE is PRECEDENCE
    assert rules.BOUNDARY == PRECEDENCE.index("expert_witness")


@pytest.mark.unit
@pytest.mark.parametrize("role", PRECEDENCE)
def test_should_substitute_agrees_with_the_answer_key_verdict(role):
    """core/rules.py and core/schemas.py must decide the boundary identically, or a
    key that validates can still be anonymized the other way round."""

    assert rules.should_substitute(role) is (role_verdict(role) == "must-anonymize")


@pytest.mark.unit
@pytest.mark.parametrize("role", PRECEDENCE[: PRECEDENCE.index("expert_witness")])
def test_every_role_above_the_boundary_is_substituted(role):
    assert rules.should_substitute(role) is True


@pytest.mark.unit
@pytest.mark.parametrize("role", PRECEDENCE[PRECEDENCE.index("expert_witness") :])
def test_every_role_below_the_boundary_is_preserved(role):
    assert rules.should_substitute(role) is False


@pytest.mark.unit
def test_should_substitute_rejects_an_unknown_role():
    """Silently answering False would preserve a party's real name. dominant_role
    returns None for an unknown label; asking the boundary about one is a bug."""

    with pytest.raises(ValueError):
        rules.should_substitute("not_a_role")
