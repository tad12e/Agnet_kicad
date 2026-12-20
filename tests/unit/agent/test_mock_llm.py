"""Unit tests verifying MockLLMProvider and multi-turn iterative reasoning."""

import os
from tests import mock_pcbnew
from kicad_agent.agent.controller import AgentController
from kicad_agent.agent.decisions import AgentDecision, DecisionType
from kicad_agent.backends.pcbnew import PcbnewBackend
from kicad_agent.backends.sexpr import SexprBackend
from kicad_agent.providers.llm import MockLLMProvider


class SchematicFixture(PcbnewBackend):
    """Give the mock PCB backend actual schematic geometry for the controller wire checks."""
    def __init__(self,folder,start,end):
        super().__init__()
        self.path = folder / "mock.kicad_sch"
        self.terminals = [start,end]
        self.segments = []
        self.write_sheet()

    def write_sheet(self):
        text = ['(kicad_sch']
        for x,y in self.terminals:
            text.append(f'(label "NET" (at {x} {y} 0))')
        for (a,b),(c,d) in self.segments:
            text.append(f'(wire (pts (xy {a} {b}) (xy {c} {d})))')
        self.path.write_text("\n".join(text+[")"]),encoding="utf8")

    def execute(self,action):
        result = super().execute(action)
        if result.success and action.action_type.value=="add_wire":
            self.segments.append((action.parameters["start"], action.parameters["end"]))
            self.write_sheet()
        return result

    def get_state(self,domain="pcb"):
        state = super().get_state(domain)
        if domain=="schematic":
            state["file"] = str(self.path)
        return state


def test_mock_llm_led_circuit_reasoning():
    """Verify multi-turn reasoning for 'Build a simple LED circuit'."""
    mock_pcbnew.ResetBoard()
    backend = PcbnewBackend()
    backend._pcbnew = mock_pcbnew
    backend._board = mock_pcbnew.GetBoard()

    agent = AgentController(backend=backend, llm_provider=MockLLMProvider())
    result = agent.run("Build a simple LED circuit", domain="schematic")

    assert result["success"]
    assert result["status"] == "completed"
    assert result["transaction_state"] == "committed"
    assert len(result["completed_actions"]) >= 2
    # Verify both D1 and R1 were placed and observed
    refs = [a["parameters"].get("reference") for a in result["completed_actions"]]
    assert "D1" in refs
    assert "R1" in refs


def test_mock_llm_5v_regulator_circuit(tmp_path):
    """Verify multi-turn engineering reasoning for 'Build a 5V regulated power supply using an LM7805'."""
    mock_pcbnew.ResetBoard()
    backend = SchematicFixture(tmp_path,(80,100),(100,100))
    backend._pcbnew = mock_pcbnew
    backend._board = mock_pcbnew.GetBoard()

    agent = AgentController(backend=backend, llm_provider=MockLLMProvider())
    result = agent.run("Build a 5V regulated power supply using an LM7805", domain="schematic")

    assert result["success"]
    assert result["status"] == "completed"
    assert result["transaction_state"] == "committed"
    # Verify LM7805 (U1), input cap (C1), output cap (C2) placed
    refs = [a["parameters"].get("reference") for a in result["completed_actions"]]
    assert "U1" in refs
    assert "C1" in refs
    assert "C2" in refs
    assert "R1" in refs and "D1" in refs
    assert len([a for a in result["completed_actions"] if a["action_type"]=="add_wire"])==1


def test_mock_llm_adaptive_error_recovery(tmp_path):
    """Verify adaptive error recovery: failing wire -> inspect pins -> corrected wire."""
    mock_pcbnew.ResetBoard()
    backend = SchematicFixture(tmp_path,(100,80),(100,100))
    backend._pcbnew = mock_pcbnew
    backend._board = mock_pcbnew.GetBoard()

    # Scripted sequence simulating an initial error on ADD_WIRE, then pin inspection, then corrected wire
    scripted_decisions = [
        # Turn 1: Add LED D1
        AgentDecision(
            decision_type=DecisionType.TOOL_CALL,
            tool_name="add_symbol",
            arguments={"reference": "D1", "value": "LED", "x": 100.0, "y": 100.0},
            reasoning_summary="Placing LED D1",
        ),
        # Turn 2: Add Resistor R1
        AgentDecision(
            decision_type=DecisionType.TOOL_CALL,
            tool_name="add_symbol",
            arguments={"reference": "R1", "value": "330R", "x": 100.0, "y": 80.0},
            reasoning_summary="Placing resistor R1",
        ),
        # Turn 3: Attempt ADD_WIRE with missing/incorrect start coord (triggers validation error)
        AgentDecision(
            decision_type=DecisionType.TOOL_CALL,
            tool_name="add_wire",
            arguments={"start": None, "end": (100.0, 100.0)},
            reasoning_summary="Attempting wire connection",
        ),
        # Turn 4: LLM observes error, inspects pin coords
        AgentDecision(
            decision_type=DecisionType.TOOL_CALL,
            tool_name="get_symbol_pins",
            arguments={"reference": "D1"},
            reasoning_summary="Inspect pins of D1 to determine exact coordinates",
        ),
        # Turn 5: LLM emits corrected ADD_WIRE with valid coords
        AgentDecision(
            decision_type=DecisionType.TOOL_CALL,
            tool_name="add_wire",
            arguments={"start": (100.0, 80.0), "end": (100.0, 100.0)},
            reasoning_summary="Connecting wire with valid coordinates",
        ),
        # Turn 6: Complete
        AgentDecision(
            decision_type=DecisionType.COMPLETE,
            reasoning_summary="Circuit corrected and verified",
            goal_status="completed",
        ),
    ]

    llm = MockLLMProvider(decisions=scripted_decisions)
    agent = AgentController(backend=backend, llm_provider=llm)
    result = agent.run("Build LED circuit with error recovery", domain="schematic")

    assert result["success"]
    assert result["status"] == "completed"
    # Verify the error occurred and was recorded in trace
    error_events = [e for e in result["trace"]["events"] if "VALIDATION_ERROR" in e["event_type"]]
    assert len(error_events) >= 1
    # Verify the corrected wire was executed
    wire_actions = [a for a in result["completed_actions"] if a["action_type"] == "add_wire"]
    assert len(wire_actions) == 1
