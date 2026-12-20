"""Geometry for the Inspector. Only immutable values cross the editor/worker boundary."""
from collections import defaultdict
from dataclasses import dataclass, field
from math import cos, sin, radians
from pathlib import Path
import re
import subprocess
import tempfile

from .inspection import cli_binary


def bounds(points, margin=0):
    if not points:
        return None
    xs, ys = zip(*points)
    return min(xs)-margin, min(ys)-margin, max(xs)+margin, max(ys)+margin


@dataclass
class Sheet:
    svg: str = ""
    by_id: dict = field(default_factory=dict)
    refs: dict = field(default_factory=lambda: defaultdict(list))
    pins: dict = field(default_factory=lambda: defaultdict(list))
    wires: list = field(default_factory=list)
    extent: tuple = (0, 0, 297, 210)

    def markers(self, issue, refs):
        found = []
        if issue and issue.source == "ERC":
            if issue.sheet not in ("", "/"):
                return []
            for item in issue.items:
                pts = self.by_id.get(item.get("uuid"))
                if pts:
                    found.append(pts)
        if not found:
            for ref in refs:
                if len(self.refs.get(ref, [])) == 1:
                    found.append(self.refs[ref])
        return found

    def path(self, members):
        # Start at exact pad-to-pin matches. Follow shared endpoints only;
        # an intersection without a vertex is not evidence of a connection.
        seeds = {p for member in members for p in self.pins.get(member, [])}
        edges = defaultdict(set)
        for a, b in self.wires:
            edges[a].add(b)
            edges[b].add(a)
        seen = set(seeds)
        stack = list(seeds)
        while stack:
            start = stack.pop()
            for other in edges[start] - seen:
                seen.add(other)
                stack.append(other)
        return seeds, [(a,b) for a,b in self.wires if a in seen and b in seen]


def schematic_index(text):
    from .kicad_agent.backends.sexpr import parse_sexp
    from .kicad_agent.schematic.sexpr_summary import (
        at_rotation, at_xy, children_of, find_child, property_value, unquote, uuid_of)
    from .kicad_agent.schematic.pin_geometry import unit_pin_positions
    root = parse_sexp(text)
    data = Sheet()
    defs = {unquote(x[1]): x for x in children_of(find_child(root,"lib_symbols") or [], "symbol")}
    def point(x,y):
        return round(float(x), 4), round(float(y), 4)
    for item in root:
        if not isinstance(item, list) or not item:
            continue
        kind = item[0]
        uid = uuid_of(item)
        if kind == "wire":
            pts = [point(*xy[1:3]) for xy in children_of(find_child(item,"pts") or [],"xy")]
            data.wires.extend(zip(pts, pts[1:]))
            if uid:
                data.by_id[uid] = pts
        elif kind == "symbol":
            x,y = point(*at_xy(item))
            ref = property_value(item, "Reference")
            data.refs[ref].append((x,y))
            if uid:
                data.by_id[uid] = [(x,y)]
            lib = unquote((find_child(item,"lib_id") or [None,''])[1])
            unit = int((find_child(item,"unit") or [None,1])[1])
            tips = unit_pin_positions(defs.get(lib, []), unit)
            angle = radians(at_rotation(item))
            mirror = find_child(item,"mirror")
            for pin in children_of(item,"pin"):
                num = unquote(pin[1])
                pos = None
                if num in tips and not mirror:
                    a,b = tips[num]
                    pos = point(x+a*cos(angle)-b*sin(angle), y-a*sin(angle)-b*cos(angle))
                    data.pins[ref,num].append(pos)
                if uuid_of(pin) and pos:
                    data.by_id[uuid_of(pin)] = [pos]
        elif kind in ("junction","label","global_label","hierarchical_label","no_connect") and uid:
            data.by_id[uid] = [point(*at_xy(item))]
    data.extent = bounds([p for values in data.by_id.values() for p in values], 9) or data.extent
    return data


def load_sheet(path):
    text = path.read_text(encoding="utf8")
    data = schematic_index(text)
    with tempfile.TemporaryDirectory(prefix="inspector-sheet-") as d:
        args = [cli_binary(),"sch","export","svg","--pages","1","--exclude-drawing-sheet",
                "-o",d,str(path)]
        job = subprocess.run(args, capture_output=True, timeout=90,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        files = list(Path(d).glob("*.svg"))
        if job.returncode or len(files)!=1:
            raise ValueError("KiCad could not export schematic page 1")
        data.svg = files[0].read_text(encoding="utf8")
    return data


def viewport(svg, width, height, box):
    """Render just the visible rectangle at display resolution."""
    x,y,w,h = box
    attrs = f'width="{width}px" height="{height}px" viewBox="{x} {y} {w} {h}"'
    result, count = re.subn(r'width="[^"]+"\s+height="[^"]+"\s+viewBox="[^"]+"',attrs,svg,count=1)
    if not count:
        raise ValueError("Missing KiCad SVG viewport")
    return result.encode("utf8")


def xy(v):
    return v.x / 1e6, v.y / 1e6


def rect(item):
    box = item.GetBoundingBox(False) if hasattr(item, "GetReference") else item.GetBoundingBox()
    return box.GetX()/1e6,box.GetY()/1e6,box.GetRight()/1e6,box.GetBottom()/1e6


class BoardView:
    """Snapshot of front/back and internal layer copper geometry. No retained SWIG objects."""
    def __init__(self, board, pcbnew):
        self.parts = {}
        self.tracks, self.pads, self.vias = [], [], []
        self.members = defaultdict(list)
        self.locations = {}
        self.nets = {}
        self.refs = {}
        rect_bounds = []
        for f in board.GetFootprints():
            ref = f.GetReference()
            uid = f.m_Uuid.AsString()
            # Use pad envelopes. Some imports have graphic primitives far outside the board.
            pads = list(f.Pads())
            box = bounds([p for pad in pads for p in (rect(pad)[:2],rect(pad)[2:])], 1.1) or rect(f)
            self.parts[uid] = ref,box
            self.locations[uid] = box
            self.refs[uid] = ref
            rect_bounds.extend((box[:2],box[2:]))
            for pad in pads:
                key = pad.m_Uuid.AsString()
                net = pad.GetNetname()
                self.refs[key] = ref
                self.locations[key] = rect(pad)
                self.nets[key] = net
                self.pads.append((key,xy(pad.GetPosition()),xy(pad.GetSize()),net,ref,pad.GetNumber()))
                if net:
                    self.members[net].append((ref,pad.GetNumber()))
        for track in board.GetTracks():
            uid, net = track.m_Uuid.AsString(), track.GetNetname()
            self.locations[uid] = rect(track)
            self.nets[uid] = net
            if isinstance(track,pcbnew.PCB_VIA):
                self.vias.append((xy(track.GetPosition()),net))
            else:
                pts = [xy(track.GetStart()),xy(track.GetEnd())]
                if isinstance(track,pcbnew.PCB_ARC):
                    pts.insert(1,xy(track.GetMid()))
                rect_bounds.extend(pts)
                self.tracks.append((pts,track.GetWidth()/1e6,track.GetLayer(),net))
        self.outline = []
        for shape in board.GetDrawings():
            if shape.GetLayer()!=pcbnew.Edge_Cuts or not hasattr(shape,"GetShape"):
                continue
            a,b = xy(shape.GetStart()), xy(shape.GetEnd())
            if shape.GetShape()==pcbnew.SHAPE_T_RECT:
                self.outline.append([a,(b[0],a[1]),b,(a[0],b[1]),a])
            elif shape.GetShape()==pcbnew.SHAPE_T_SEGMENT:
                self.outline.append([a,b])
            else:
                continue
            rect_bounds.extend([a,b])
        self.extent = bounds(rect_bounds,3) or (0,0,100,100)

