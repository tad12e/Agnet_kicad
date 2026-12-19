"""External-client contract checks, independent of installed symbol libraries."""
from kicad_agent.mcp import engineering
from kicad_agent.mcp.session import MCPSession
from kicad_agent.mcp.catalog import get_capability_group
from kicad_agent.mcp.server import all_tool_definitions
from kicad_agent.backends.sexpr import parse_sexp


def test_tools_listed_once():
    names = [t["name"] for t in all_tool_definitions()]
    for name in engineering.NAMES:
        assert names.count(name) == 1
        assert name in get_capability_group("schematic-inspection").tool_names


def test_missing_document():
    session = MCPSession()
    for name in engineering.NAMES:
        result = session.dispatch(name, {})
        assert result["code"] == "NO_ACTIVE_DOCUMENT"


def test_embedded_component_and_state(tmp_path):
    path = tmp_path / "test.kicad_sch"
    path.write_text('''(kicad_sch
      (lib_symbols (symbol "Demo:Part" (property "Reference" "U")
        (property "Datasheet" "https://example.org/part.pdf")
        (symbol "Part_1_1" (pin power_in line (at -2 0 0) (name "VCC") (number "4")))))
      (symbol (lib_id "Demo:Part") (at 12 20 90) (unit 1)
        (property "Reference" "U2") (property "Footprint" "Test:SO8")))''')
    session = MCPSession()
    session.dispatch("open_schematic", {"path": str(path)})
    state = session.dispatch("get_schematic_state", {})["data"]
    assert state["component_count"] == 1
    part = session.dispatch("get_component_details", {"reference": "U2"})["data"]
    assert part["power_pins"] == ["4"]
    assert part["pins"]["4"]["y"] == 22
    assert part["footprint"] == "Test:SO8"
    assert part["datasheet_field"].endswith("/part.pdf")
    assert session.dispatch("get_component_details", {"reference": "U3"})["status"] == "error"


def test_trace_retains_peers_and_pages_results():
    tree = parse_sexp("""(export (nets
      (net (name GND) (node (ref U1) (pin 1)) (node (ref R1) (pin 2)))
      (net (name VIN) (node (ref U1) (pin 3)))))""")
    result = engineering.trace(tree, {"reference": "U1", "limit": 1})
    assert result["total"] == 2 and result["next_offset"] == 1
    assert result["nets"][0]["members"][1]["reference"] == "R1"
    assert engineering.trace(tree, {"reference": "U1", "pin": "3"})["nets"][0]["name"] == "VIN"
    assert engineering.trace(tree, {"offset": 1})["next_offset"] is None


def test_preview_never_takes_an_output_path(tmp_path, monkeypatch):
    calls = []
    def check(source, pairs):
        calls.append((source, pairs))
        return {"remaining": [], "original_issues": [], "connections": [], "saved": None}
    monkeypatch.setattr(engineering, "verify_copy", check)
    result = engineering.inspect("preview_schematic_repair", {}, tmp_path / "test.kicad_sch")
    assert calls == [(tmp_path / "test.kicad_sch", [])]
    assert result["saved"] is None and result["source_modified"] is False
