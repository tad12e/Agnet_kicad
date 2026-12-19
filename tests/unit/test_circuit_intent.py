"""Regression tests for circuit rules and reference-only recovery."""
import pytest

from kicad_agent.agent.planner import Planner
from kicad_agent.core.actions import ActionType
from kicad_agent.schematic import circuit_intent as intent
from kicad_agent.schematic.reference_repair import compare_nets, missing_geometry
from kicad_agent.schematic.sexpr_summary import parse_sexp
from kicad_agent.tasks import TaskClassifier


def part(ref, name):
    return {"reference": ref, "lib_id": "Device:" + name}


def test_led_uses_anode_metadata_and_is_order_independent(monkeypatch):
    monkeypatch.setattr(intent, "resolve_symbol_pins_detailed",
                        lambda *args, **kwargs: {"7": {"name": "K"}, "8": {"name": "A"}})
    parts = [part("D4", "LED"), part("R5", "R")]
    assert intent.infer_connections("led", parts) == ["R5.2=D4.8"]
    assert intent.infer_connections("led", parts[::-1]) == ["R5.2=D4.8"]


def test_rc_and_divider_roles():
    assert intent.infer_connections("rc_filter", [part("C2", "C"), part("R6", "R")]) == ["R6.2=C2.1"]
    parts = [part("R4", "R"), part("R5", "R")]
    with pytest.raises(ValueError):
        intent.infer_connections("voltage_divider", parts)
    parts[0]["role"], parts[1]["role"] = "lower", "upper"
    assert intent.infer_connections("voltage_divider", parts) == ["R5.2=R4.1"]


@pytest.mark.parametrize("parts", [[part("C1", "C"), part("R1", "R")],
                                   [part("R1", "R"), part("D1", "LED"), part("C1", "C")],
                                   [part("R?", "R"), part("D1", "LED")]])
def test_unsafe_led_inference_rejected(parts):
    with pytest.raises(ValueError):
        intent.infer_connections("led", parts)


def test_planner_never_substitutes_resistor_for_unidentified_ic():
    task = TaskClassifier().classify("build microcontroller circuit", domain="schematic")
    plan = Planner().plan_task(task)
    assert not plan.actions and "U1" in plan.metadata["needs_review"]
    task.requirements["components"][0]["lib_id"] = "Example:Controller"
    plan = Planner().plan_task(task)
    assert plan.actions[0].parameters["lib_id"] == "Example:Controller"
    assert all(a.action_type != ActionType.ADD_WIRE for a in plan.actions)
    assert plan.metadata["needs_review"]


def test_explicit_connections_override_topology():
    task = TaskClassifier().classify("build an LED circuit", domain="schematic")
    task.requirements["connections"] = ["D1.1=R1.1"]
    plan = Planner().plan_task(task)
    wire, audit = plan.actions[-2:]
    assert wire.parameters["start"] == {"reference": "D1", "pin": "1"}
    assert audit.parameters == {"connections": ["D1.1=R1.1"]}


BASE = '(kicad_sch (uuid "root") (symbol (uuid "device"))'
WIRE = '(wire (pts (xy 1 2) (xy 3 2)) (uuid "w"))'
JUNCTION = '(junction (at 1 2) (uuid "j"))'


def test_reference_recovers_wire_and_junction():
    assert missing_geometry(BASE + ")", BASE + WIRE + JUNCTION + ")") == [
        {"kind": "wire", "uuid": "w"}, {"kind": "junction", "uuid": "j"}]


@pytest.mark.parametrize("bad", [BASE.replace("device", "different") + WIRE, BASE + WIRE + WIRE,
                                 BASE + WIRE.replace("3 2", "4 2"), BASE, BASE + WIRE + "(label A)"])
def test_reference_refuses_other_differences(bad):
    with pytest.raises(ValueError):
        missing_geometry(BASE + WIRE + ")", bad + ")")


def test_reference_cannot_disconnect_pins_or_change_inventory():
    a, b = '(node (ref R1) (pin 2))', '(node (ref D1) (pin 2))'
    split = parse_sexp(f"(export (nets (net {a}) (net {b})))")
    joined = parse_sexp(f"(export (nets (net {a} {b})))")
    assert compare_nets(split, joined) == [["D1.2", "R1.2"]]
    with pytest.raises(ValueError):
        compare_nets(joined, split)
    with pytest.raises(ValueError):
        compare_nets(joined, parse_sexp(f"(export (nets (net {a})))"))
