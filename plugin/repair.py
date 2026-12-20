"""Verified, single-sheet wire edits. No editor or wx objects on worker threads."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import uuid

from .inspection import cli_binary, run
from .visual_model import schematic_index, load_sheet
from .kicad_agent.backends.sexpr import parse_sexp
from .kicad_agent.schematic.sexpr_summary import children_of, find_child, property_value, unquote
from .kicad_agent.schematic.net_guard import field, read_nets, validate_changes


@dataclass(frozen=True)
class Change:
    title: str
    points: tuple
    pair: tuple = ()
    net: str = ""
    remove: tuple = ()


@dataclass
class Plan:
    pcb: Path
    source: dict
    choices: list
    before: list
    tree: list


@dataclass
class Preview:
    plan: Plan
    edits: tuple
    candidate: bytes
    after: list
    verified_tree: list
    images: tuple


def digest(content):
    return hashlib.sha256(content).hexdigest()


def files(pcb):
    return [pcb.with_suffix(s) for s in (".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_dru")] + [
        pcb.parent / "sym-lib-table", pcb.parent / "fp-lib-table"]


def capture(pcb):
    result = {}
    for path in files(pcb):
        if path.is_symlink():
            raise ValueError("Linked project files cannot be repaired.")
        if path.is_file():
            result[path.name] = path.read_bytes()
    if not all(p.name in result for p in files(pcb)[:2]):
        raise ValueError("Save a same-name board and root schematic first.")
    return result


def write_copy(directory, data):
    for name, content in data.items():
        (directory/name).write_bytes(content)


def wire_spans(text):
    """Preserve all text outside explicitly matched top-level wires, including comments."""
    depth = 0
    start = None
    for m in re.finditer(r'"(?:\\.|[^"\\])*"|;[^\n]*|[()]', text):
        if m[0] == "(":
            if depth == 1 and re.match(r"\(\s*wire\s", text[m.start():m.start()+24]):
                start = m.start()
            depth += 1
        elif m[0] == ")":
            depth -= 1
            if depth == 1 and start is not None:
                yield start,m.end(),parse_sexp(text[start:m.end()])
                start = None
    if depth or start is not None:
        raise ValueError("Invalid schematic structure")


def discover(text, pcb_text, tree, rows):
    if children_of(parse_sexp(text), "sheet"):
        raise ValueError("Automatic edits currently support single-sheet projects only.")
    choices, seen = [], {}
    ids = Counter(re.findall(r'\(uuid\s+"?([0-9a-fA-F-]+)',text))
    for start,end,node in wire_spans(text):
        pts = children_of(find_child(node,"pts") or [], "xy")
        uid = field(node,"uuid")
        if len(pts)!=2 or not uid or ids[uid]!=1:
            continue
        points = tuple(sorted((float(p[1]),float(p[2])) for p in pts))
        if points[0]==points[1] or any(not isinstance(x,list) or x[0] not in ("pts","stroke","uuid") for x in node[1:]):
            continue
        key = (points,repr(find_child(node,"stroke")))
        if key in seen and text.count(uid)==1:
            choices.append(Change("Remove duplicate wire at "+str(points[0]),points,remove=(start,end)))
        else:
            seen[key] = uid

    open_pins = set()
    for issue in rows:
        if issue.source=="ERC" and issue.rule=="pin_not_connected" and issue.severity=="error":
            for item in issue.items:
                m = re.match(r"Symbol (\S+) Pin (\S+) ",item.get("description",""))
                if m:
                    open_pins.add(m.groups())
    if len(open_pins)<2:
        return choices
    diagram = schematic_index(text)
    nets = read_nets(tree)
    board = parse_sexp(pcb_text)
    pairs = defaultdict(list)
    counts = Counter()
    for footprint in children_of(board,"footprint"):
        ref = property_value(footprint,"Reference")
        for pad in children_of(footprint,"pad"):
            pin = (ref,unquote(pad[1]))
            counts[pin] += 1
            n = find_child(pad,"net")
            if n:
                pairs[unquote(n[-1])].append(pin)
    for net, group in pairs.items():
        if not net.startswith("Net-(") or len(group)!=2 or len(set(group))!=2:
            continue
        if any(p not in open_pins or nets.get(p)!={p} or counts[p]!=1 or
               len(diagram.refs[p[0]])!=1 or len(diagram.pins[p])!=1 for p in group):
            continue
        points = tuple(diagram.pins[p][0] for p in group)
        (x,y),(u,v) = points
        if (x==u)==(y==v) or max(abs(x-u),abs(y-v))>25.4:
            continue
        if any(pt in segment for segment in diagram.wires for pt in points):
            continue
        if not all(sum(pt in value for value in diagram.pins.values())==1 for pt in points):
            continue
        choices.append(Change("Join "+"  ↔  ".join(".".join(p) for p in group),points,tuple(group),net))
    return choices


def modified(original, changes):
    text = original.decode("utf8")
    for start,end in sorted([c.remove for c in changes if c.remove], reverse=True):
        text = text[:start]+text[end:]
    for change in changes:
        if change.pair:
            pts = " ".join(f"(xy {x} {y})" for x,y in change.points)
            segment = f'(wire (pts {pts}) (stroke (width 0) (type default)) (uuid "{uuid.uuid4()}"))'
            pos = text.rfind(")")
            text = text[:pos]+segment+"\n"+text[pos:]
    return text.encode("utf8")


def netlist(sch):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)/"project.net"
        cmd = [cli_binary(),"sch","export","netlist","-o",str(out),str(sch)]
        subprocess.run(cmd,check=True,timeout=180,capture_output=True,
                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        return parse_sexp(out.read_text(encoding="utf8"))


def inspect(pcb):
    sch = pcb.with_suffix(".kicad_sch")
    stop = threading.Event()
    tree = netlist(sch)
    rows = run(sch,"ERC",False,stop)
    return tree, rows + run(pcb,"DRC",True,stop)


def analyze(pcb):
    pcb = Path(pcb)
    source = capture(pcb)
    sch = pcb.with_suffix(".kicad_sch")
    with tempfile.TemporaryDirectory() as tmp:
        write_copy(Path(tmp),source)
        tree,rows = inspect(Path(tmp)/pcb.name)
    choices = discover(source[sch.name].decode("utf8"),source[pcb.name].decode("utf8"),tree,rows)
    return Plan(pcb,source,choices,rows,tree)


def names(tree):
    result = {}
    for n in children_of(find_child(tree,"nets") or [],"net"):
        pins = frozenset((field(p,"ref"),field(p,"pin")) for p in children_of(n,"node"))
        if pins:
            result[pins] = field(n,"name")
    return result


def signatures(rows):
    return Counter((r.source,r.severity,r.rule,r.sheet,r.description,
                    tuple(sorted((p.get("uuid",""),p.get("description","")) for p in r.items))) for r in rows)


def validate(plan, edits, tree, rows):
    pairs = [c.pair for c in edits if c.pair]
    validate_changes(read_nets(plan.tree),read_nets(tree),pairs)
    expected = names(plan.tree)
    for c in edits:
        if c.pair:
            for p in c.pair:
                if not expected.pop(frozenset([p]),"").startswith("unconnected-("):
                    raise ValueError("An endpoint is not an unnamed, isolated pin.")
            expected[frozenset(c.pair)] = c.net
    if expected!=names(tree):
        raise ValueError("A net name or membership differs from the approved change.")
    if signatures(rows)-signatures(plan.before):
        raise ValueError("KiCad found a new issue. Repair blocked.")
    def errors(issues):
        return sum(r.source=="ERC" and r.severity=="error" for r in issues)
    if errors(plan.before)-errors(rows)<2*len(pairs):
        raise ValueError("Both open-pin errors must disappear for each join.")


def preview(plan, selected, images=True):
    edits = tuple(selected)
    if not edits or len(set(edits))!=len(edits) or not set(edits)<=set(plan.choices):
        raise ValueError("Select distinct repair candidates first.")
    if capture(plan.pcb)!=plan.source:
        raise ValueError("Project changed. Analyze again.")
    sch = plan.pcb.with_suffix(".kicad_sch")
    candidate = modified(plan.source[sch.name],edits)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        write_copy(root,plan.source)
        path = root/sch.name
        original_svg = load_sheet(path).svg if images else ""
        path.write_bytes(candidate)
        tree,rows = inspect(root/plan.pcb.name)
        validate(plan,edits,tree,rows)
        final_svg = load_sheet(path).svg if images else ""
    return Preview(plan,edits,candidate,rows,tree,(original_svg,final_svg))


def history(pcb, root=None):
    base = Path(root or os.getenv("LOCALAPPDATA") or Path.home())/"KiCadAgent"/"InspectorHistory"
    return base/digest(os.path.normcase(str(pcb.resolve())).encode())


def hashes(data):
    return {k:digest(v) for k,v in data.items()}


def snapshot(pcb, data, target, title, root):
    folder = history(pcb,root)/(datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+uuid.uuid4().hex[:6])
    folder.mkdir(parents=True)
    write_copy(folder,data)
    meta = dict(project=str(pcb), before=hashes(data), after=hashes(target), action=title)
    (folder/"meta.json").write_text(json.dumps(meta,indent=2),encoding="utf8")
    if capture(folder/pcb.name)!=data:
        raise ValueError("Backup verification failed.")
    return folder


def replace(pcb, expected, target):
    path = pcb.with_suffix(".kicad_sch")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp = Path(f.name)
    try:
        with tmp.open("wb") as f:
            f.write(target[path.name])
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(path,tmp)
        if capture(pcb)!=expected:
            raise ValueError("Saved project changed. Analyze again.")
        if any((path.parent/name).exists() for name in (
                "~"+path.name+".lck","#"+path.name+"#","_autosave-"+path.name)):
            raise ValueError("Save and close Schematic Editor before writing.")
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def commit(pcb, source, target, title, verify, root):
    if capture(pcb)!=source:
        raise ValueError("Saved project changed. Analyze again.")
    folder = snapshot(pcb,source,target,title,root)
    replace(pcb,source,target)
    try:
        saved = capture(pcb)
        if saved!=target:
            raise ValueError("Files changed during save.")
        with tempfile.TemporaryDirectory() as d:
            write_copy(Path(d),saved)
            tree, rows = inspect(Path(d)/pcb.name)
            verify(tree,rows)
        if capture(pcb)!=target:
            raise ValueError("Files changed during verification.")
        (folder/"verified").touch()
    except Exception as exc:
        try:
            replace(pcb,target,source)
        except Exception as conflict:
            raise RuntimeError(f"Check failed. Automatic rollback blocked ({conflict}). Backup at {folder}") from exc
        raise RuntimeError(f"Verification failed. Original restored. {exc}") from exc
    return folder


def apply(result, root=None):
    plan = result.plan
    def verify(tree, rows):
        validate(plan,result.edits,tree,rows)
        if signatures(rows)!=signatures(result.after):
            raise ValueError("Saved checks differ from preview.")
    target = plan.source.copy()
    target[plan.pcb.with_suffix(".kicad_sch").name] = result.candidate
    return commit(plan.pcb,plan.source,target,[e.title for e in result.edits],verify,root)


def latest(pcb, root=None):
    for marker in sorted(history(pcb,root).glob("*/verified"),reverse=True):
        folder = marker.parent
        meta = json.loads((folder/"meta.json").read_text(encoding="utf8"))
        if meta.get("action")=="Undo":
            break
        return folder,meta
    raise ValueError("No recent repair available to undo.")


def undo(pcb, root=None):
    folder,meta = latest(pcb,root)
    current = capture(pcb)
    original = capture(folder/pcb.name)
    if hashes(current)!=meta["after"] or hashes(original)!=meta["before"]:
        raise ValueError("Project or backup changed. Undo blocked.")
    return commit(pcb,current,original,"Undo",lambda tree,rows: None,root)

