"""Constrained TI 78xx TO-220 module with netlist-driven two-layer through-hole layout."""
import json
import uuid
from pathlib import Path
import tempfile
import shutil
from ..backends import sexpr as io
from ..schematic.checked_repair import export, read_nets, footprint_issues
from ..schematic.component_data import reference, compatibility, TI
from ..schematic.sexpr_summary import children_of, find_child, uuid_of
from ..verification.kicad_checks import run_check

HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
CAP = "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm"
PARTS = {
    "J1": ("Connector_Generic:Conn_01x02", "VIN", HEADER, 71.12, 76.2),
    "C1": ("Device:C", "220n", CAP, 81.28, 81.28),
    "U1": ("Regulator_Linear:LM7805_TO220", "LM7805", "Package_TO_SOT_THT:TO-220-3_Vertical", 101.6, 71.12),
    "C2": ("Device:C", "100n", CAP, 121.92, 81.28),
    "J2": ("Connector_Generic:Conn_01x02", "5V OUT", HEADER, 142.24, 71.12),
}
GROUPS = {"VIN": [("J1","1"), ("C1","1"), ("U1","1")],
          "GND": [(ref, "2") for ref in PARTS],
          "VOUT": [("U1","3"), ("C2","1"), ("J2","1")]}


def parts_for(spec):
    parts = PARTS.copy()
    parts["U1"] = (f"Regulator_Linear:{spec['part']}_TO220", spec["part"], *PARTS["U1"][2:])
    parts["J2"] = (PARTS["J2"][0], f"{spec['nominal_v']}V OUT", *PARTS["J2"][2:])
    return parts


def design(input_v=9, load_ma=50, part="LM7805"):
    spec = reference(part)
    check = compatibility([input_v, input_v], spec["input_v"], 100, load_ma, "dc", "dc")
    if check["result"] == "incompatible" or load_ma < 5 or input_v > spec["nominal_v"]+7:
        raise ValueError(f"Review template accepts {spec['input_v'][0]} to {spec['nominal_v']+7} V DC and 5 to 100 mA")
    return {"reference": spec, "input_v": input_v, "load_ma": load_ma,
            "nominal_load_loss_w": round((input_v - spec["nominal_v"])*load_ma/1000, 4),
            "limitations": "Review thermal rise, source tolerance, capacitor ratings and protection before use. No input protection.",
            "parts": {ref: {"symbol": row[0], "value": row[1], "footprint": row[2]} for ref,row in parts_for(spec).items()},
            "nets": {net: [".".join(p) for p in pins] for net,pins in GROUPS.items()}}


def schematic(path, part="LM7805"):
    io.KiCad10SchematicWriter(str(path)).save()
    ids = {}
    for ref, (lib, value, footprint, x, y) in parts_for(reference(part)).items():
        ids[ref] = io.add_symbol_to_schematic(str(path), *lib.split(":"), ref, value, x, y, footprint)
    for index, y in enumerate([71.12, 93.98], 1):
        io.add_symbol_to_schematic(str(path), "power", "PWR_FLAG", f"#FLG0{index}", "PWR_FLAG", 76.2, y)
    def line(*points):
        for a, b in zip(points, points[1:]):
            io.add_wire_to_schematic(str(path), a, b)
    line((66.04,76.2),(60.96,76.2),(60.96,71.12),(76.2,71.12),(81.28,71.12),(93.98,71.12))
    line((109.22,71.12),(121.92,71.12),(137.16,71.12))
    line(*[(x,93.98) for x in (66.04,76.2,81.28,101.6,121.92,137.16)])
    for x, y in [(66.04,78.74),(81.28,85.09),(101.6,78.74),(121.92,85.09),(137.16,73.66)]:
        line((x,y),(x,93.98))
    for x in (81.28,121.92):
        line((x,71.12),(x,77.47))
    for y, xs in [(71.12,[76.2,81.28,121.92]), (93.98,[76.2,81.28,101.6,121.92])]:
        for x in xs:
            io.add_junction_to_schematic(str(path),x,y)
    for name,x,y in [("VIN",60.96,71.12),("VOUT",121.92,71.12),("GND",101.6,93.98)]:
        io.add_label_to_schematic(str(path), name, x, y)
    doc = io.parse_sexp(path.read_text(encoding="utf8"))
    for node in children_of(doc,"symbol"):
        for prop in children_of(node,"property"):
            if prop[1] in ('"Reference"', '"Value"'):
                at = find_child(prop, "at")
                if uuid_of(node) == ids["U1"]:
                    at[1:3] = ["98.0", "62.23" if prop[1] == '"Reference"' else "64.77"]
                if uuid_of(node) not in ids.values():
                    prop.append(["hide", "yes"])
            if prop[1] == '"Description"':
                prop[2] = '""'
            if prop[1] == '"Datasheet"':
                prop[2] = f'"{TI}"' if uuid_of(node) == ids["U1"] else '""'
    path.write_text(io.format_sexp(doc), encoding="utf8")
    return ids


def layout(path, tree, ids, width=40, part="LM7805"):
    if type(width) not in (float,int) or not 36 <= width <= 70:
        raise ValueError("Width must be 36 to 70 mm")
    nets = read_nets(tree)
    expect = {pin:frozenset(group) for group in GROUPS.values() for pin in group}
    if nets != expect:
        raise ValueError(f"Actual schematic differs from design: {nets}")
    issues = footprint_issues(tree)
    if issues:
        raise ValueError(f"Footprint mismatch: {issues}")
    parts = parts_for(reference(part))
    codes = {name:i for i,name in enumerate(GROUPS,1)}
    path.write_text('''(kicad_pcb (version 20260206) (generator "pcbnew")
      (general (thickness 1.6)) (paper "A4")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal)
       (36 "B.SilkS" user "B.Silkscreen") (37 "F.SilkS" user "F.Silkscreen")
       (38 "B.Mask" user) (39 "F.Mask" user) (44 "Edge.Cuts" user)
       (46 "B.CrtYd" user "B.Courtyard") (47 "F.CrtYd" user "F.Courtyard")
       (48 "B.Fab" user) (49 "F.Fab" user))
      (net 0 "")''' + "".join(f' (net {num} "/{name}")' for name,num in codes.items()) + ')',encoding="utf8")
    left, mid = 100, 100 + width/2
    io.add_board_outline_to_pcb(str(path),left,70,width,26)
    positions = {"J1": (left+3,85), "J2": (left+width-3,85), "U1": (mid-2.54,79),
                 "C1": (mid-9,85), "C2": (mid+3,85)}
    pads = {}
    for ref,(x,y) in positions.items():
        _, value, footprint, *_ = parts[ref]
        mapping = {n:(codes[name], "/"+name) for name, group in GROUPS.items() for r,n in group if ref==r}
        mod = io.load_footprint_mod(*footprint.split(":"))
        for pad in children_of(mod,"pad"):
            at = find_child(pad,"at")
            pads[ref,pad[1].strip('"')] = (round(x+float(at[1]),4),round(y+float(at[2]),4))
        io.add_footprint_to_pcb(str(path),footprint,ref,value,x,y,pad_nets=mapping)
    # Route branches and split the trunk at each pad projection. Through-hole pads link layers.
    for name, nodes in GROUPS.items():
        level = 91 if name=="GND" else 82
        layer = "B.Cu" if name=="GND" else "F.Cu"
        points = sorted(pads[node] for node in nodes)
        segments = [((x,y),(x,level)) for x,y in points]
        xs = sorted({x for x,y in points})
        segments.extend(((a,level),(b,level)) for a,b in zip(xs,xs[1:]))
        for a,b in segments:
            io.add_track_to_pcb(str(path),a,b,0.5,layer,codes[name])
    pcb = io.parse_sexp(path.read_text(encoding="utf8"))
    nominal = reference(part)["nominal_v"]
    markings = [("IN +",left+3,81.0), (f"{nominal}V +",left+width-3.7,81.0),
                ("GND",left+3,91.4), ("GND",left+width-3,91.4),
                (f"{part}    /    {nominal}V DC",mid,93.2)]
    for label,x,y in markings:
        pcb.append(["gr_text", f'"{label}"', ["at",str(x),str(y), "0"],
                    ["layer", '"F.SilkS"'],["uuid", f'"{uuid.uuid4()}"'],
                    ["effects", ["font", ["size","0.9","0.9"], ["thickness","0.16"]]]])
    sch = io.parse_sexp(path.with_suffix(".kicad_sch").read_text(encoding="utf8"))
    for fp in children_of(pcb,"footprint"):
        ref = next(prop[2].strip('"') for prop in children_of(fp,"property") if prop[1]=='"Reference"')
        if ref == "U1":
            fp.append(["property", '"Datasheet"', f'"{TI}"', ["at","0","0","0"],
                       ["layer", '"F.Fab"'], ["hide","yes"],
                       ["effects", ["font", ["size","1","1"], ["thickness","0.15"]]]])
        fp.append(["path", f'"/{uuid_of(sch)}/{ids[ref]}"'])
    path.write_text(io.format_sexp(pcb),encoding="utf8")
    return positions


def build(destination, part="LM7805", input_v=9, load_ma=50, width=40):
    """Generate and verify a fresh review project. Never edit an existing project."""
    plan = design(input_v, load_ma, part)
    part = plan["reference"]["part"]
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        sch = folder / "regulator.kicad_sch"
        pcb = sch.with_suffix(".kicad_pcb")
        sch.with_suffix(".kicad_pro").write_text("{}", encoding="utf8")
        ids = schematic(sch, part)
        tree = export(sch)
        positions = layout(pcb, tree, ids, width, part)
        erc = run_check(sch, "erc")
        drc = run_check(pcb, "drc", parity=True)
        if erc["violations"] or drc["status"] != "clean":
            raise ValueError(f"Design failed checks: {str(erc)[:600]} {str(drc)[:800]}")
        plan.update(placements_mm=positions, board_mm=[width,26], erc=erc, drc=drc)
        (folder/"review.json").write_text(json.dumps(plan,indent=2), encoding="utf8")
        destination.mkdir()
        for name in ("regulator.kicad_sch", "regulator.kicad_pcb", "regulator.kicad_pro", "review.json"):
            shutil.copyfile(folder / name, destination / name)
    return dict(plan, directory=str(destination))
