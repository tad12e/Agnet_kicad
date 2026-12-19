"""Tests for isolated, intent-based wire repairs."""
import pytest

from kicad_agent.agent.tools import tool_call_to_action
from kicad_agent.agent.verifier import AgentVerifier
from kicad_agent.backends.sexpr import SexprBackend, parse_sexp
from kicad_agent.schematic import wire_repair as wr


@pytest.mark.parametrize("bad", ["R1.2=R2.1", ["R1.2=R1.2"], ["R1=R2"], ["A.1=B.2", "B.2=C.1"]])
def test_invalid_intent(bad):
    with pytest.raises(ValueError):
        wr.parse_pairs(bad)


def test_routes():
    assert wr.bends((1, 2), (1, 3)) == [[]]
    assert wr.bends((1, 2), (3, 4)) == [[(3, 2)], [(1, 4)]]
    with pytest.raises(ValueError):
        wr.bends((1, 2), (1, 2))


def issue(ref, pin):
    return {"type": "pin_not_connected", "severity": "error", "sheet": "/",
            "items": [{"description": f"Symbol {ref} Pin {pin} [Passive, Line]"}]}


OPEN = [issue("R1", "2"), issue("R2", "1")]
A = '(node (ref "R1") (pin "2"))'
B = '(node (ref "R2") (pin "1"))'
BEFORE = parse_sexp(f'(export (nets (net (name "unconnected-(A)") {A}) (net (name "unconnected-(B)") {B})))')
AFTER = parse_sexp(f'(export (nets (net (name "Net-(A)") {A} {B})))')
PAIR = (("R1", "2"), ("R2", "1"))


def test_reject_named_net_and_new_warning():
    wr.check_trial(BEFORE, AFTER, OPEN, [], PAIR)
    with pytest.raises(ValueError, match="label"):
        wr.check_trial(BEFORE, parse_sexp(f'(export (nets (net (name "+5V") {A} {B})))'), OPEN, [], PAIR)
    with pytest.raises(ValueError, match="New ERC"):
        wr.check_trial(BEFORE, AFTER, OPEN, [dict(OPEN[0], severity="warning")], PAIR)


def test_preview_does_not_pass_source(tmp_path, monkeypatch):
    path = tmp_path / "test.kicad_sch"
    path.write_text("(kicad_sch)")
    data = {"original_issues": [], "footprint_review": {},
            "connections": [{"status": "verified"}], "remaining": []}
    monkeypatch.setattr(wr, "verify_copy", lambda *args: data)
    action = tool_call_to_action("run_erc", {"connections": ["R1.2=R2.1"]})
    result = SexprBackend(sch_filepath=str(path)).execute(action)
    assert result.success
    assert not AgentVerifier().verify_action(action, result).passed


def test_missing_source_never_created(tmp_path):
    path = tmp_path / "missing.kicad_sch"
    result = SexprBackend(sch_filepath=str(path)).execute(tool_call_to_action("run_erc", {}))
    assert not result.success and not path.exists()


@pytest.mark.parametrize("accept", [False, True])
def test_rejected_first_route_is_discarded(tmp_path, monkeypatch, accept):
    original = tmp_path / "test.kicad_sch"
    original.write_text("(kicad_sch)")
    out = tmp_path / "copy"
    monkeypatch.setattr(wr, "find_sheet", lambda root, pair: (root, [(1, 2), (3, 4)]))
    monkeypatch.setattr(wr, "export", lambda root: BEFORE if root.read_text() == "(kicad_sch)" else AFTER)
    monkeypatch.setattr(wr, "footprint_issues", lambda tree: {})
    rows = iter([OPEN, OPEN, [] if accept else OPEN])
    monkeypatch.setattr(wr, "run_check", lambda *args: {"violations": next(rows)})

    def draw(sheet, a, b, corners):
        assert sheet.read_text() == "(kicad_sch)"
        sheet.write_text(f"(kicad_sch (text {corners[0][0]}))")

    monkeypatch.setattr(wr, "route", draw)
    result = wr.verify_copy(original, ["R1.2=R2.1"], out)
    assert original.read_text() == "(kicad_sch)"
    assert bool(result["saved"]) == accept and out.exists() == accept
    if accept:
        assert (out / original.name).read_text() == "(kicad_sch (text 1))"
