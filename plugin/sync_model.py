"""Compare saved designs and stage explicitly chosen value edits on a new copy."""
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
import tempfile
import uuid

from . import repair as r
from .inspection import fingerprint


@dataclass(frozen=True)
class Difference:
    ref: str
    kind: str
    schematic: str
    board: str
    pin: str = ""
    editable: bool = False


@dataclass
class Comparison:
    pcb: Path
    stamp: dict
    source: dict
    tree: list
    rows: list
    count: int
    nets: int
    single: bool


def compare(tree,board,sch):
    symbols = defaultdict(list)
    components = defaultdict(list)
    footprints = defaultdict(list)
    for obj in r.children_of(sch,"symbol"):
        symbols[r.property_value(obj,"Reference")].append(obj)
    for comp in r.children_of(r.find_child(tree,"components") or [],"comp"):
        components[r.field(comp,"ref")].append(comp)
    for fp in r.children_of(board,"footprint"):
        footprints[r.property_value(fp,"Reference")].append(fp)
    single = not r.children_of(sch,"sheet")
    netmap = {}
    codes = {n[1]:r.unquote(n[2]) for n in r.children_of(board,"net") if len(n)==3}
    nets = r.children_of(r.find_child(tree,"nets") or [],"net")
    for n in nets:
        for p in r.children_of(n,"node"):
            netmap[r.field(p,"ref"),r.field(p,"pin")] = r.field(n,"name")
    rows = []
    refs = set(components)|set(footprints)
    for ref in sorted(refs):
        a,b = components[ref],footprints[ref]
        if len(a)>1 or len(b)>1 or not ref:
            rows.append(Difference(ref,"Ambiguous",str(len(a)),str(len(b))))
            continue
        value = r.field(a[0],"value") if a else "Missing"
        current = r.property_value(b[0],"Value") if b else "Missing"
        if not a or not b:
            rows.append(Difference(ref,"Component",value,current))
            continue
        comp,fp = a[0],b[0]
        footprint,lib = r.field(comp,"footprint"),r.unquote(fp[1])
        if footprint!=lib:
            rows.append(Difference(ref,"Footprint",footprint,lib))
        sym = symbols[ref][0] if len(symbols[ref])==1 else None
        uid = r.field(sym,"uuid") if sym else ""
        link = r.field(fp,"path").split("/")[-1]
        if single and uid and uid!=link:
            rows.append(Difference(ref,"Symbol link",uid,link))
        if value!=current:
            allowed = bool(single and uid and uid==link==r.field(comp,"tstamps")
                           and footprint and footprint==lib and r.property_value(sym,"Value")==value
                           and re.fullmatch(r"[a-zA-Z]+\d+",ref)
                           and all(re.fullmatch(r'[^"\\$\x00-\x1f]{1,160}',v) for v in (value,current)))
            rows.append(Difference(ref,"Value",value,current,editable=allowed))
        pads = defaultdict(set)
        for pad in r.children_of(fp,"pad"):
            num = r.unquote(pad[1])
            if not num:
                continue
            n = r.find_child(pad,"net")
            net = r.unquote(n[-1]) if n and len(n)>1 else ""
            if n and len(n)==2 and not n[1].startswith('"'):
                net = codes.get(n[1],"" if n[1]=="0" else net)
            pads[num].add(net)
        pins = {pin for ref2,pin in netmap if ref2==ref}
        for num in sorted(pins|set(pads)):
            expected = netmap.get((ref,num),"")
            if pads.get(num)!={expected}:
                actual = ", ".join(sorted(v or "(none)" for v in pads[num])) or "Missing pad"
                rows.append(Difference(ref,"Pin net",expected or "(none)",actual,num))
    return rows,len(refs),len(nets),single


def analyze(pcb):
    stamp = fingerprint(pcb)
    source = r.capture(pcb)
    sch = pcb.with_suffix(".kicad_sch")
    tree = r.netlist(sch)
    data = compare(tree,r.parse_sexp(source[pcb.name].decode()),r.parse_sexp(source[sch.name].decode()))
    if stamp!=fingerprint(pcb) or r.capture(pcb)!=source:
        raise ValueError("Saved design changed during comparison. Reopen Sync.")
    return Comparison(pcb,stamp,source,tree,*data)


def patch_values(content,tag,changes):
    """Replace only quoted Value tokens in matching root objects. Preserve formatting."""
    if not changes:
        return content
    text = content.decode()
    stack,spans = [],{}
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|;[^\n]*|[()]|[^\s()";]+',text):
        item = token[0]
        if item.startswith(";"):
            continue
        if item=="(":
            stack.append(([],{}))
        elif item==")":
            atoms,props = stack.pop()
            if len(stack)==2 and len(atoms)>=3 and atoms[0][0]=="property":
                key = r.unquote(atoms[1][0])
                if key in ("Reference","Value"):
                    stack[-1][1].setdefault(key,[]).append(atoms[2])
            if len(stack)==1 and atoms and atoms[0][0]==tag:
                refs = props.get("Reference",[])
                if len(refs)!=1:
                    continue
                ref = r.unquote(refs[0][0])
                if ref not in changes:
                    continue
                if ref in spans or len(props.get("Value",[]))!=1:
                    raise ValueError("Ambiguous value for "+ref)
                old,new = changes[ref]
                target = props["Value"][0]
                if target[0]!='"'+old+'"' or re.search(r'["\\$\x00-\x1f]',new):
                    raise ValueError("Unsupported value for "+ref)
                spans[ref] = (target.start(),target.end(),'"'+new+'"')
        elif stack and len(stack[-1][0])<3:
            stack[-1][0].append(token)
    if stack or spans.keys()!=changes.keys():
        raise ValueError("Could not uniquely match every selected value.")
    for start,end,new in sorted(spans.values(),reverse=True):
        text = text[:start]+new+text[end:]
    return text.encode()


def stage(plan,choices):
    if not choices or not plan.single:
        raise ValueError("Select at least one eligible single-sheet value.")
    board,sch = {},{}
    for row,direction in choices.items():
        if not row.editable or row not in plan.rows or direction not in ("PCB","Schematic"):
            raise ValueError("Unsupported change.")
        if direction=="PCB":
            sch[row.ref] = (row.schematic,row.board)
        else:
            board[row.ref] = (row.board,row.schematic)
    files = plan.source.copy()
    name = plan.pcb.with_suffix(".kicad_sch").name
    files[name] = patch_values(files[name],"symbol",sch)
    files[plan.pcb.name] = patch_values(files[plan.pcb.name],"footprint",board)
    return files


def fresh(plan):
    if fingerprint(plan.pcb)!=plan.stamp or r.capture(plan.pcb)!=plan.source:
        raise ValueError("Saved design changed. Reopen Sync and compare again.")


def verify(plan,choices):
    fresh(plan)
    candidate = stage(plan,choices)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        r.write_copy(root,plan.source)
        path = root/plan.pcb.name
        before,issues = r.inspect(path)
        r.write_copy(root,candidate)
        after,checked = r.inspect(path)
        updated = compare(after,r.parse_sexp(candidate[path.name].decode()),
                          r.parse_sexp(candidate[path.with_suffix(".kicad_sch").name].decode()))[0]
    if updated!=[row for row in plan.rows if row not in choices]:
        raise ValueError("Unexpected remaining differences. Copy blocked.")
    if r.names(before)!=r.names(plan.tree) or r.names(before)!=r.names(after):
        raise ValueError("Net names or pin connections changed. Copy blocked.")
    if r.signatures(checked)-r.signatures(issues):
        raise ValueError("KiCad found a new or changed issue. Copy blocked.")
    fresh(plan)
    return candidate,len(issues),len(checked)


def publish(plan,choices,candidate,parent):
    fresh(plan)
    if candidate!=stage(plan,choices):
        raise ValueError("Preview changed. Verify again.")
    dest = Path(parent)/(plan.pcb.stem+"-sync-"+uuid.uuid4().hex[:8])
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp)/"verified"
        folder.mkdir()
        r.write_copy(folder,candidate)
        if r.capture(folder/plan.pcb.name)!=candidate:
            raise ValueError("Copy integrity check failed.")
        fresh(plan)
        folder.rename(dest)
    return dest/plan.pcb.name

