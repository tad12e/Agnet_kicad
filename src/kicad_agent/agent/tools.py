"""Structured Read and Write Tool System for the KiCad AI Agent.

Separates Read-only inspection tools from Write modification tools, providing
clean JSON schemas for LLM tool-calling and deterministic dispatching to the Action IR.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from ..backends.base import KiCadBackend
from ..core.actions import Action, ActionDomain, ActionType
from ..core.results import ActionResult
from ..core.validator import ActionValidator
from ..core.contracts import PermissionDecision, PermissionRequest
from ..core.permissions import PermissionPolicy, TOOL_RISKS, ToolRisk


# ===========================================================================
# Tool Definition Schemas (for LLM Tool Calling)
# ===========================================================================

SCHEMATIC_READ_TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "get_schematic_state",
        "description": "Inspect summary of the active schematic (components, wires, labels, nets, unplaced items).",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_symbol_pins",
        "description": "Inspect all pin definitions, pin numbers, and pin coordinates for a symbol in the schematic.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator (e.g. 'D1', 'R1', 'U1')"},
                "unit": {"type": "integer", "minimum": 1, "description": "Select a unit for a shared reference."},
            },
            "required": ["reference"],
        },
    },
    {
        "name": "run_erc",
        "description": "Run Electrical Rules Check (ERC) on the schematic to verify pin connections, power flags, and dangling nets.",
        "input_schema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string", "enum": ["led", "voltage_divider", "rc_filter"],
                            "description": "File mode only. Preview the internal series LED anode, R1/R2 divider or RC connection for a specified two-part circuit. Use instead of connections."},
                "connections": {"type": "array", "items": {"type": "string"},
                                "description": "File mode only. Preview explicitly intended isolated pin pairs like R1.2=R2.1 on a disposable copy. Empty list adds a footprint audit. Never guesses wiring or saves changes."}
            },
        },
    },
    {
        "name": "search_symbols",
        "description": "Search the available schematic symbol libraries by name or keyword.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "verify_schematic_connectivity",
        "description": "Verify schematic wire, pin, junction, and label connectivity.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
]

_WIRE_ENDPOINT = {
    "oneOf": [
        {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
        {"type": "object", "properties": {
            "reference": {"type": "string", "minLength": 1},
            "pin": {"type": "string", "minLength": 1},
            "unit": {"type": "integer", "minimum": 1},
        }, "required": ["reference", "pin"], "additionalProperties": False},
    ]
}


SCHEMATIC_WRITE_TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "add_symbol",
        "description": "Place a schematic symbol (resistor, capacitor, LED, IC, regulator) at (x, y) coordinates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator (e.g. 'R1', 'D1', 'U1')"},
                "value": {"type": "string", "description": "Component value (e.g. '10k', 'LED', 'LM7805', '0.1uF')"},
                "lib_id": {"type": "string", "description": "Library symbol ID (e.g. 'Device:R', 'Device:LED', 'Regulator_Linear:LM7805')"},
                "x": {"type": "number", "description": "X coordinate in mm"},
                "y": {"type": "number", "description": "Y coordinate in mm"},
                "rotation": {"type": "number", "description": "Rotation in degrees (0, 90, 180, 270)"},
                "footprint": {"type": "string", "description": "Optional assigned footprint package"},
            },
            "required": ["lib_id", "reference", "x", "y"],
        },
    },
    {
        "name": "move_symbol",
        "description": "Move an existing schematic symbol to new (x, y) coordinates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator of symbol to move"},
                "x": {"type": "number", "description": "New target X coordinate in mm"},
                "y": {"type": "number", "description": "New target Y coordinate in mm"},
            },
            "required": ["reference", "x", "y"],
        },
    },
    {
        "name": "rotate_symbol",
        "description": "Rotate an existing schematic symbol by angle degrees.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator of symbol"},
                "angle": {"type": "number", "description": "Rotation angle in degrees (90, 180, 270)"},
            },
            "required": ["reference", "angle"],
        },
    },
    {
        "name": "delete_symbol",
        "description": "Delete a symbol from the schematic.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator of symbol to remove"},
            },
            "required": ["reference"],
        },
    },
    {
        "name": "add_wire",
        "description": "Draw one straight wire between [x,y] points in mm. File mode also accepts {reference, pin, unit?} endpoints. Use explicit bends for obstacles.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start": _WIRE_ENDPOINT,
                "end": _WIRE_ENDPOINT,
                "net_name": {"type": "string", "description": "Optional net name label"},
            },
            "required": ["start", "end"],
        },
    },
    {
        "name": "add_junction",
        "description": "Add an electrical junction dot at (x, y) coordinate where wires intersect.",
        "input_schema": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "X coordinate in mm"},
                "y": {"type": "number", "description": "Y coordinate in mm"},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "add_label",
        "description": "Attach a net label (e.g. 'VCC', 'RESET', 'SPI_SCK') to a wire or pin at (x, y).",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Label text / net name"},
                "x": {"type": "number", "description": "X coordinate in mm"},
                "y": {"type": "number", "description": "Y coordinate in mm"},
            },
            "required": ["text", "x", "y"],
        },
    },
    {
        "name": "add_bus",
        "description": "Add a schematic bus between two coordinates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "array", "items": {"type": "number"}},
                "end": {"type": "array", "items": {"type": "number"}},
            },
            "required": ["start", "end"],
        },
    },
]

PCB_READ_TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "get_board_info",
        "description": "Inspect summary of the current PCB board (dimensions, layer stack, component counts, filename).",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "list_footprints",
        "description": "List all component footprints on the PCB with their references, values, positions, and layers.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "find_footprint",
        "description": "Find a specific footprint on the board by reference designator (e.g. 'R1', 'U1').",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator (e.g. 'R1')"},
            },
            "required": ["reference"],
        },
    },
    {
        "name": "get_nets",
        "description": "Get all electrical net names defined on the board.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_unconnected_items",
        "description": "Get count and list of unconnected pads or unrouted ratsnest lines.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_board_outline",
        "description": "Get the board outline dimensions, bounding box, and Edge.Cuts geometry.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "run_drc",
        "description": "Run KiCad PCB Design Rule Check (DRC) to find clearance, unrouted, and constraint violations.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "check_connectivity",
        "description": "Check electrical connectivity between components, nets, or specific pins.",
        "input_schema": {
            "type": "object",
            "properties": {
                "net": {"type": "string", "description": "Optional net name to check"},
            },
        },
    },
]

PCB_WRITE_TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "create_board",
        "description": "Create a new blank in-memory PCB board.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "load_board",
        "description": "Load an existing .kicad_pcb file into the workspace.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filepath": {"type": "string", "description": "Absolute or relative path to .kicad_pcb file"},
            },
            "required": ["filepath"],
        },
    },
    {
        "name": "save_board",
        "description": "Save the current PCB board state to a .kicad_pcb file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filepath": {"type": "string", "description": "Path to save .kicad_pcb file (optional if loaded)"},
            },
        },
    },
    {
        "name": "add_footprint",
        "description": "Place a new footprint on the PCB board at specified coordinates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator (e.g. 'R1', 'C1', 'LED1')"},
                "x": {"type": "number", "description": "X position in millimeters (mm)"},
                "y": {"type": "number", "description": "Y position in millimeters (mm)"},
                "value": {"type": "string", "description": "Component value (e.g. '10k', '100nF')"},
                "component_type": {"type": "string", "description": "Type: resistor, capacitor, led, inductor, diode, ic"},
                "footprint_lib": {"type": "string", "description": "Optional KiCad footprint library (e.g. 'Resistor_SMD.pretty')"},
                "footprint_name": {"type": "string", "description": "Optional footprint model name (e.g. 'R_0402_1005Metric')"},
                "rotation": {"type": "number", "description": "Rotation in degrees (0, 90, 180, 270)"},
            },
            "required": ["reference", "x", "y"],
        },
    },
    {
        "name": "move_footprint",
        "description": "Move an existing footprint on the PCB to new (X, Y) coordinates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator of footprint to move"},
                "x": {"type": "number", "description": "New target X coordinate in mm"},
                "y": {"type": "number", "description": "New target Y coordinate in mm"},
                "rotation": {"type": "number", "description": "Optional new rotation angle"},
            },
            "required": ["reference", "x", "y"],
        },
    },
    {
        "name": "rotate_footprint",
        "description": "Rotate an existing footprint by a specified angle in degrees.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator of footprint"},
                "angle": {"type": "number", "description": "Rotation angle in degrees (e.g. 90, 180)"},
            },
            "required": ["reference", "angle"],
        },
    },
    {
        "name": "remove_footprint",
        "description": "Delete a footprint from the PCB board.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Reference designator of footprint to remove"},
            },
            "required": ["reference"],
        },
    },
    {
        "name": "add_track",
        "description": "Route a copper track segment between two coordinates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "array", "items": {"type": "number"}, "description": "[x, y] start coordinates in mm"},
                "end": {"type": "array", "items": {"type": "number"}, "description": "[x, y] end coordinates in mm"},
                "width_mm": {"type": "number", "description": "Track width in mm (default 0.25mm)"},
                "layer": {"type": "string", "description": "Copper layer (e.g. 'F.Cu' or 'B.Cu')"},
                "net": {"type": "integer", "description": "Net code (optional)"},
            },
            "required": ["start", "end"],
        },
    },
    {
        "name": "add_via",
        "description": "Place a via connecting top and bottom copper layers.",
        "input_schema": {
            "type": "object",
            "properties": {
                "at": {"type": "array", "items": {"type": "number"}, "description": "[x, y] position in mm"},
                "size_mm": {"type": "number", "description": "Via outer diameter (default 0.8mm)"},
                "drill_mm": {"type": "number", "description": "Via drill hole diameter (default 0.4mm)"},
                "net": {"type": "integer", "description": "Net code (optional)"},
            },
            "required": ["at"],
        },
    },
    {
        "name": "create_zone",
        "description": "Create a copper polygon zone/pour (e.g. ground plane).",
        "input_schema": {
            "type": "object",
            "properties": {
                "polygon": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "number"}},
                    "description": "List of [x, y] vertex coordinates in mm",
                },
                "net_name": {"type": "string", "description": "Net name (e.g. 'GND')"},
                "layer": {"type": "string", "description": "Layer (default 'F.Cu')"},
            },
            "required": ["polygon", "net_name"],
        },
    },
    {
        "name": "create_board_outline",
        "description": "Create or update the PCB boundary outline on Edge.Cuts layer.",
        "input_schema": {
            "type": "object",
            "properties": {
                "width": {"type": "number", "description": "Board width in mm"},
                "height": {"type": "number", "description": "Board height in mm"},
                "x": {"type": "number", "description": "Origin X in mm (default 0)"},
                "y": {"type": "number", "description": "Origin Y in mm (default 0)"},
            },
            "required": ["width", "height"],
        },
    },
]

READ_TOOLS_SCHEMA = PCB_READ_TOOLS_SCHEMA + SCHEMATIC_READ_TOOLS_SCHEMA
WRITE_TOOLS_SCHEMA = PCB_WRITE_TOOLS_SCHEMA + SCHEMATIC_WRITE_TOOLS_SCHEMA
ALL_TOOLS_SCHEMA = READ_TOOLS_SCHEMA + WRITE_TOOLS_SCHEMA

# Backward-compatible names used by the MCP session layer.
SCHEMATIC_READ_SCHEMA = SCHEMATIC_READ_TOOLS_SCHEMA
SCHEMATIC_WRITE_SCHEMA = SCHEMATIC_WRITE_TOOLS_SCHEMA


# ===========================================================================
# Tool-to-Action Converter
# ===========================================================================

def tool_call_to_action(tool_name: str, arguments: Dict[str, Any], domain: str = "pcb") -> Action:
    """Translate an LLM tool call directly into a structured Action IR object."""
    args = dict(arguments)
    d = ActionDomain.SCHEMATIC if domain == "schematic" else ActionDomain.PCB

    # Inspection
    if tool_name in ("get_board_info", "get_board_state"):
        return Action(action_type=ActionType.GET_BOARD_STATE, domain=ActionDomain.PCB, parameters=args, description="Inspect board state")
    elif tool_name == "get_schematic_state":
        return Action(action_type=ActionType.GET_SCHEMATIC_STATE, domain=ActionDomain.SCHEMATIC, parameters=args, description="Inspect schematic state")
    elif tool_name == "search_symbols":
        return Action(action_type=ActionType.SEARCH_SYMBOLS, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Search symbols matching {args.get('query', '')}")
    elif tool_name == "verify_schematic_connectivity":
        return Action(action_type=ActionType.VERIFY_CONNECTIVITY, domain=ActionDomain.SCHEMATIC, parameters=args, description="Verify schematic connectivity")
    elif tool_name == "get_symbol_pins":
        return Action(action_type=ActionType.GET_SYMBOL_PINS, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Inspect pins of {args.get('reference', '')}")
    elif tool_name == "get_nets":
        return Action(action_type=ActionType.GET_NETS, domain=d, parameters=args, description="Inspect netlist")
    elif tool_name == "run_erc":
        return Action(action_type=ActionType.RUN_ERC, domain=ActionDomain.SCHEMATIC, parameters=args, description="Run ERC")
    elif tool_name == "run_drc":
        return Action(action_type=ActionType.RUN_DRC, domain=ActionDomain.PCB, parameters=args, description="Run DRC")
    elif tool_name == "check_connectivity":
        return Action(action_type=ActionType.CHECK_CONNECTIVITY, domain=d, parameters=args, description="Check connectivity")

    # Schematic Tools
    elif tool_name == "add_symbol":
        return Action(action_type=ActionType.ADD_SYMBOL, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Add symbol {args.get('reference', '')} ({args.get('value', '')})")
    elif tool_name == "move_symbol":
        return Action(action_type=ActionType.MOVE_SYMBOL, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Move symbol {args.get('reference', '')} to ({args.get('x')}, {args.get('y')})")
    elif tool_name == "rotate_symbol":
        return Action(action_type=ActionType.ROTATE_SYMBOL, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Rotate symbol {args.get('reference', '')}")
    elif tool_name in ("delete_symbol", "remove_symbol"):
        return Action(action_type=ActionType.DELETE_SYMBOL, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Delete symbol {args.get('reference', '')}")
    elif tool_name == "add_wire":
        return Action(action_type=ActionType.ADD_WIRE, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Add wire from {args.get('start')} to {args.get('end')}")
    elif tool_name == "add_junction":
        return Action(action_type=ActionType.ADD_JUNCTION, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Add junction at ({args.get('x')}, {args.get('y')})")
    elif tool_name == "add_label":
        return Action(action_type=ActionType.ADD_LABEL, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Add label {args.get('text', '')}")
    elif tool_name == "add_bus":
        return Action(action_type=ActionType.ADD_BUS, domain=ActionDomain.SCHEMATIC, parameters=args, description="Add schematic bus")
    elif tool_name == "add_power":
        return Action(action_type=ActionType.ADD_POWER, domain=ActionDomain.SCHEMATIC, parameters=args, description=f"Add power {args.get('symbol', '')}")

    # PCB Tools
    elif tool_name == "add_footprint":
        return Action(action_type=ActionType.ADD_FOOTPRINT, domain=ActionDomain.PCB, parameters=args, description=f"Add footprint {args.get('reference', '')}")
    elif tool_name == "move_footprint":
        return Action(action_type=ActionType.MOVE_FOOTPRINT, domain=ActionDomain.PCB, parameters=args, description=f"Move footprint {args.get('reference', '')}")
    elif tool_name == "rotate_footprint":
        return Action(action_type=ActionType.ROTATE_FOOTPRINT, domain=ActionDomain.PCB, parameters=args, description=f"Rotate footprint {args.get('reference', '')}")
    elif tool_name in ("remove_footprint", "delete_footprint"):
        return Action(action_type=ActionType.REMOVE_FOOTPRINT, domain=ActionDomain.PCB, parameters=args, description=f"Remove footprint {args.get('reference', '')}")
    elif tool_name == "add_track":
        return Action(action_type=ActionType.ADD_TRACK, domain=ActionDomain.PCB, parameters=args, description=f"Add track from {args.get('start')} to {args.get('end')}")
    elif tool_name == "add_via":
        return Action(action_type=ActionType.ADD_VIA, domain=ActionDomain.PCB, parameters=args, description=f"Add via at {args.get('at')}")
    elif tool_name == "create_zone":
        return Action(action_type=ActionType.CREATE_ZONE, domain=ActionDomain.PCB, parameters=args, description=f"Create zone {args.get('net_name')}")
    elif tool_name == "create_board_outline":
        return Action(action_type=ActionType.CREATE_BOARD_OUTLINE, domain=ActionDomain.PCB, parameters=args, description=f"Create outline {args.get('width')}x{args.get('height')}")
    elif tool_name == "create_board":
        return Action(action_type=ActionType.CREATE_BOARD, domain=ActionDomain.PCB, parameters=args, description="Create new PCB")
    elif tool_name == "load_board":
        return Action(action_type=ActionType.LOAD_BOARD, domain=ActionDomain.PCB, parameters=args, description="Load PCB file")
    elif tool_name == "save_board":
        return Action(action_type=ActionType.SAVE_BOARD, domain=ActionDomain.PCB, parameters=args, description="Save PCB file")

    # Keep the return type stable for callers, but mark unknown tools so the
    # runtime validator emits a diagnostic instead of executing GET_STATE.
    args["_unknown_tool"] = tool_name
    return Action(action_type=ActionType.GET_STATE, domain=d, parameters=args, description=f"Unknown tool {tool_name}")


# ===========================================================================
# Tool Dispatcher
# ===========================================================================

class ToolRegistry:
    """Dispatches tool calls directly to KiCad backend and returns structured outputs."""

    def __init__(self, backend: KiCadBackend, permission_policy: Optional[PermissionPolicy] = None):
        self.backend = backend
        self.permission_policy = permission_policy or PermissionPolicy()

    def get_available_tools(self, domain: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return all JSON tool schemas for LLM registration."""
        if domain == "schematic":
            return SCHEMATIC_READ_TOOLS_SCHEMA + SCHEMATIC_WRITE_TOOLS_SCHEMA
        elif domain == "pcb":
            return PCB_READ_TOOLS_SCHEMA + PCB_WRITE_TOOLS_SCHEMA
        return ALL_TOOLS_SCHEMA

    def execute_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        domain: str = "pcb",
        approval: Optional[PermissionDecision] = None,
    ) -> Dict[str, Any]:
        """Execute a named tool against the backend with policy enforcement."""
        act = tool_call_to_action(tool_name, arguments, domain=domain)
        diagnostics = ActionValidator.validate_action(
            act, current_state=self.backend.get_state(act.domain.value)
        )
        if diagnostics:
            return {
                "status": "error",
                "code": "ACTION_VALIDATION_FAILED",
                "diagnostics": [error.to_dict() for error in diagnostics],
            }
        risk = TOOL_RISKS.get(tool_name, ToolRisk.LOW)
        decision = self.permission_policy.decide(risk)
        if decision is PermissionDecision.ASK and approval not in (PermissionDecision.ALLOW, PermissionDecision.DENY):
            return {
                "status": "approval_required",
                "code": "APPROVAL_REQUIRED",
                "tool": tool_name,
                "approval_request": PermissionRequest(action=act, reason=f"Approve {tool_name}?", risk=risk.value).to_dict(),
            }
        if decision is PermissionDecision.DENY or approval is PermissionDecision.DENY:
            return {
                "status": "error",
                "code": "PERMISSION_DENIED",
                "message": "Action was denied by the permission policy.",
            }
        res = self.backend.execute(act)
        if not res.success:
            return {
                "status": "error",
                "error": str(res.error) if res.error else "Execution failed",
                "observation": f"Tool '{tool_name}' failed: {res.error}",
            }
        obs = f"Successfully executed '{tool_name}'"
        if tool_name == "add_symbol":
            ref, val = arguments.get("reference", ""), arguments.get("value", "")
            x, y = arguments.get("x"), arguments.get("y")
            pins = res.data.get("pins")
            obs = f"Symbol {ref} ({val}) added at ({x}, {y}). "
            obs += f"Pin positions (mm): {pins}" if pins else "Pin locations unresolved. Check get_symbol_pins before wiring."
        elif tool_name == "add_wire":
            obs = f"Wire routed from {arguments.get('start')} to {arguments.get('end')}."
        elif tool_name == "get_symbol_pins":
            pins_data = res.data.get("pins", {}) if (res and res.data) else {}
            pins_str = ", ".join(f"Pin {p} at {pos}" for p, pos in pins_data.items())
            obs = f"Symbol {arguments.get('reference', '')} pins: {pins_str}"
        elif tool_name == "add_junction":
            obs = f"Junction added at ({arguments.get('x')}, {arguments.get('y')})."
        elif tool_name in ("delete_symbol", "remove_symbol"):
            obs = f"Symbol {arguments.get('reference', '')} removed from schematic."
        elif tool_name == "verify_schematic_connectivity":
            obs = f"Endpoint geometry only: {res.data}"
        elif tool_name == "add_footprint":
            obs = f"Footprint {arguments.get('reference', '')} placed at ({arguments.get('x')}, {arguments.get('y')}) mm."
        elif tool_name == "create_board_outline":
            obs = f"Board outline created: {arguments.get('width')}x{arguments.get('height')} mm on Edge.Cuts."
        elif tool_name in ("get_board_info", "get_board_state"):
            obs = f"Board state: {res.data.get('component_count', 0)} footprints."
        elif tool_name == "run_drc":
            vc = res.data.get('violations_count', 'unknown')
            uc = res.data.get('unconnected_count', 'unknown')
            obs = f"DRC check completed: {vc} violations, {uc} unconnected items."
        elif tool_name == "run_erc":
            vc = res.data.get('violations_count', 'unknown')
            obs = f"ERC violations: {vc}. {res.data.get('violations', [])}"
            if "repair_preview" in res.data:
                obs += f" Unsaved repair preview: {res.data['repair_preview']['connections']}"
        return {"status": "success", "data": res.data, "observation": obs}

    def execute_action(
        self,
        action: Action,
        approval: Optional[PermissionDecision] = None,
    ) -> Dict[str, Any]:
        """Execute a previously approved action without re-translating it."""
        diagnostics = ActionValidator.validate_action(
            action, current_state=self.backend.get_state(action.domain.value)
        )
        if diagnostics:
            return {
                "status": "error",
                "code": "ACTION_VALIDATION_FAILED",
                "diagnostics": [error.to_dict() for error in diagnostics],
            }
        permission = self.permission_policy.decide(action, approval)
        if permission.decision is not PermissionDecision.ALLOW:
            return {
                "status": "error" if permission.decision is PermissionDecision.DENY else "approval_required",
                "code": "PERMISSION_DENIED" if permission.decision is PermissionDecision.DENY else "APPROVAL_REQUIRED",
                "approval_request": permission.request.to_dict() if permission.request else None,
            }
        result = self.backend.execute(action)
        if not result.success:
            return {"status": "error", "error": str(result.error) if result.error else "Execution failed"}
        return {"status": "success", "data": result.data, "action_id": action.action_id}
