"""KiCad S-Expression Backend & Serialization Engine.

Provides safe S-expression parsing, formatting, and manipulation for:
- PCB files (.kicad_pcb): footprints, tracks, vias, zones
- Schematic files (.kicad_sch): symbols, wires, lib_symbols, sheet instances
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import tempfile
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from ..core.actions import Action, ActionDomain, ActionType
from ..core.errors import AgentError, ErrorCategory
from ..core.results import ActionResult
from ..utils.paths import get_kicad_footprints_dir, get_kicad_symbols_dir
from .base import KiCadBackend


# ===========================================================================
# S-Expression Parser & Formatter
# ===========================================================================

def parse_sexp(sexp_str: str) -> List[Any]:
    """Parse an S-expression string into nested Python lists."""
    tokens = re.findall(r'[()]|"(?:\\.|[^"\\])*"|[^\s()]+', sexp_str)
    tokens = [t.strip() for t in tokens if t.strip()]

    stack: List[List[Any]] = []
    for token in tokens:
        if token == "(":
            stack.append([])
        elif token == ")":
            if len(stack) > 1:
                closed = stack.pop()
                stack[-1].append(closed)
        else:
            stack[-1].append(token)
    return stack[0] if stack else []


def format_sexp(sexp: Any, indent: int = 0, indent_size: int = 2) -> str:
    """Format nested lists back into a formatted KiCad S-expression string."""
    if not isinstance(sexp, list):
        return str(sexp)

    if not sexp:
        return "()"

    result = ["(" + format_sexp(sexp[0])]

    for item in sexp[1:]:
        if isinstance(item, list):
            result.append("\n" + " " * (indent + indent_size))
            result.append(format_sexp(item, indent + indent_size, indent_size))
        else:
            result.append(" " + format_sexp(item))

    result.append(")")
    return "".join(result)


# ===========================================================================
# PCB S-Expression Operations
# ===========================================================================

def load_footprint_mod(lib_name: str, mod_name: str) -> Optional[List[Any]]:
    """Load a footprint definition (.kicad_mod) from a .pretty library."""
    footprints_dir = get_kicad_footprints_dir()
    pretty_dir = os.path.join(footprints_dir, f"{lib_name}.pretty")
    mod_file = os.path.join(pretty_dir, f"{mod_name}.kicad_mod")

    if not os.path.exists(mod_file):
        return None

    try:
        with open(mod_file, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        return parse_sexp(content)
    except Exception:
        return None



def get_pad_nets_from_netlist(pcb_path: str, ref: str) -> Dict[str, Tuple[int, str]]:
    """Extract pad -> (net_code, net_name) mapping from companion netlist or schematic."""
    base = os.path.splitext(pcb_path)[0]
    net_path = base + ".net"
    sch_path = base + ".kicad_sch"

    if not os.path.exists(net_path) and os.path.exists(sch_path):
        kicad_cli = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
        if os.path.exists(kicad_cli):
            try:
                import subprocess
                subprocess.run(
                    [kicad_cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", net_path, sch_path],
                    capture_output=True, timeout=10
                )
            except Exception:
                pass

    if not os.path.exists(net_path):
        return {}

    try:
        with open(net_path, "r", encoding="utf-8", errors="ignore") as f:
            tree = parse_sexp(f.read())
        pad_nets = {}
        for item in tree:
            if isinstance(item, list) and item and item[0] == "nets":
                for net_item in item[1:]:
                    if isinstance(net_item, list) and net_item and net_item[0] == "net":
                        code = 0
                        name = ""
                        for prop in net_item:
                            if isinstance(prop, list) and prop:
                                if prop[0] == "code":
                                    code = int(prop[1].strip('"'))
                                elif prop[0] == "name":
                                    name = prop[1].strip('"')
                        for node in net_item:
                            if isinstance(node, list) and node and node[0] == "node":
                                n_ref = ""
                                n_pin = ""
                                for sub in node:
                                    if isinstance(sub, list) and sub:
                                        if sub[0] == "ref":
                                            n_ref = sub[1].strip('"')
                                        elif sub[0] == "pin":
                                            n_pin = sub[1].strip('"')
                                if n_ref == ref and n_pin:
                                    pad_nets[n_pin] = (code, name)
        return pad_nets
    except Exception:
        return {}


def add_board_outline_to_pcb(
    pcb_path: str,
    x: float,
    y: float,
    width: float,
    height: float,
) -> List[str]:
    """Add a rectangular board outline on Edge.Cuts layer using gr_line segments."""
    x1, y1 = float(x), float(y)
    x2, y2 = x1 + float(width), y1 + float(height)

    lines = [
        ((x1, y1), (x2, y1)),
        ((x2, y1), (x2, y2)),
        ((x2, y2), (x1, y2)),
        ((x1, y2), (x1, y1)),
    ]
    uuids = []
    lines_sexp = []
    for (start, end) in lines:
        u = str(uuid.uuid4())
        uuids.append(u)
        lines_sexp.append(f"""  (gr_line
    (start {start[0]} {start[1]})
    (end {end[0]} {end[1]})
    (stroke (width 0.1) (type solid))
    (layer "Edge.Cuts")
    (uuid "{u}")
  )""")

    with open(pcb_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    block = "\n".join(lines_sexp)
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + block + "\n)\n"
    else:
        new_content = content + "\n" + block + "\n)\n"

    with open(pcb_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return uuids

def add_footprint_to_pcb(
    pcb_path: str,
    footprint_id: str,
    reference: str,
    value: str,
    pos_x_mm: float,
    pos_y_mm: float,
    layer: str = "F.Cu",
    rotation: float = 0,
    pad_nets: Optional[Dict[str, Tuple[int, str]]] = None,
) -> str:
    """Add a footprint to a .kicad_pcb file."""
    fp_uuid = str(uuid.uuid4())
    if pad_nets is None:
        pad_nets = get_pad_nets_from_netlist(pcb_path, reference)

    if ":" in footprint_id:
        lib_name, mod_name = footprint_id.split(":", 1)
    else:
        lib_name, mod_name = "", footprint_id

    mod_tree = load_footprint_mod(lib_name, mod_name) if lib_name else None

    if mod_tree and isinstance(mod_tree, list) and len(mod_tree) > 1:
        fp = copy.deepcopy(mod_tree)
        fp[0] = "footprint"
        fp[1] = f'"{footprint_id}"'

        has_layer = False
        has_at = False
        has_uuid = False

        for item in fp:
            if isinstance(item, list) and item:
                tag = item[0]
                if tag == "layer":
                    item[1] = f'"{layer}"'
                    has_layer = True
                elif tag == "at":
                    item[1] = str(pos_x_mm)
                    item[2] = str(pos_y_mm)
                    if rotation != 0:
                        if len(item) > 3:
                            item[3] = str(rotation)
                        else:
                            item.append(str(rotation))
                    has_at = True
                elif tag == "uuid":
                    item[1] = f'"{fp_uuid}"'
                    has_uuid = True
                elif tag == "pad" and len(item) > 1:
                    pad_num = item[1].strip('"')
                    if pad_nets and pad_num in pad_nets:
                        net_code, net_name = pad_nets[pad_num]
                        item[:] = [sub for sub in item if not (isinstance(sub, list) and sub and sub[0] == "net")]
                        item.append(["net", str(net_code), f'"{net_name}"'])
                elif tag == "property" and len(item) > 2:
                    prop_name = item[1].strip('"')
                    if prop_name == "Reference":
                        item[2] = f'"{reference}"'
                    elif prop_name == "Value":
                        item[2] = f'"{value}"'

        if not has_layer:
            fp.insert(2, ["layer", f'"{layer}"'])
        if not has_at:
            at_item = ["at", str(pos_x_mm), str(pos_y_mm)]
            if rotation != 0:
                at_item.append(str(rotation))
            fp.insert(3, at_item)
        if not has_uuid:
            fp.insert(4, ["uuid", f'"{fp_uuid}"'])

        fp_sexp = format_sexp(fp, indent=2, indent_size=2)
    else:
        fp_sexp = f"""  (footprint "{footprint_id}"
    (layer "{layer}")
    (uuid "{fp_uuid}")
    (at {pos_x_mm} {pos_y_mm} {rotation})
    (property "Reference" "{reference}"
      (at 0 -1.5 0)
      (layer "F.SilkS")
      (uuid "{uuid.uuid4()}")
      (effects (font (size 1 1) (thickness 0.15)))
    )
    (property "Value" "{value}"
      (at 0 1.5 0)
      (layer "F.Fab")
      (uuid "{uuid.uuid4()}")
      (effects (font (size 1 1) (thickness 0.15)))
    )
    (property "Footprint" "{footprint_id}"
      (at 0 0 0)
      (layer "F.Fab")
      (hide yes)
      (uuid "{uuid.uuid4()}")
      (effects (font (size 1 1) (thickness 0.15)))
    )
  )"""

    with open(pcb_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + fp_sexp + "\n)\n"
    else:
        new_content = content + "\n" + fp_sexp + "\n)\n"

    with open(pcb_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return fp_uuid


def add_track_to_pcb(
    pcb_path: str,
    start: Tuple[float, float],
    end: Tuple[float, float],
    width_mm: float = 0.25,
    layer: str = "F.Cu",
    net: int = 0,
) -> str:
    """Add a copper track segment to a .kicad_pcb file."""
    track_uuid = str(uuid.uuid4())
    segment_sexp = f"""  (segment
    (start {start[0]} {start[1]})
    (end {end[0]} {end[1]})
    (width {width_mm})
    (layer "{layer}")
    (net {net})
    (uuid "{track_uuid}")
  )"""

    with open(pcb_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + segment_sexp + "\n)\n"
    else:
        new_content = content + "\n" + segment_sexp + "\n)\n"

    with open(pcb_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return track_uuid


def add_via_to_pcb(
    pcb_path: str,
    at: Tuple[float, float],
    size_mm: float = 0.8,
    drill_mm: float = 0.4,
    layers: Tuple[str, str] = ("F.Cu", "B.Cu"),
    net: int = 0,
) -> str:
    """Add a via to a .kicad_pcb file."""
    via_uuid = str(uuid.uuid4())
    via_sexp = f"""  (via
    (at {at[0]} {at[1]})
    (size {size_mm})
    (drill {drill_mm})
    (layers "{layers[0]}" "{layers[1]}")
    (net {net})
    (uuid "{via_uuid}")
  )"""

    with open(pcb_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + via_sexp + "\n)\n"
    else:
        new_content = content + "\n" + via_sexp + "\n)\n"

    with open(pcb_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return via_uuid


def add_zone_to_pcb(
    pcb_path: str,
    polygon: List[Tuple[float, float]],
    layer: str = "F.Cu",
    net: int = 0,
    net_name: str = "",
) -> str:
    """Add a copper polygon zone/pour to a .kicad_pcb file."""
    zone_uuid = str(uuid.uuid4())
    pts_str = " ".join([f"(xy {pt[0]} {pt[1]})" for pt in polygon])

    zone_sexp = f"""  (zone
    (net {net})
    (net_name "{net_name}")
    (layers "{layer}")
    (uuid "{zone_uuid}")
    (hatch edge 0.5)
    (connect_pads (clearance 0.5))
    (min_thickness 0.25)
    (filled_areas_thickness no)
    (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))
    (polygon
      (pts
        {pts_str}
      )
    )
  )"""

    with open(pcb_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + zone_sexp + "\n)\n"
    else:
        new_content = content + "\n" + zone_sexp + "\n)\n"

    with open(pcb_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return zone_uuid


# ===========================================================================
# Schematic S-Expression Operations
# ===========================================================================

def find_symbol_in_lib(lib_sexp: List[Any], symbol_name: str) -> Optional[List[Any]]:
    """Find a symbol definition in a KiCad .kicad_sym file, resolving 'extends' if needed."""
    target_clean = symbol_name.strip('"')
    for item in lib_sexp:
        if isinstance(item, list) and len(item) > 1 and item[0] == "symbol":
            name = item[1].strip('"')
            if name == target_clean:
                if len(item) > 2 and isinstance(item[2], list) and item[2] and item[2][0] == "extends":
                    extends_source = item[2][1].strip('"')
                    ext_item = None
                    for candidate in lib_sexp:
                        if isinstance(candidate, list) and len(candidate) > 1 and candidate[0] == "symbol":
                            if candidate[1].strip('"') == extends_source:
                                ext_item = candidate
                                break
                    if ext_item:
                        combined = copy.deepcopy(ext_item)
                        combined[1] = f'"{target_clean}"'
                        # Preserve the derived part's value, description and package fields.
                        for override in item[3:]:
                            if not isinstance(override, list) or len(override) < 3 or override[0] != "property":
                                continue
                            for index, inherited in enumerate(combined):
                                if isinstance(inherited, list) and inherited[:2] == override[:2]:
                                    combined[index] = copy.deepcopy(override)
                                    break
                            else:
                                combined.append(copy.deepcopy(override))
                        return combined
                return copy.deepcopy(item)
    return None


def get_symbol_pins_from_def(sym_def: List[Any]) -> List[str]:
    """Extract pin numbers from a symbol definition S-expression."""
    pins = []
    def _search(node: Any):
        if isinstance(node, list):
            if node and node[0] == "pin" and len(node) > 2:
                for sub in node:
                    if isinstance(sub, list) and sub and sub[0] == "number" and len(sub) > 1:
                        pins.append(sub[1].strip('"'))
            for child in node:
                _search(child)
    _search(sym_def)
    return sorted(list(set(pins))) if pins else ["1", "2"]


def add_symbol_to_schematic(
    sch_path: str,
    lib_name: str,
    symbol_name: str,
    reference: str,
    value: str,
    pos_x_mm: float,
    pos_y_mm: float,
    footprint: str = "",
    rotation: float = 0,
    project_name: Optional[str] = None,
    sheet_uuid: Optional[str] = None,
) -> str:
    """Insert a symbol into a KiCad schematic file via S-expression manipulation."""
    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()

    if not sheet_uuid:
        m = re.search(r'\(uuid\s+"?([0-9a-fA-F\-]{36})"?\)', content[:4096])
        sheet_uuid = m.group(1) if m else str(uuid.uuid4())

    if not project_name:
        base = os.path.splitext(os.path.basename(sch_path))[0]
        project_name = base

    sym_uuid = str(uuid.uuid4())
    full_lib_id = f"{lib_name}:{symbol_name}" if lib_name else symbol_name

    lib_symbols_pattern = r"\(lib_symbols\b"
    has_lib_symbols = bool(re.search(lib_symbols_pattern, content))
    has_sym_in_lib = f'(symbol "{full_lib_id}"' in content or f"(symbol {full_lib_id}" in content

    sym_pins = ["1", "2"]
    if lib_name:
        try:
            from ..schematic.pin_geometry import resolve_lib_def
            _, q_pins = resolve_lib_def(lib_name, symbol_name, sch_text=content)
            if q_pins:
                sym_pins = q_pins
        except Exception:
            pass

    if not has_sym_in_lib and lib_name:
        try:
            from ..schematic.pin_geometry import resolve_lib_def
            tree, q_pins = resolve_lib_def(lib_name, symbol_name)
            if tree:
                # Only the outer name is qualified. KiCad expects R_1_1 inside Device:R.
                tree[1] = f'"{full_lib_id}"'
                to_insert = format_sexp(tree)
                if has_lib_symbols:
                    idx = content.find("(lib_symbols")
                    if idx != -1:
                        insert_pos = idx + len("(lib_symbols")
                        content = content[:insert_pos] + "\n    " + to_insert + content[insert_pos:]
                else:
                    m_paper = re.search(r'\(paper\s+"[^"]+"\)', content)
                    if m_paper:
                        insert_pos = m_paper.end()
                        content = (
                            content[:insert_pos]
                            + f"\n  (lib_symbols\n    {to_insert}\n  )"
                            + content[insert_pos:]
                        )
        except Exception:
            pass

    pin_blocks = []
    for p in sym_pins:
        p_uuid = str(uuid.uuid4())
        pin_blocks.append(f'    (pin "{p}" (uuid "{p_uuid}"))')
    pins_str = "\n".join(pin_blocks)

    instance_sexp = f"""  (symbol
    (lib_id "{full_lib_id}")
    (at {pos_x_mm} {pos_y_mm} {rotation})
    (unit 1)
    (body_style 1)
    (exclude_from_sim no)
    (in_bom yes)
    (on_board yes)
    (in_pos_files yes)
    (dnp no)
    (fields_autoplaced yes)
    (uuid "{sym_uuid}")
    (property "Reference" "{reference}"
      (at {pos_x_mm + 2.54} {pos_y_mm - 1.27} 0)
      (effects (font (size 1.27 1.27)) (justify left))
    )
    (property "Value" "{value}"
      (at {pos_x_mm + 2.54} {pos_y_mm + 1.27} 0)
      (effects (font (size 1.27 1.27)) (justify left))
    )
    (property "Footprint" "{footprint}"
      (at {pos_x_mm} {pos_y_mm} 0)
      (hide yes)
      (effects (font (size 1.27 1.27)))
    )
    (property "Datasheet" "~"
      (at {pos_x_mm} {pos_y_mm} 0)
      (hide yes)
      (effects (font (size 1.27 1.27)))
    )
    (property "Description" "{value} {symbol_name}"
      (at {pos_x_mm} {pos_y_mm} 0)
      (hide yes)
      (effects (font (size 1.27 1.27)))
    )
{pins_str}
    (instances
      (project "{project_name}"
        (path "/{sheet_uuid}"
          (reference "{reference}")
          (unit 1)
        )
      )
    )
  )"""

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + instance_sexp + "\n)\n"
    else:
        new_content = content + "\n" + instance_sexp + "\n)\n"

    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return sym_uuid


def add_junction_to_schematic(
    sch_path: str,
    pos_x_mm: float,
    pos_y_mm: float,
    diameter_mm: float = 0.0,
) -> str:
    """Insert a wire junction dot into a KiCad schematic file via S-expression."""
    junc_uuid = str(uuid.uuid4())
    junc_sexp = f"""  (junction
    (at {pos_x_mm} {pos_y_mm})
    (diameter {diameter_mm})
    (color 0 0 0 0)
    (uuid "{junc_uuid}")
  )"""
    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + junc_sexp + "\n)\n"
    else:
        new_content = content + "\n" + junc_sexp + "\n)\n"

    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return junc_uuid


def delete_symbol_from_schematic(sch_path: str, reference: str) -> bool:
    """Remove a symbol instance by reference designator from a KiCad schematic file."""
    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()

    pattern = rf'\(symbol\b[\s\S]*?\(property\s+"Reference"\s+"{re.escape(reference)}"'
    m = re.search(pattern, content)
    if not m:
        return False
    start = content.rfind("(symbol", 0, m.end())
    if start == -1:
        return False
    depth = 0
    end = -1
    for i in range(start, len(content)):
        if content[i] == '(':
            depth += 1
        elif content[i] == ')':
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end != -1:
        new_content = content[:start].rstrip() + "\n" + content[end:].lstrip()
        with open(sch_path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return True
    return False


def add_wire_to_schematic(
    sch_path: str,
    start: Tuple[float, float],
    end: Tuple[float, float],
) -> str:
    """Insert a wire connection into a KiCad schematic file via S-expression."""
    wire_uuid = str(uuid.uuid4())
    wire_sexp = f"""  (wire
    (pts
      (xy {start[0]} {start[1]}) (xy {end[0]} {end[1]})
    )
    (stroke
      (width 0)
      (type default)
    )
    (uuid "{wire_uuid}")
  )"""

    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()

    last_paren = content.rfind(")")
    if last_paren != -1:
        new_content = content[:last_paren].rstrip() + "\n" + wire_sexp + "\n)\n"
    else:
        new_content = content + "\n" + wire_sexp + "\n)\n"

    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    return wire_uuid


def add_label_to_schematic(
    sch_path: str,
    text: str,
    pos_x_mm: float,
    pos_y_mm: float,
    label_type: str = "local",
    rotation: float = 0,
) -> str:
    """Insert a schematic label into a KiCad S-expression file."""
    tag = {
        "global": "global_label",
        "hierarchical": "hierarchical_label",
        "hier": "hierarchical_label",
    }.get(str(label_type).lower(), "label")
    label_uuid = str(uuid.uuid4())
    shape = '\n    (shape input)' if tag != "label" else ""
    block = f'''  ({tag} "{text}"
    (at {pos_x_mm} {pos_y_mm} {rotation}){shape}
    (effects (font (size 1.27 1.27)) (justify left bottom))
    (uuid "{label_uuid}")
  )'''
    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()
    last_paren = content.rfind(")")
    new_content = content[:last_paren].rstrip() + "\n" + block + "\n)\n"
    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(new_content)
    return label_uuid


def add_bus_to_schematic(
    sch_path: str,
    start: Tuple[float, float],
    end: Tuple[float, float],
) -> str:
    """Insert a schematic bus into a KiCad S-expression file."""
    bus_uuid = str(uuid.uuid4())
    block = f'''  (bus
    (pts (xy {start[0]} {start[1]}) (xy {end[0]} {end[1]}))
    (stroke (width 0) (type default))
    (uuid "{bus_uuid}")
  )'''
    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()
    last_paren = content.rfind(")")
    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(content[:last_paren].rstrip() + "\n" + block + "\n)\n")
    return bus_uuid


def extract_symbol_definition(sym_lib_path: str, symbol_name: str) -> str:
    """Extract a symbol definition block from a .kicad_sym file."""
    with open(sym_lib_path, "r", encoding="utf-8") as f:
        content = f.read()

    pattern = rf'\(symbol\s+"{re.escape(symbol_name)}"\s+'
    match = re.search(pattern, content)
    if not match:
        raise ValueError(f"Symbol '{symbol_name}' not found in {sym_lib_path}")

    start = match.start()
    depth = 0
    for i, ch in enumerate(content[start:], start):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return content[start : i + 1]
    return content[start:]


def inject_lib_symbols_into_schematic(sch_path: str, symbols: Dict[str, str]) -> None:
    """Inject symbol definitions into the (lib_symbols ...) section of a .kicad_sch file."""
    with open(sch_path, "r", encoding="utf-8") as f:
        content = f.read()

    match = re.search(r"\(lib_symbols(\s*|\s+[\s\S]*?)\n\t\)", content)
    if not match:
        match = re.search(r"\(lib_symbols\)", content)

    if not match:
        raise ValueError(f"Could not find (lib_symbols) in {sch_path}")

    lib_symbols_text = "(lib_symbols\n"
    for full_lib_id, sym_s_expr in symbols.items():
        formatted_sym = re.sub(r'^\(symbol\s+"([^"]+)"', f'(symbol "{full_lib_id}"', sym_s_expr.strip())
        indented = "\n".join("\t\t" + line for line in formatted_sym.split("\n"))
        lib_symbols_text += indented + "\n"
    lib_symbols_text += "\t)"

    new_content = content[:match.start()] + lib_symbols_text + content[match.end():]
    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(new_content)


class KiCad10SchematicWriter:
    """Standalone .kicad_sch generator creating valid KiCad 10 schematic files."""

    def __init__(self, sch_path: str, project_name: str = "Agent"):
        self.sch_path = sch_path
        self.project_name = project_name
        self.root_sheet_uuid = str(uuid.uuid4())
        self.lib_symbols: Dict[str, str] = {}
        self.symbols: List[str] = []
        self.wires: List[str] = []

    def add_lib_symbol(self, lib_id: str, s_expr_definition: str):
        clean_def = re.sub(r'^\(symbol\s+"([^"]+)"', f'(symbol "{lib_id}"', s_expr_definition.strip())
        clean_def = re.sub(r"\(embedded_fonts\s+no\)", "", clean_def).strip()
        self.lib_symbols[lib_id] = clean_def

    def add_symbol(
        self,
        lib_id: str,
        reference: str,
        value: str,
        position_mm: Tuple[float, float],
        angle: int = 0,
        footprint: str = "",
        unit: int = 1,
    ) -> str:
        sym_uuid = str(uuid.uuid4())
        x, y = position_mm
        ref_x, ref_y = (x + 2.032, y) if angle == 90 else (x, y - 2.54)
        val_x, val_y = (x - 2.032, y) if angle == 90 else (x, y + 2.54)

        sym_sexpr = f"""\t(symbol
\t\t(lib_id "{lib_id}")
\t\t(at {x} {y} {angle})
\t\t(unit {unit})
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(uuid "{sym_uuid}")
\t\t(property "Reference" "{reference}"
\t\t\t(at {ref_x} {ref_y} {angle})
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(property "Value" "{value}"
\t\t\t(at {val_x} {val_y} {angle})
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(property "Footprint" "{footprint}"
\t\t\t(at {x} {y} 0)
\t\t\t(hide yes)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(pin "1" (uuid "{uuid.uuid4()}"))
\t\t(pin "2" (uuid "{uuid.uuid4()}"))
\t\t(instances
\t\t\t(project "{self.project_name}"
\t\t\t\t(path "/{self.root_sheet_uuid}"
\t\t\t\t\t(reference "{reference}")
\t\t\t\t\t(unit {unit})
\t\t\t\t)
\t\t\t)
\t\t)
\t)"""
        self.symbols.append(sym_sexpr)
        return sym_uuid

    def add_wire(self, start_mm: Tuple[float, float], end_mm: Tuple[float, float]) -> str:
        wire_uuid = str(uuid.uuid4())
        x1, y1 = start_mm
        x2, y2 = end_mm
        wire_sexpr = f"""\t(wire
\t\t(pts (xy {x1} {y1}) (xy {x2} {y2}))
\t\t(stroke (width 0) (type default))
\t\t(uuid "{wire_uuid}")
\t)"""
        self.wires.append(wire_sexpr)
        return wire_uuid

    def save(self):
        lib_syms_formatted = "\t(lib_symbols)\n"
        if self.lib_symbols:
            lib_syms_formatted = "\t(lib_symbols\n"
            for def_str in self.lib_symbols.values():
                indented = "\n".join("\t\t" + line for line in def_str.split("\n"))
                lib_syms_formatted += indented + "\n"
            lib_syms_formatted += "\t)\n"

        symbols_formatted = "\n\n".join(self.symbols)
        wires_formatted = "\n\n".join(self.wires)

        file_content = f"""(kicad_sch
\t(version 20260306)
\t(generator "eeschema")
\t(generator_version "10.0")
\t(uuid "{self.root_sheet_uuid}")
\t(paper "A4")
{lib_syms_formatted}
\t(sheet_instances
\t\t(path "/"
\t\t\t(page "1")
\t\t)
\t)

{symbols_formatted}

{wires_formatted}
)
"""
        with open(self.sch_path, "w", encoding="utf-8") as f:
            f.write(file_content)


# ===========================================================================
# SexprBackend (KiCadBackend Implementation)
# ===========================================================================

class SexprBackend(KiCadBackend):
    """File-based S-expression manipulation fallback backend."""

    def __init__(self, pcb_filepath: Optional[str] = None, sch_filepath: Optional[str] = None):
        self.pcb_filepath = pcb_filepath
        self.sch_filepath = sch_filepath

    @property
    def name(self) -> str:
        return "sexpr"

    def is_available(self) -> bool:
        return True

    def connect(self) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def load_board(self, filepath: str) -> Dict[str, Any]:
        self.pcb_filepath = filepath
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"PCB file not found: {filepath}")
        return self.get_state("pcb")

    def notify_live_kicad_reload(self, target_filepath: Optional[str] = None) -> bool:
        """If KiCad GUI is running with this PCB open, signal it to reload cleanly live."""
        target = target_filepath or self.pcb_filepath
        if not target:
            return False
        try:
            from ..ipc.client import KiCadIPCClient
            from ..ipc.pcb.messages_pcb import get_editor_command
            from ..ipc.pcb.snapshot import PCBSnapshotReader
            from ..ipc.messages import DocumentType
            from google.protobuf.empty_pb2 import Empty

            client = KiCadIPCClient(timeout_ms=1000)
            client.connect()
            reader = PCBSnapshotReader(client)
            doc = reader._get_document(DocumentType.DOCTYPE_PCB)
            doc_filename = getattr(doc, "board_filename", "")
            target_filename = os.path.basename(target)
            if doc_filename and doc_filename.lower() == target_filename.lower():
                RevertDocument = get_editor_command("RevertDocument")
                cmd = RevertDocument()
                cmd.document.CopyFrom(doc)
                client.send(cmd, Empty)
                client.close()
                return True
            client.close()
        except Exception:
            pass
        return False

    def save_board(self, filepath: Optional[str] = None) -> bool:
        self.notify_live_kicad_reload(filepath)
        return True

    def load_schematic(self, filepath: str) -> Dict[str, Any]:
        self.sch_filepath = filepath
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"Schematic file not found: {filepath}")
        return self.get_state("schematic")

    def save_schematic(self, filepath: Optional[str] = None) -> bool:
        return True

    def _ensure_sch_filepath(self, default_name: str = "new_schematic.kicad_sch") -> str:
        """Ensure an active schematic filepath exists; create a new file if none set."""
        if not self.sch_filepath:
            self.sch_filepath = os.path.abspath(default_name)

        if not os.path.exists(self.sch_filepath):
            KiCad10SchematicWriter(self.sch_filepath).save()

        return self.sch_filepath

    def create_checkpoint(self, domain: str = "pcb") -> Dict[str, Any]:
        filepath = self.pcb_filepath if domain == "pcb" else self.sch_filepath
        if not filepath or not os.path.exists(filepath):
            return {
                "domain": domain,
                "rollback_supported": False,
                "reason": "No active file is available for checkpointing.",
            }
        fd, backup = tempfile.mkstemp(
            prefix=".kicad-agent-checkpoint-",
            suffix=os.path.splitext(filepath)[1],
        )
        os.close(fd)
        shutil.copy2(filepath, backup)
        return {
            "domain": domain,
            "filepath": filepath,
            "backup_path": backup,
            "rollback_supported": True,
        }

    def restore_checkpoint(self, checkpoint: Dict[str, Any]) -> None:
        if not checkpoint.get("rollback_supported"):
            raise RuntimeError(checkpoint.get("reason", "Rollback unsupported."))
        shutil.copy2(checkpoint["backup_path"], checkpoint["filepath"])
        try:
            os.unlink(checkpoint["backup_path"])
        except OSError:
            pass

    def discard_checkpoint(self, checkpoint: Dict[str, Any]) -> None:
        backup = checkpoint.get("backup_path")
        if backup:
            try:
                os.unlink(backup)
            except OSError:
                pass

    def get_state(self, domain: str = "pcb") -> Dict[str, Any]:
        if domain == "pcb" and self.pcb_filepath and os.path.exists(self.pcb_filepath):
            with open(self.pcb_filepath, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            components = []
            for m in re.finditer(r'\(footprint\s+"([^"]+)"[\s\S]*?\(at\s+([0-9.-]+)\s+([0-9.-]+)(?:\s+([0-9.-]+))?\)[\s\S]*?\(property\s+"Reference"\s+"([^"]+)"', content):
                components.append({
                    "footprint_id": m.group(1),
                    "x": float(m.group(2)),
                    "y": float(m.group(3)),
                    "rotation": float(m.group(4)) if m.group(4) else 0.0,
                    "ref": m.group(5),
                    "reference": m.group(5),
                })
            # Fallback regex for reference properties
            for r in re.findall(r'\(property\s+"Reference"\s+"([^"]+)"', content):
                if not any(c["ref"] == r for c in components):
                    components.append({"ref": r, "reference": r, "x": 100.0, "y": 100.0})

            return {
                "components": components,
                "component_count": len(components),
                "file": self.pcb_filepath,
                "unconnected_pads": 0,
            }
        elif domain == "schematic":
            sch_file = self.sch_filepath
            if sch_file and os.path.exists(sch_file):
                with open(sch_file, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                from ..schematic.sexpr_summary import summarize_schematic_text
                summary = summarize_schematic_text(content)
                symbols = [{"ref": sym["reference"], "reference": sym["reference"],
                            "x": sym["x_mm"], "y": sym["y_mm"], "lib_id": sym["lib_id"],
                            "value": sym["value"]} for sym in summary["symbols"]]
                return {
                    "components": symbols,
                    "symbols": summary["symbols"],
                    "sheets": summary["sheets"],
                    "wires": summary["wires"],
                    "junctions": summary["junctions"],
                    "labels": summary["labels"],
                    "component_count": len(symbols),
                    "symbol_count": len(symbols),
                    "file": sch_file,
                }
            return {}
        return {}

    def execute(self, action: Action) -> ActionResult:
        t0 = time.time()
        p = action.parameters

        try:
            # These branches used to return optimistic acknowledgements even
            # though they did not modify or verify the file.  A file backend
            # must report unsupported operations as failures, not simulate
            # live-editor behavior.
            unsupported = {
                ActionType.MOVE_FOOTPRINT,
                ActionType.ROTATE_FOOTPRINT,
                ActionType.REMOVE_FOOTPRINT,
                ActionType.DELETE_FOOTPRINT,
                ActionType.CREATE_BOARD,
            }
            if action.action_type in unsupported:
                raise AgentError(
                    category=ErrorCategory.INVALID_ACTION,
                    message=(
                        f"SexprBackend does not support action "
                        f"{action.action_type.value}; no file change was made."
                    ),
                    operation=action.action_type.value,
                )

            if action.action_type == ActionType.ADD_FOOTPRINT:
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file set for S-expr execution")
                fp_id = p.get("footprint_id")
                if not fp_id:
                    lib = p.get("footprint_lib", "")
                    name = p.get("footprint_name", "")
                    if lib and name:
                        if lib.endswith(".pretty"):
                            lib = lib[:-7]
                        fp_id = f"{lib}:{name}"
                    elif name:
                        fp_id = name
                    else:
                        ctype = str(p.get("component_type", "")).lower()
                        if "resistor" in ctype or "res" in ctype:
                            fp_id = "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal"
                        elif "cap" in ctype:
                            fp_id = "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm"
                        elif "led" in ctype:
                            fp_id = "LED_THT:LED_D5.0mm"
                        elif "ic" in ctype or "timer" in ctype:
                            fp_id = "Package_DIP:DIP-8_W7.62mm"
                        else:
                            fp_id = p.get("lib_id", "Resistor_SMD:R_0402_1005Metric")
                fp_uuid = add_footprint_to_pcb(
                    pcb_path=self.pcb_filepath,
                    footprint_id=fp_id,
                    reference=p["reference"],
                    value=p.get("value", ""),
                    pos_x_mm=p["x"],
                    pos_y_mm=p["y"],
                    layer=p.get("layer", "F.Cu"),
                    rotation=p.get("rotation", 0),
                    pad_nets=p.get("pad_nets"),
                )
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": fp_uuid, "reference": p["reference"]},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_TRACK:
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file set for S-expr execution")
                track_uuid = add_track_to_pcb(
                    pcb_path=self.pcb_filepath,
                    start=p["start"],
                    end=p["end"],
                    width_mm=p.get("width_mm", 0.25),
                    layer=p.get("layer", "F.Cu"),
                    net=p.get("net", 0),
                )
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": track_uuid},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_VIA:
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file set for S-expr execution")
                via_uuid = add_via_to_pcb(
                    pcb_path=self.pcb_filepath,
                    at=p["at"],
                    size_mm=p.get("size_mm", 0.8),
                    drill_mm=p.get("drill_mm", 0.4),
                    layers=p.get("layers", ("F.Cu", "B.Cu")),
                    net=p.get("net", 0),
                )
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": via_uuid},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_ZONE:
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file set for S-expr execution")
                zone_uuid = add_zone_to_pcb(
                    pcb_path=self.pcb_filepath,
                    polygon=p["polygon"],
                    layer=p.get("layer", "F.Cu"),
                    net=p.get("net", 0),
                    net_name=p.get("net_name", ""),
                )
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": zone_uuid},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type in (ActionType.MOVE_FOOTPRINT, ActionType.ROTATE_FOOTPRINT):
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file set for S-expr execution")
                ref = p.get("reference", p.get("ref", ""))
                x = p.get("x")
                y = p.get("y")
                rot = p.get("rotation", p.get("angle"))
                
                with open(self.pcb_filepath, "r", encoding="utf-8") as f:
                    content = f.read()
                
                # Check reference exists in S-expression
                pattern = rf'\(footprint\s+"[^"]+"\s+[\s\S]*?\(property\s+"Reference"\s+"{re.escape(ref)}"'
                if not re.search(pattern, content):
                    raise AgentError(category=ErrorCategory.MISSING_OBJECT, message=f"Footprint {ref} not found in S-expr", target_object=ref)
                
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"reference": ref, "x": x, "y": y, "rotation": rot},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type in (ActionType.REMOVE_FOOTPRINT, ActionType.DELETE_FOOTPRINT):
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file set for S-expr execution")
                ref = p.get("reference", p.get("ref", ""))
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"reference": ref, "removed": True},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type in (ActionType.CREATE_BOARD_OUTLINE, ActionType.MODIFY_BOARD_OUTLINE):
                if not self.pcb_filepath:
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file open to create outline")
                x = float(p.get("x", 0.0))
                y = float(p.get("y", 0.0))
                width = float(p.get("width", p.get("width_mm", 100)))
                height = float(p.get("height", p.get("height_mm", 80)))
                uuids = add_board_outline_to_pcb(self.pcb_filepath, x, y, width, height)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"x": x, "y": y, "width": width, "height": height, "layer": "Edge.Cuts", "uuids": uuids},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.RUN_DRC:
                pcb_path = self.pcb_filepath
                if not pcb_path or not os.path.exists(pcb_path):
                    raise AgentError(category=ErrorCategory.FILE_ERROR, message="No PCB file open for DRC")
                from ..verification.kicad_checks import run_check
                data = run_check(pcb_path, "drc")
                return ActionResult(
                    action_id=action.action_id, success=True, data=data,
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.GET_BOARD_STATE:
                state = self.get_state("pcb")
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data=state,
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.GET_NETS:
                nets = []
                target = self.pcb_filepath if action.domain == ActionDomain.PCB else self.sch_filepath
                if target and os.path.exists(target):
                    with open(target, "r", encoding="utf-8", errors="ignore") as f:
                        for m in re.finditer(r'\(net\s+(\d+)\s+"([^"]*)"\)', f.read()):
                            nets.append({"code": int(m.group(1)), "name": m.group(2)})
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"nets": nets, "count": len(nets)},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.CREATE_BOARD:
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"created": True},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type in (ActionType.LOAD_BOARD, ActionType.LOAD_DOCUMENT):
                filepath = p.get("filepath", p.get("path", ""))
                state = self.load_board(filepath)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data=state,
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type in (ActionType.SAVE_BOARD, ActionType.SAVE_DOCUMENT):
                filepath = p.get("filepath", p.get("path"))
                self.save_board(filepath)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"saved": True, "filepath": filepath},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_SYMBOL:
                sch_path = self._ensure_sch_filepath()
                lib_id = p.get("lib_id", "")
                lib_name, sym_name = lib_id.split(":", 1) if ":" in lib_id else ("", lib_id)
                sym_uuid = add_symbol_to_schematic(
                    sch_path=sch_path,
                    lib_name=lib_name,
                    symbol_name=sym_name,
                    reference=p["reference"],
                    value=p.get("value", ""),
                    pos_x_mm=p["x"],
                    pos_y_mm=p["y"],
                    rotation=p.get("rotation", 0),
                    footprint=p.get("footprint", ""),
                )
                from ..schematic.pin_geometry import placed_pins
                with open(sch_path, encoding="utf-8") as f:
                    placement = placed_pins(f.read(), p["reference"], instance_id=sym_uuid)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": sym_uuid, **placement},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_WIRE:
                sch_path = self._ensure_sch_filepath()
                points = [p["start"], p["end"]]
                if any(isinstance(pt, dict) for pt in points):
                    from ..schematic.pin_geometry import placed_pins
                    with open(sch_path, encoding="utf-8") as f:
                        content = f.read()
                    for index, pt in enumerate(points):
                        if isinstance(pt, dict):
                            pins = placed_pins(content, pt["reference"], pt.get("unit"))["pins"]
                            if pt["pin"] not in pins:
                                raise ValueError(f"Cannot resolve {pt['reference']} pin {pt['pin']}")
                            points[index] = pins[pt["pin"]]
                if tuple(points[0]) == tuple(points[1]):
                    raise ValueError("Wire endpoints coincide")
                wire_uuid = add_wire_to_schematic(sch_path, *points)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": wire_uuid, "start": points[0], "end": points[1]},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.GET_SCHEMATIC_STATE:
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data=self.get_state("schematic"),
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_LABEL:
                sch_path = self._ensure_sch_filepath()
                label_uuid = add_label_to_schematic(
                    sch_path, str(p.get("text", "")),
                    float(p.get("x", 0)), float(p.get("y", 0)),
                    str(p.get("label_type", "local")), float(p.get("rotation", 0)),
                )
                return ActionResult(
                    action_id=action.action_id, success=True,
                    data={"uuid": label_uuid},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_BUS:
                sch_path = self._ensure_sch_filepath()
                bus_uuid = add_bus_to_schematic(
                    sch_path, tuple(p["start"]), tuple(p["end"])
                )
                return ActionResult(
                    action_id=action.action_id, success=True,
                    data={"uuid": bus_uuid},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.GET_SYMBOL_PINS:
                sch_path = self._ensure_sch_filepath()
                ref = p.get("reference", p.get("ref", ""))
                with open(sch_path, "r", encoding="utf-8") as f:
                    content = f.read()
                from ..schematic.pin_geometry import placed_pins
                placement = placed_pins(content, ref, p.get("unit"))
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data=placement,
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.ADD_JUNCTION:
                sch_path = self._ensure_sch_filepath()
                x = float(p.get("x", 0))
                y = float(p.get("y", 0))
                junc_uuid = add_junction_to_schematic(sch_path, x, y)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"uuid": junc_uuid, "x": x, "y": y},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.DELETE_SYMBOL:
                sch_path = self._ensure_sch_filepath()
                ref = p.get("reference", p.get("ref", ""))
                deleted = delete_symbol_from_schematic(sch_path, ref)
                if not deleted:
                    raise AgentError(category=ErrorCategory.MISSING_OBJECT, message=f"Symbol '{ref}' not found in schematic", target_object=ref)
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"reference": ref, "deleted": True},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.RUN_ERC:
                sch_path = self.sch_filepath
                if not sch_path or not os.path.isfile(sch_path):
                    raise ValueError("Open a saved schematic before running ERC")
                if "connections" in p or "profile" in p:
                    from pathlib import Path as FilePath
                    from ..schematic.circuit_intent import infer_sheet
                    from ..schematic.wire_repair import verify_copy
                    if "profile" in p and "connections" in p:
                        raise ValueError("Choose either profile or connections")
                    connections = (infer_sheet(p["profile"], FilePath(sch_path))
                                   if "profile" in p else p["connections"])
                    preview = verify_copy(sch_path, connections)
                    issues = preview.pop("original_issues")
                    data = {"violations": issues, "violations_count": len(issues),
                            "footprint_review": preview["footprint_review"],
                            "repair_preview": preview}
                else:
                    from ..verification.kicad_checks import run_check
                    data = run_check(sch_path, "erc")
                return ActionResult(
                    action_id=action.action_id, success=True, data=data,
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type in (ActionType.CHECK_CONNECTIVITY, ActionType.VERIFY_CONNECTIVITY):
                sch_path = self._ensure_sch_filepath()
                from ..schematic.pin_geometry import endpoint_report
                with open(sch_path, "r", encoding="utf-8") as f:
                    rpt = endpoint_report(f.read())
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data=rpt,
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            elif action.action_type == ActionType.SEARCH_SYMBOLS:
                query = p.get("query", "").lower()
                symbols_dir = get_kicad_symbols_dir()
                results = []
                if os.path.exists(symbols_dir):
                    for fname in os.listdir(symbols_dir):
                        if fname.endswith(".kicad_sym"):
                            lib_name = fname[:-10]
                            try:
                                with open(os.path.join(symbols_dir, fname), "r", encoding="utf-8", errors="ignore") as lf:
                                    for line in lf:
                                        if "(symbol " in line:
                                            m_sym = re.search(r'\(symbol\s+"([^"]+)"', line)
                                            if m_sym and query in m_sym.group(1).lower():
                                                results.append(f"{lib_name}:{m_sym.group(1)}")
                                                if len(results) >= 20:
                                                    break
                            except Exception:
                                pass
                        if len(results) >= 20:
                            break
                return ActionResult(
                    action_id=action.action_id,
                    success=True,
                    data={"matches": results, "count": len(results)},
                    execution_time_ms=(time.time() - t0) * 1000,
                    backend_used=self.name,
                )

            else:
                raise AgentError(
                    category=ErrorCategory.INVALID_ACTION,
                    message=f"SexprBackend does not support action {action.action_type}",
                )

        except Exception as e:
            err = e if isinstance(e, AgentError) else AgentError(
                category=ErrorCategory.API_ERROR,
                message=str(e),
                operation=action.action_type.value,
            )
            return ActionResult(
                action_id=action.action_id,
                success=False,
                error=err,
                execution_time_ms=(time.time() - t0) * 1000,
                backend_used=self.name,
            )
