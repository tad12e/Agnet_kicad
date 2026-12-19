"""Natural language request to structured Plan & Action IR converter.

Provides high-level engineering stage decomposition and backward-compatible deterministic plans.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from ..core.actions import Action, ActionDomain, ActionType
from ..core.goals import Goal, GoalType
from ..core.plans import Plan, PlanStage
from ..core.plan_validator import PlanValidator
from ..providers.llm import AnthropicProvider, LLMProvider
from ..tasks import Task, TaskClassifier, TaskType, TaskValidator


class Planner:
    """Translates user requests into domain-neutral structured plans with dependency graphs and stages."""

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or AnthropicProvider()
        self.task_validator = TaskValidator()
        self.task_classifier = TaskClassifier()
        self.plan_validator = PlanValidator()

    def classify_task(self, user_request: str, domain: str = "pcb") -> Task:
        """Convert a user request into the shared structured task contract."""
        return self.task_classifier.classify(user_request, domain=domain)

    def plan_stages(self, task: Task) -> List[str]:
        """Decompose a high-level engineering task into progressive verification stages."""
        task_type = task.task_type
        if task_type == TaskType.BUILD_CIRCUIT:
            return [
                "Stage 1: Inspect environment & verify requirements",
                "Stage 2: Determine & place circuit components",
                "Stage 3: Establish electrical pin-to-pin connections",
                "Stage 4: Verify electrical connectivity & nets",
                "Stage 5: Run ERC / DRC rule checks",
            ]
        elif task_type == TaskType.CREATE_SCHEMATIC:
            return [
                "Stage 1: Initialize schematic sheet",
                "Stage 2: Place schematic symbols",
                "Stage 3: Route schematic wires and net labels",
                "Stage 4: Run ERC verification",
            ]
        elif task_type == TaskType.ROUTE_BOARD:
            return [
                "Stage 1: Inspect board netlist and unrouted ratsnest",
                "Stage 2: Route power and ground tracks / planes",
                "Stage 3: Route signal tracks and vias",
                "Stage 4: Run DRC verification",
            ]
        elif task_type == TaskType.FIX_DRC_ERRORS:
            return [
                "Stage 1: Run DRC and inspect violation report",
                "Stage 2: Apply clearances / coordinate corrections",
                "Stage 3: Re-run DRC to confirm 0 violations",
            ]
        return [
            "Stage 1: Inspect environment",
            "Stage 2: Execute design operations",
            "Stage 3: Verify completion",
        ]

    def plan_task(
        self,
        task: Task,
        domain: Optional[str] = None,
        current_state: Optional[Dict[str, Any]] = None,
    ) -> Plan:
        """Convert a high-level task into a deterministic plan of low-level actions."""
        if domain is None:
            domain = task.domain

        task_errors = self.task_validator.validate(task)
        if task_errors:
            plan = Plan(metadata={"task": task.to_dict(), "domain": domain})
            action = Action(
                action_type=ActionType.GET_STATE,
                domain=ActionDomain.PCB if domain == "pcb" else ActionDomain.SCHEMATIC,
                parameters={"error": [e.message for e in task_errors]},
                description="Task validation failed",
            )
            plan.add_action(action)
            return self._finalize_plan(plan)

        plan = Plan(metadata={"task": task.to_dict(), "domain": domain})
        self._attach_stages(plan, task)
        task_type = task.task_type

        if task_type == TaskType.BUILD_CIRCUIT:
            circuit_type = str(task.requirements.get("circuit_type", "led")).lower()
            plan.goals.append(Goal(
                goal_type=GoalType.SCHEMATIC_CREATION if domain == "schematic" else GoalType.PLACEMENT,
                description=f"Build {circuit_type} circuit",
            ))

            if domain == "pcb":
                act_board = Action(
                    action_type=ActionType.CREATE_BOARD,
                    domain=ActionDomain.PCB,
                    description="Initialize design workspace",
                )
                plan.add_action(act_board)

            components = task.requirements.get("components", [])
            unresolved = []
            for idx, component in enumerate(components):
                comp_type = str(component.get("type", "component")).lower()
                ref = component.get("reference") or f"{comp_type.upper()[:1]}{idx + 1}"
                value = component.get("value", "")

                lib_id = "Device:R"
                footprint_id = "Resistor_SMD:R_0402_1005Metric"
                if comp_type in ("capacitor", "cap") or ref.startswith("C"):
                    lib_id = "Device:C"
                    footprint_id = "Capacitor_SMD:C_0402_1005Metric"
                elif comp_type in ("led", "diode") or ref.startswith("D"):
                    lib_id = "Device:LED"
                    footprint_id = "LED_SMD:LED_0805_2012Metric"
                elif comp_type in ("microcontroller", "mcu", "regulator") or ref.startswith("U"):
                    lib_id = "Device:R"
                    footprint_id = "Package_TO_SOT_SMD:SOT-223"

                x_pos = 50.0 + idx * 30.0
                y_pos = 100.0
                rot = 90 if (comp_type in ("resistor", "capacitor", "cap") or ref.startswith(("R", "C"))) else 0
                if domain == "schematic":
                    x_pos, y_pos = round(50.8 + idx * 30.48, 2), 101.6
                    symbols = {"resistor": "Device:R", "capacitor": "Device:C", "cap": "Device:C",
                               "led": "Device:LED", "diode": "Device:D"}
                    lib_id = component.get("lib_id") or symbols.get(comp_type)
                    if not lib_id:
                        unresolved.append(ref)
                        continue
                    footprint_id = component.get("footprint", component.get("footprint_id", ""))
                    if "rotation" in component:
                        rot = component["rotation"]

                action = Action(
                    action_type=ActionType.ADD_SYMBOL if domain == "schematic" else ActionType.ADD_FOOTPRINT,
                    domain=ActionDomain.SCHEMATIC if domain == "schematic" else ActionDomain.PCB,
                    parameters={
                        "reference": ref,
                        "value": value,
                        "component_type": comp_type,
                        "lib_id": lib_id,
                        "footprint_id": footprint_id,
                        **({"footprint": footprint_id} if domain == "schematic" else {}),
                        "x": x_pos,
                        "y": y_pos,
                        "rotation": rot,
                    },
                    description=f"Place {comp_type} {ref} ({value})",
                )
                plan.add_action(action)

            if domain == "schematic":
                from ..schematic.circuit_intent import infer_connections
                from ..schematic.wire_repair import parse_pairs
                parts = [dict(a.parameters, role=c.get("role"))
                         for a, c in zip(plan.actions, components)]
                if unresolved:
                    plan.actions.clear()
                    plan.metadata["needs_review"] = "Specify library symbols for " + ", ".join(unresolved)
                    return self._finalize_plan(plan)
                try:
                    connections = task.requirements.get("connections")
                    if connections is None:
                        connections = infer_connections(circuit_type, parts)
                    pairs = parse_pairs(connections)
                    refs = {p["reference"] for p in parts}
                    if len(refs) != len(parts) or any(ref not in refs for pair in pairs for ref, _ in pair):
                        raise ValueError("Check duplicate or missing component references")
                except ValueError as exc:
                    plan.metadata["needs_review"] = str(exc)
                    return self._finalize_plan(plan)
                plan.metadata["connections"] = connections
                if len(parts) == 2 and len(pairs) == 1:
                    # Turn the two internal pins toward each other before drawing the wire.
                    from ..schematic.pin_geometry import resolve_pin_tips
                    assigned = dict(pairs[0])
                    for index, placement in enumerate(plan.actions):
                        params = placement.parameters
                        if "rotation" in components[index] or params["reference"] not in assigned:
                            continue
                        for angle in (0, 90, 180, 270):
                            tips = resolve_pin_tips(params["lib_id"], 0, 0, angle) or {}
                            tip = tips.get(assigned[params["reference"]])
                            if tip and tip[1] == 0 and tip[0] * (1 if index == 0 else -1) > 0:
                                params["rotation"] = angle
                                break
                for start, end in pairs:
                    plan.add_action(Action(
                        action_type=ActionType.ADD_WIRE, domain=ActionDomain.SCHEMATIC,
                        parameters={"start": {"reference": start[0], "pin": start[1]},
                                    "end": {"reference": end[0], "pin": end[1]}},
                        description=f"Connect {start[0]}.{start[1]} to {end[0]}.{end[1]}",
                    ))
                plan.add_action(Action(action_type=ActionType.RUN_ERC, domain=ActionDomain.SCHEMATIC,
                                       parameters={"connections": connections},
                                       description="Verify intended connections and report remaining issues"))

            return self._finalize_plan(plan)

        return self.plan_request(task.description, domain=domain, current_state=current_state)

    def plan_request(self, user_request: str, domain: str = "pcb", current_state: Optional[Dict[str, Any]] = None) -> Plan:
        """Parse natural language request into structured goals and actions."""
        plan = Plan(metadata={"user_request": user_request, "domain": domain})
        req_lower = user_request.lower()

        # 1. Multi-component Board Creation: "create a pcb with arduino leonardo, led, resistor and connector"
        if "create" in req_lower and "pcb" in req_lower:
            plan.goals.append(Goal(goal_type=GoalType.PLACEMENT, description="Create PCB and place requested components"))
            
            # Step 1: Create board
            act_board = Action(
                action_type=ActionType.CREATE_BOARD,
                domain=ActionDomain.PCB,
                description="Initialize blank PCB",
            )
            plan.add_action(act_board)

            # Step 2: Board outline
            act_outline = Action(
                action_type=ActionType.CREATE_BOARD_OUTLINE,
                domain=ActionDomain.PCB,
                parameters={"width": 80.0, "height": 50.0},
                description="Create 80x50mm board outline",
            )
            plan.add_action(act_outline)

            # Check for specific items mentioned
            pos_x = 20.0
            if "arduino" in req_lower or "leonardo" in req_lower or "microcontroller" in req_lower:
                act_mcu = Action(
                    action_type=ActionType.ADD_FOOTPRINT,
                    domain=ActionDomain.PCB,
                    parameters={"reference": "U1", "library": "Module:Arduino_Leonardo", "x": 40.0, "y": 25.0, "value": "ATmega32U4"},
                    description="Place Arduino Leonardo microcontroller U1",
                )
                plan.add_action(act_mcu)

            if "resistor" in req_lower or "r1" in req_lower:
                act_r = Action(
                    action_type=ActionType.ADD_FOOTPRINT,
                    domain=ActionDomain.PCB,
                    parameters={"reference": "R1", "component_type": "resistor", "x": 20.0, "y": 15.0, "value": "10k"},
                    description="Place resistor R1",
                )
                plan.add_action(act_r)

            if "led" in req_lower:
                act_led = Action(
                    action_type=ActionType.ADD_FOOTPRINT,
                    domain=ActionDomain.PCB,
                    parameters={"reference": "D1", "component_type": "led", "x": 20.0, "y": 25.0, "value": "RED"},
                    description="Place LED D1",
                )
                plan.add_action(act_led)

            if "connector" in req_lower or "header" in req_lower:
                act_conn = Action(
                    action_type=ActionType.ADD_FOOTPRINT,
                    domain=ActionDomain.PCB,
                    parameters={"reference": "J1", "library": "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", "x": 10.0, "y": 25.0, "value": "Power"},
                    description="Place power connector J1",
                )
                plan.add_action(act_conn)

            return self._finalize_plan(plan)

        # Check if natural language request represents a multi-component circuit build task
        from ..tasks.classifier import TaskClassifier
        task = TaskClassifier().classify(user_request, domain=domain)
        if task.task_type == TaskType.BUILD_CIRCUIT:
            return self.plan_task(task, domain=domain, current_state=current_state)

        # 2. Move Footprint: "move R1 to (30, 20)" or "move R1 to 30,20"
        m_move = re.search(r"move\s+([a-zA-Z]+\d+)\s+(?:to\s+)?\(?([0-9.]+)[,\s]+([0-9.]+)\)?", req_lower)
        if m_move:
            ref = m_move.group(1).upper()
            x = float(m_move.group(2))
            y = float(m_move.group(3))

            goal = Goal(
                goal_type=GoalType.PLACEMENT,
                description=f"Move {ref} to ({x}, {y})",
                targets=[ref],
                criteria={"x": x, "y": y},
            )
            plan.goals.append(goal)

            action = Action(
                action_type=ActionType.MOVE_FOOTPRINT,
                domain=ActionDomain.PCB,
                parameters={"reference": ref, "x": x, "y": y},
                preconditions=[f"{ref} exists", "target coordinates valid"],
                description=f"Move footprint {ref} to ({x}, {y})",
            )
            plan.add_action(action)
            return self._finalize_plan(plan)

        # 3. Rotate Footprint: "rotate R1 by 90 degrees" or "rotate R1 90"
        m_rotate = re.search(r"rotate\s+([a-zA-Z]+\d+)\s+(?:by\s+)?([0-9.]+)(?:\s*deg)?", req_lower)
        if m_rotate:
            ref = m_rotate.group(1).upper()
            angle = float(m_rotate.group(2))

            goal = Goal(
                goal_type=GoalType.PLACEMENT,
                description=f"Rotate {ref} by {angle} degrees",
                targets=[ref],
            )
            plan.goals.append(goal)

            action = Action(
                action_type=ActionType.ROTATE_FOOTPRINT,
                domain=ActionDomain.PCB,
                parameters={"reference": ref, "angle": angle},
                preconditions=[f"{ref} exists"],
                description=f"Rotate footprint {ref} by {angle} deg",
            )
            plan.add_action(action)
            return self._finalize_plan(plan)

        # 4. Remove / Delete Footprint: "remove R1" or "delete footprint R1"
        m_delete = re.search(r"(?:delete|remove)\s+(?:footprint\s+)?([a-zA-Z]+\d+)", req_lower)
        if m_delete:
            ref = m_delete.group(1).upper()
            action = Action(
                action_type=ActionType.REMOVE_FOOTPRINT,
                domain=ActionDomain.PCB,
                parameters={"reference": ref},
                preconditions=[f"{ref} exists"],
                description=f"Remove footprint {ref}",
            )
            plan.add_action(action)
            return self._finalize_plan(plan)

        # 5. Place single component: "place resistor R1 (10k) at (100, 100)"
        m_place = re.search(r"place\s+(?:a\s+)?(\w+)?\s*([a-zA-Z]+\d+)(?:\s*\(([^)]+)\))?\s*(?:at\s*\(?([0-9.]+)[,\s]+([0-9.]+)\)?)?", req_lower)
        if m_place:
            comp_type = m_place.group(1) or "resistor"
            ref = m_place.group(2).upper()
            val = m_place.group(3) or "10k"
            x = float(m_place.group(4)) if m_place.group(4) else 100.0
            y = float(m_place.group(5)) if m_place.group(5) else 100.0

            goal = Goal(
                goal_type=GoalType.PLACEMENT,
                description=f"Place {ref} at ({x}, {y})",
                targets=[ref],
                criteria={"x": x, "y": y},
            )
            plan.goals.append(goal)

            action = Action(
                action_type=ActionType.ADD_FOOTPRINT if domain == "pcb" else ActionType.ADD_SYMBOL,
                domain=ActionDomain.PCB if domain == "pcb" else ActionDomain.SCHEMATIC,
                parameters={
                    "reference": ref,
                    "value": val,
                    "x": x,
                    "y": y,
                    "component_type": comp_type,
                    "lib_id": f"Device:{ref[0]}",
                    "footprint_id": f"Resistor_SMD:R_0402",
                },
                description=f"Place {ref} at ({x}, {y})",
            )
            plan.add_action(action)
            return self._finalize_plan(plan)

        # 6. Board Outline: "create board outline 80x50"
        m_outline = re.search(r"outline\s+([0-9.]+)\s*[xX*]\s*([0-9.]+)", req_lower)
        if m_outline:
            w = float(m_outline.group(1))
            h = float(m_outline.group(2))
            action = Action(
                action_type=ActionType.CREATE_BOARD_OUTLINE,
                domain=ActionDomain.PCB,
                parameters={"width": w, "height": h},
                description=f"Create board outline {w}x{h} mm",
            )
            plan.add_action(action)
            return self._finalize_plan(plan)

        # 7. Check / DRC
        if "drc" in req_lower or "check" in req_lower:
            goal = Goal(goal_type=GoalType.DRC_CLEANUP, description="Run design rule check")
            plan.goals.append(goal)
            action = Action(action_type=ActionType.RUN_DRC, description="Run DRC")
            plan.add_action(action)
            return self._finalize_plan(plan)

        # Fallback inspection action
        action = Action(action_type=ActionType.GET_STATE, description="Inspect state")
        plan.add_action(action)
        return self._finalize_plan(plan)

    def validate_plan(self, plan: Plan) -> List[str]:
        """Return structural diagnostics for a plan before execution."""
        return self.plan_validator.validate(plan)

    def _attach_stages(self, plan: Plan, task: Task) -> None:
        """Attach ordered stage contracts while preserving legacy metadata."""
        plan.stages = [
            PlanStage(name=name, description=name, order=index)
            for index, name in enumerate(self.plan_stages(task), start=1)
        ]
        plan.metadata["stages"] = [stage.to_dict() for stage in plan.stages]

    def _finalize_plan(self, plan: Plan) -> Plan:
        """Complete stage membership and dependency metadata for generated plans."""
        if not plan.stages:
            task_data = plan.metadata.get("task")
            if isinstance(task_data, dict):
                self._attach_stages(plan, Task.from_dict(task_data))
            else:
                plan.stages = [
                    PlanStage(name="Execution", description="Execute planned actions", order=1)
                ]

        for stage in plan.stages:
            stage.action_ids.clear()

        if plan.actions:
            stage_count = len(plan.stages)
            for index, action in enumerate(plan.actions):
                stage_index = min(index * stage_count // len(plan.actions), stage_count - 1)
                plan.stages[stage_index].action_ids.append(action.action_id)
                if index and action.action_id not in plan.dependencies:
                    plan.dependencies[action.action_id] = [plan.actions[index - 1].action_id]

        plan.metadata["stages"] = [stage.to_dict() for stage in plan.stages]
        plan.metadata["validation_errors"] = self.validate_plan(plan)
        return plan
