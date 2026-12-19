"""ERC result interpretation and independent verifier dispatch regression tests."""

from unittest.mock import Mock

import pytest

from kicad_agent.agent.verifier import AgentVerifier
from kicad_agent.core.actions import Action, ActionDomain, ActionType
from kicad_agent.core.results import ActionResult, VerificationResult


def verify_erc(data, success=True):
    action = Action(action_type=ActionType.RUN_ERC, domain=ActionDomain.SCHEMATIC)
    result = ActionResult(action_id=action.action_id, success=success, data=data)
    return AgentVerifier().verify_action(action, result)


def test_kicad_erc_violation_cannot_pass_as_clean_drc():
    violation = {"type": "pin_not_connected", "severity": "error"}
    result = verify_erc({"violations_count": 1, "violations": [violation]})

    assert not result.passed
    assert result.verifier_name == "erc"
    assert result.outcome == "failed"
    assert result.violations == [violation]
    assert result.details["violations_count"] == 1


def test_complete_empty_erc_report_passes_without_drc_fields():
    result = verify_erc({"violations_count": 0, "violations": []})

    assert result.passed
    assert result.verifier_name == "erc"
    assert result.outcome == "passed"


def test_erc_warning_is_not_silently_discarded():
    violation = {"type": "power_pin_not_driven", "severity": "warning"}
    result = verify_erc({"violations_count": 1, "violations": [violation]})

    assert not result.passed
    assert result.violations == [violation]


@pytest.mark.parametrize("data", [
    {},
    {"status": "clean", "unconnected_count": 0},
    {"errors": [], "warnings": [], "stats": {"wire_segments": 1}},
    {"violations_count": 0},
    {"violations": []},
    {"violations_count": 0, "violations": None},
    {"violations_count": 0, "violations": {}},
    {"violations_count": 1, "violations": ["not a violation object"]},
    {"violations_count": -1, "violations": []},
    {"violations_count": "0", "violations": []},
    {"violations_count": 0.0, "violations": []},
    {"violations_count": False, "violations": []},
    {"violations_count": 1, "violations": []},
    {"violations_count": 0, "violations": [{"type": "pin_not_connected"}]},
])
def test_missing_or_invalid_erc_evidence_is_not_verifiable(data):
    result = verify_erc(data)

    assert not result.passed
    assert result.verifier_name == "erc"
    assert result.outcome == "not_verifiable"
    assert result.details == data


def test_failed_check_execution_still_fails_before_dispatch():
    result = verify_erc({"violations_count": 0, "violations": []}, success=False)

    assert not result.passed
    assert result.verifier_name == "agent_verifier"


def test_erc_verifier_itself_rejects_failed_execution():
    action = Action(action_type=ActionType.RUN_ERC, domain=ActionDomain.SCHEMATIC)
    result = ActionResult(action_id=action.action_id, success=False)
    verified = AgentVerifier().verifiers["erc"].verify(action, result)

    assert not verified.passed
    assert verified.verifier_name == "erc"
    assert "execution failed" in verified.message


@pytest.mark.parametrize("action_type,domain,verifier_name", [
    (ActionType.RUN_ERC, ActionDomain.SCHEMATIC, "erc"),
    (ActionType.RUN_DRC, ActionDomain.PCB, "drc"),
    (ActionType.ADD_WIRE, ActionDomain.SCHEMATIC, "schematic_connectivity"),
    (ActionType.ADD_BUS, ActionDomain.SCHEMATIC, "schematic_connectivity"),
    (ActionType.ADD_JUNCTION, ActionDomain.SCHEMATIC, "schematic_connectivity"),
    (ActionType.ADD_LABEL, ActionDomain.SCHEMATIC, "schematic_connectivity"),
    (ActionType.CHECK_CONNECTIVITY, ActionDomain.SCHEMATIC, "schematic_connectivity"),
    (ActionType.VERIFY_CONNECTIVITY, ActionDomain.SCHEMATIC, "schematic_connectivity"),
    (ActionType.ADD_SYMBOL, ActionDomain.SCHEMATIC, "placement"),
    (ActionType.ADD_FOOTPRINT, ActionDomain.PCB, "placement"),
    (ActionType.ADD_TRACK, ActionDomain.PCB, "routing"),
    (ActionType.CHECK_CONNECTIVITY, ActionDomain.PCB, "connectivity"),
    (ActionType.CREATE_BOARD_OUTLINE, ActionDomain.PCB, "geometry"),
    (ActionType.SAVE_DOCUMENT, ActionDomain.SCHEMATIC, "structural"),
])
def test_action_dispatches_only_to_its_own_verifier(action_type, domain, verifier_name):
    coordinator = AgentVerifier()
    selected = VerificationResult(verifier_name, True)
    spies = {
        name: Mock(return_value=selected)
        for name in set(coordinator.verifiers) | {"erc"}
    }
    coordinator.verifiers = {
        name: Mock(verify=spy) for name, spy in spies.items()
    }
    action = Action(action_type=action_type, domain=domain)
    result = ActionResult(action_id=action.action_id, success=True)
    expected = {"state": {}}

    assert coordinator.verify_action(action, result, expected) is selected
    spies[verifier_name].assert_called_once_with(action, result, expected=expected)
    for name, spy in spies.items():
        if name != verifier_name:
            spy.assert_not_called()


def test_mutation_still_requires_post_action_observation():
    action = Action(action_type=ActionType.ADD_WIRE, domain=ActionDomain.SCHEMATIC)
    result = ActionResult(action_id=action.action_id, success=True)

    verified = AgentVerifier().verify_action(action, result)

    assert not verified.passed
    assert verified.outcome == "not_verifiable"
