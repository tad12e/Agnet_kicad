"""Unit tests for the schematic connectivity verifier."""

import pytest

from kicad_agent.core.actions import Action, ActionDomain, ActionType
from kicad_agent.core.results import ActionResult
from kicad_agent.verification.schematic_connectivity import (
    SchematicConnectivityVerifier,
)


def _text(symbols="", wires="", junctions="", labels=""):
    return f"""(kicad_sch (version 20260306) (generator "eeschema")
  (uuid "root-uuid")
  (paper "A4")
  (lib_symbols)
{symbols}
{wires}
{junctions}
{labels}
)
"""


def _action():
    return Action(
        action_type=ActionType.ADD_WIRE,
        domain=ActionDomain.SCHEMATIC,
        parameters={"start": (0, 0), "end": (5, 0)},
    )


def _result(ok=True):
    return ActionResult(action_id="a1", success=ok)


def test_passes_on_clean_text():
    verifier = SchematicConnectivityVerifier()
    text = _text(
        wires='  (wire (pts (xy 0 0) (xy 5 0) (xy 5 5) (xy 0 5) (xy 0 0)) (uuid "w1"))\n'
              '  (junction (at 5 0) (uuid "j1"))',
    )
    out = verifier.verify(_action(), _result(), expected={"schematic_text": text})
    assert out.passed
    assert out.verifier_name == "schematic_connectivity"
    assert out.outcome == "passed"
    assert out.details["verification_scope"] == "endpoint_geometry"
    assert "not ERC" in out.message


def test_fails_on_dangling_end():
    verifier = SchematicConnectivityVerifier()
    text = _text(wires='  (wire (pts (xy 0 0) (xy 5 0)) (uuid "w1"))')
    out = verifier.verify(_action(), _result(), expected={"schematic_text": text})
    assert not out.passed
    assert "lands on nothing" in out.message
    assert out.outcome == "failed"


def test_fails_without_text():
    verifier = SchematicConnectivityVerifier()
    out = verifier.verify(_action(), _result(), expected={})
    assert not out.passed
    assert out.outcome == "not_verifiable"


def test_fails_on_failed_action():
    verifier = SchematicConnectivityVerifier()
    out = verifier.verify(_action(), _result(ok=False), expected={"schematic_text": _text()})
    assert not out.passed
    assert out.outcome == "failed"


@pytest.mark.parametrize("action_type", [ActionType.ADD_WIRE, ActionType.ADD_BUS])
def test_matching_coordinate_snapshot_is_not_connectivity_evidence(action_type):
    action = _action()
    action.action_type = action_type
    expected = {"action_result": dict(action.parameters)}

    out = SchematicConnectivityVerifier().verify(action, _result(), expected)

    assert not out.passed
    assert out.outcome == "not_verifiable"
    assert "No schematic text" in out.message


def test_missing_coordinates_cannot_make_empty_snapshot_pass():
    action = Action(action_type=ActionType.ADD_WIRE, domain=ActionDomain.SCHEMATIC)
    out = SchematicConnectivityVerifier().verify(
        action, _result(), expected={"action_result": {}}
    )

    assert not out.passed
    assert out.outcome == "not_verifiable"


def test_unresolved_symbol_geometry_is_not_verifiable(monkeypatch):
    monkeypatch.setattr(
        "kicad_agent.schematic.pin_geometry.resolve_pin_tips", lambda *a, **kw: None
    )
    text = _text(
        symbols='  (symbol (lib_id "Missing:Part") (at 10 20 0) (uuid "s1")\n'
                '    (property "Reference" "U1"))'
    )

    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"schematic_text": text}
    )

    assert not out.passed
    assert out.outcome == "not_verifiable"
    assert out.details["stats"]["unresolved_libraries"] == 1
    assert out.details["warning_details"][0]["kind"] == "unresolved_library"
    assert "incomplete" in out.message.lower()


def test_known_errors_still_fail_when_some_geometry_is_unresolved(monkeypatch):
    monkeypatch.setattr(
        "kicad_agent.schematic.pin_geometry.resolve_pin_tips", lambda *a, **kw: None
    )
    text = _text(
        symbols='  (symbol (lib_id "Missing:Part") (at 10 20 0) (uuid "s1")\n'
                '    (property "Reference" "U1"))',
        wires='  (wire (pts (xy 0 0) (xy 5 0)) (uuid "w1"))',
    )

    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"schematic_text": text}
    )

    assert not out.passed
    assert out.outcome == "failed"
    assert out.details["errors"]
    assert out.details["warning_details"][0]["kind"] == "unresolved_library"


def test_unconnected_pin_warnings_remain_nonblocking_and_structured(monkeypatch):
    monkeypatch.setattr(
        "kicad_agent.schematic.pin_geometry.resolve_pin_tips",
        lambda *a, **kw: {"1": (10.0, 16.19), "2": (10.0, 23.81)},
    )
    text = _text(
        symbols='  (symbol (lib_id "Device:R") (at 10 20 0) (uuid "s1")\n'
                '    (property "Reference" "R1"))'
    )

    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"schematic_text": text}
    )

    assert out.passed
    assert out.outcome == "passed"
    assert len(out.details["warning_details"]) == 2
    warning = out.details["warning_details"][0]
    assert warning["kind"] == "unconnected_pin"
    assert warning["reference"] == "R1"
    assert warning["pin"] == "1"
    assert out.details["warnings"] == [
        warning["message"] for warning in out.details["warning_details"]
    ]
    assert "2 warnings" in out.message
    assert "not ERC" in out.message


def test_missing_junction_remains_a_failure():
    text = _text(
        wires='  (wire (pts (xy 0 0) (xy 5 0)) (uuid "w1"))\n'
              '  (wire (pts (xy 5 0) (xy 9 0)) (uuid "w2"))\n'
              '  (wire (pts (xy 5 0) (xy 5 5)) (uuid "w3"))',
        labels='  (label "A" (at 0 0) (uuid "l1"))\n'
               '  (label "B" (at 9 0) (uuid "l2"))\n'
               '  (label "C" (at 5 5) (uuid "l3"))',
    )

    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"schematic_text": text}
    )

    assert out.outcome == "failed"
    assert not out.passed
    assert out.details["errors"][0]["kind"] == "missing_junction"


def test_loads_schematic_geometry_from_state_file(tmp_path):
    path = tmp_path / "connectivity.kicad_sch"
    path.write_text(_text(), encoding="utf-8")

    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"state": {"file": str(path)}}
    )

    assert out.passed
    assert out.details["verification_scope"] == "endpoint_geometry"


def test_unreadable_document_is_not_verifiable(monkeypatch):
    verifier = SchematicConnectivityVerifier()

    def unreadable(_expected):
        raise PermissionError("Schematic access denied")

    monkeypatch.setattr(verifier, "_load_text", unreadable)
    out = verifier.verify(_action(), _result(), expected={"state": {"file": "design.kicad_sch"}})

    assert not out.passed
    assert out.outcome == "not_verifiable"
    assert "access denied" in out.details["error"]


def test_parse_error_still_fails(monkeypatch):
    def invalid_report(_text):
        raise ValueError("Invalid schematic syntax")

    monkeypatch.setattr(
        "kicad_agent.verification.schematic_connectivity.endpoint_report", invalid_report
    )
    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"schematic_text": "invalid text"}
    )

    assert not out.passed
    assert out.outcome == "failed"
    assert "Schematic parse failed" in out.message


def test_blank_file_does_not_prove_connectivity(tmp_path):
    path = tmp_path / "blank.kicad_sch"
    path.write_text("   \n", encoding="utf-8")

    out = SchematicConnectivityVerifier().verify(
        _action(), _result(), expected={"state": {"file": str(path)}}
    )

    assert not out.passed
    assert out.outcome == "not_verifiable"
