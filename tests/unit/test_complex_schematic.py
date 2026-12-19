"""Regression checks for real symbol placements and hierarchical KiCad reports."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_agent.agent.tools import tool_call_to_action
from kicad_agent.backends.sexpr import SexprBackend
from kicad_agent.schematic.pin_geometry import placed_pins, endpoint_report
from kicad_agent.verification import kicad_checks as checks


LIB = """(lib_symbols (symbol "Test:Quad"
    (symbol "Quad_0_1" (pin power_in line (at 0 5 0) (number "8")))
    (symbol "Quad_1_1" (pin input line (at -2 0 0) (number "3"))
                       (pin output line (at 2 0 0) (number "4")))
    (symbol "Quad_2_1" (pin input line (at -2 0 0) (number "5")))))"""


def test_add_and_read_rotated_symbol(tmp_path):
    path = tmp_path / "board.kicad_sch"
    path.write_text(f'(kicad_sch (uuid "root") (paper "A4") {LIB})')
    backend = SexprBackend(sch_filepath=str(path))
    added = backend.execute(tool_call_to_action("add_symbol", {
        "reference": "U1", "lib_id": "Test:Quad", "value": "Quad",
        "rotation": 90, "x": 30, "y": 40, "footprint": "Test:SO8",
    }))
    assert added.success, added.error
    read = backend.execute(tool_call_to_action("get_symbol_pins", {"reference": "U1"}))
    assert read.success, read.error
    assert added.data["pins"] == read.data["pins"] == {"8": (25, 40), "3": (30, 42), "4": (30, 38)}
    assert 'Footprint" "Test:SO8"' in path.read_text()
    assert '(pin "5" (uuid' not in path.read_text()


def test_select_unit_and_shared_pin():
    symbols = "".join(f'(symbol (lib_id "Test:Quad") (at 1 2 0) (unit {n}) '
                      f'(property "Reference" "U2"))' for n in (1, 2))
    text = f"(kicad_sch {LIB} {symbols})"
    with pytest.raises(ValueError, match="unit"):
        placed_pins(text, "U2")
    assert placed_pins(text, "U2", 2)["pins"] == {"5": (-1, 2), "8": (1, -3)}
    assert not endpoint_report(text)["errors"]


def test_child_sheet_failure(monkeypatch):
    def run(args, **kwargs):
        out = Path(args[args.index("--output") + 1])
        out.write_text(json.dumps({"sheets": [
            {"path": "/", "violations": []},
            {"path": "/power/", "violations": [{"type": "pin_not_connected"}]},
        ]}))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(checks.subprocess, "run", run)
    result = checks.run_check("root.kicad_sch", "erc")
    assert result["sheet_count"] == 2 and result["violations_count"] == 1
    assert result["violations"][0]["sheet"] == "/power/"


@pytest.mark.parametrize("kind,report", [
    ("erc", {"sheets": []}), ("erc", {"sheets": [{"violations": []}, {}]}),
    ("drc", {"violations": []}), ("drc", {"violations": [], "unconnected_items": None}),
])
def test_invalid_report_cannot_pass(kind, report):
    with pytest.raises(ValueError):
        checks.parse_report(report, kind)


def test_open_connection_blocks_clean_drc():
    report = checks.parse_report({"violations": [], "unconnected_items": [{}]}, "drc")
    assert report["status"] == "violations_found"


def test_pin_to_pin_wire_and_bad_pin_rollback(tmp_path):
    from kicad_agent.core.validator import ActionValidator

    path = tmp_path / "pair.kicad_sch"
    symbols = "".join(f'(symbol (lib_id "Test:Quad") (at {x} 10 0) (unit 1) '
                      f'(property "Reference" "U{n}"))' for n, x in [(1, 10), (2, 30)])
    path.write_text(f"(kicad_sch {LIB} {symbols})")
    backend = SexprBackend(sch_filepath=str(path))
    args = {"start": {"reference": "U1", "pin": "4"}, "end": {"reference": "U2", "pin": "3"}}
    action = tool_call_to_action("add_wire", args)
    assert not ActionValidator.validate_action(action)
    result = backend.execute(action)
    assert result.success, result.error
    assert result.data["start"] == (12, 10) and result.data["end"] == (28, 10)
    assert not endpoint_report(path.read_text())["errors"]
    original = path.read_bytes()
    args["end"] = {"reference": "U2", "pin": "99"}
    assert not backend.execute(tool_call_to_action("add_wire", args)).success
    assert path.read_bytes() == original
    args["end"] = {"reference": "U2", "unit": 0}
    assert ActionValidator.validate_action(tool_call_to_action("add_wire", args))


def test_only_outer_library_name_is_qualified(tmp_path, monkeypatch):
    from kicad_agent.schematic import pin_geometry
    from kicad_agent.backends.sexpr import parse_sexp

    monkeypatch.setitem(pin_geometry._LIB_SEXP_CACHE, "Test",
                        parse_sexp(LIB.replace("Test:Quad", "Quad")))
    path = tmp_path / "new.kicad_sch"
    backend = SexprBackend(sch_filepath=str(path))
    result = backend.execute(tool_call_to_action("add_symbol", {
        "reference": "U1", "lib_id": "Test:Quad", "x": 12, "y": 20,
    }))
    assert result.success, result.error
    text = path.read_text()
    assert '(symbol "Test:Quad"' in text and '(symbol "Quad_1_1"' in text
    assert "Test:Quad_1_1" not in text
