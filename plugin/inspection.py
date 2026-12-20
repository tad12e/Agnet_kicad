"""Read-only KiCad CLI checks. No GUI or editor objects on the worker thread."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field


@dataclass
class Finding:
    source: str
    severity: str
    rule: str
    description: str
    items: list = field(default_factory=list)
    sheet: str = ""

    @property
    def text(self):
        return " ".join([self.description, self.sheet, self.rule] +
                        [obj.get("description", "") for obj in self.items])


def parse(report, source, parity=False):
    """Missing arrays are an incomplete check, never a pass."""
    def entries(obj, key):
        values = obj.get(key)
        if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
            raise ValueError("Missing or invalid " + key)
        return values

    rows = []
    def collect(group, key, kind, path=""):
        for v in entries(group, key):
            if not isinstance(v.get("description"), str):
                raise ValueError("Missing finding description")
            severity = v.get("severity", "unknown")
            if severity in ("ignore", "exclusion") or v.get("excluded"):
                severity = "excluded"
            rows.append(Finding(kind, severity, v.get("type", "unknown"),
                                v["description"], entries(v, "items") if "items" in v else [], path))

    if source == "ERC":
        sheets = entries(report, "sheets")
        if not sheets:
            raise ValueError("No schematic sheets in ERC report")
        for sheet in sheets:
            collect(sheet, "violations", "ERC", sheet.get("path", "/"))
    else:
        collect(report, "violations", "DRC")
        collect(report, "unconnected_items", "Unrouted")
        if parity:
            collect(report, "schematic_parity", "Sync")
    return rows


def fingerprint(pcb):
    files = [pcb, pcb.with_suffix(".kicad_pro"), pcb.with_suffix(".kicad_dru"),
             pcb.with_suffix(".kicad_sch")]
    files.extend(pcb.parent.glob("*.kicad_sch"))
    return {str(path): (path.stat().st_mtime_ns, path.stat().st_size)
            for path in files if path.is_file()}


def cli_binary():
    suffix = ".exe" if os.name == "nt" else ""
    exe = "kicad-cli" + suffix
    for base in (Path(sys.executable).parent, Path(sys.prefix),
                 Path("/Applications/KiCad/KiCad.app/Contents/MacOS"),
                 Path(os.getenv("ProgramFiles", "C:/Program Files")) / "KiCad/10.0/bin"):
        if (base / exe).is_file():
            return str(base / exe)
    return shutil.which(exe) or exe


def run(path, kind, parity, cancel):
    with tempfile.TemporaryDirectory(prefix="inspector-") as temp:
        target = Path(temp) / "report.json"
        args = [cli_binary(), "pcb" if kind == "DRC" else "sch", kind.lower(),
                "--format", "json", "-o", str(target)]
        if parity:
            args.append("--schematic-parity")
        args.append(str(path))
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            end = time.monotonic() + 300
            while True:
                try:
                    _, error = proc.communicate(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    if cancel.is_set() or time.monotonic() > end:
                        proc.kill()
                        proc.communicate()
                        raise RuntimeError("Cancelled" if cancel.is_set() else "Check timed out")
            if proc.returncode:
                raise RuntimeError(error.decode("utf8", "replace").strip()[:400] or "KiCad CLI failed")
        return parse(json.loads(target.read_text(encoding="utf8")), kind, parity)


def scan(pcb, cancel, emit, runner=run):
    """Emit partial results, with a board-only fallback if parity is unavailable."""
    sch = pcb.with_suffix(".kicad_sch")
    has_sheet = sch.is_file()
    states = {"ERC": "Pending", "DRC": "Pending", "Sync": "Pending"}
    if not has_sheet:
        states["ERC"] = states["Sync"] = "No matching schematic"
    results = []
    for kind, file, compare in [("DRC", pcb, has_sheet), ("ERC", sch, False)]:
        if cancel.is_set():
            break
        if kind == "ERC" and not has_sheet:
            continue
        states[kind] = "Running"
        if compare:
            states["Sync"] = "Running"
        emit(states.copy(), results.copy())
        try:
            try:
                found = runner(file, kind, compare, cancel)
                if compare:
                    states["Sync"] = "Complete"
            except Exception as exc:
                if not compare or cancel.is_set():
                    raise
                states["Sync"] = "Unavailable: " + str(exc)
                emit(states.copy(), results.copy())
                found = runner(file, kind, False, cancel)
            results.extend(found)
            states[kind] = "Complete"
        except Exception as exc:
            states[kind] = "Unavailable: " + str(exc)
        if not cancel.is_set():
            emit(states.copy(), results.copy())
    if cancel.is_set():
        states = {k: "Cancelled" if s in ("Pending", "Running") or s.endswith("Cancelled") else s
                  for k, s in states.items()}
    return states, results


def report(pcb, states, rows):
    return json.dumps(dict(board=pcb.name, scope="Saved files only", checks=states,
                           findings=[asdict(issue) for issue in rows]), ensure_ascii=False, indent=2)


def board_targets(board, issue, pcbnew):
    """Resolve current items, never cache SWIG pointers across editor events."""
    seen = set()
    targets = []
    for obj in issue.items:
        desc = obj.get("description", "")
        item = None
        uid = obj.get("uuid", "")
        if issue.source != "ERC" and re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", uid):
            item = board.ResolveItem(pcbnew.KIID(uid), True)
        if item is None:
            match = re.search(r"\b(?:symbol|footprint|of)\s+['\"]?([A-Za-z_]+\d+)\b", desc, re.I)
            if match:
                matches = [f for f in board.GetFootprints() if f.GetReference() == match[1]]
                if len(matches) == 1:
                    item = matches[0]
                    pin = re.search(r"\b(?:pad|pin)\s+([A-Za-z0-9]+)\b", desc, re.I)
                    if pin:
                        pads = [p for p in item.Pads() if p.GetNumber() == pin[1]]
                        if len(pads) == 1:
                            item = pads[0]
        if item is not None and item.m_Uuid.AsString() not in seen:
            seen.add(item.m_Uuid.AsString())
            targets.append((desc, item))
    return targets


def net_members(board, name):
    if not name:
        return []
    return sorted((f.GetReference(), p.GetNumber()) for f in board.GetFootprints()
                  for p in f.Pads() if p.GetNetname() == name)

