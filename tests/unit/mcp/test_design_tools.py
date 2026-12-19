"""Hardware-independent checks for the reviewed electrical profiles and generator."""
import pytest

from kicad_agent.mcp.design_tools import NAMES
from kicad_agent.mcp.server import all_tool_definitions
from kicad_agent.mcp.session import MCPSession
from kicad_agent.pcb.regulator import build, design
from kicad_agent.schematic.component_data import compatibility, reference


def test_design_catalog():
    names = [t["name"] for t in all_tool_definitions()]
    assert len(NAMES) == 5
    assert all(names.count(t) == 1 for t in NAMES)
    assert MCPSession().dispatch("find_reference_circuit", {"part":"lm7805"})["data"]["figure"] == 18


@pytest.mark.parametrize("part,vin,vout", [("LM7805",9,5),("LM7812",16,12),("LM7815",18,15)])
def test_regulator_plan(part,vin,vout):
    plan = design(vin,50,part)
    assert plan["reference"]["nominal_v"] == vout
    assert plan["parts"]["U1"]["value"] == part
    assert plan["nominal_load_loss_w"] == pytest.approx((vin-vout)*0.05)
    assert sum(map(len,plan["nets"].values())) == 11


@pytest.mark.parametrize("volts,ma", [(5,50),(9,4),(13,90),(10,101),(float("nan"),50)])
def test_unsupported_operating_point(volts, ma):
    with pytest.raises(ValueError):
        design(volts,ma)


def test_unknown_part():
    with pytest.raises(ValueError):
        reference("LM7805-different-package")


def test_output_not_overwritten(tmp_path):
    with pytest.raises(FileExistsError):
        build(tmp_path)


def test_range_and_load():
    check = compatibility([4.75,5.25],[3,3.6],50,80,"dc","dc")
    assert check["result"] == "incompatible"
    assert not check["checks"]["voltage"] and not check["checks"]["current"]


def test_protocol_and_logic():
    params = ([3,3.6],[2.9,3.7],100,50)
    assert compatibility(*params,"spi","i2c")["result"] == "incompatible"
    assert compatibility(*params,"gpio","gpio")["result"] == "review"
    logic = dict(vol_max=0.4,voh_min=2.1,vil_max=0.8,vih_min=2.4)
    assert not compatibility(*params,"gpio","gpio",logic)["checks"]["high"]


def test_invalid_ranges():
    with pytest.raises(ValueError):
        compatibility([5,4],[2.9,3.7],100,50,"dc","dc")


def test_derived_library_part_uses_own_voltage_fields():
    from kicad_agent.backends.sexpr import find_symbol_in_lib, parse_sexp
    from kicad_agent.schematic.sexpr_summary import property_value, children_of
    lib = parse_sexp('''(kicad_symbol_lib
      (symbol "Base" (property "Value" "5V") (property "Footprint" "Package:TO220")
       (symbol "Base_1_1" (pin power_in line (at 0 0 0) (number "1"))))
      (symbol "Variant" (extends "Base") (property "Value" "12V")
       (property "Description" "12 volt regulator")))''')
    part = find_symbol_in_lib(lib, "Variant")
    assert property_value(part,"Value") == "12V"
    assert property_value(part,"Footprint") == "Package:TO220"
    assert property_value(part,"Description") == "12 volt regulator"
    assert children_of(part,"symbol")
    assert property_value(find_symbol_in_lib(lib,"Base"),"Value") == "5V"
