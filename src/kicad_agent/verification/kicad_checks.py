"""KiCad CLI checks with explicit evidence for every sheet."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


def parse_report(report, kind):
    def entries(obj, key):
        rows = obj.get(key) if isinstance(obj, dict) else None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"Missing or invalid {key} in KiCad {kind} report")
        return rows

    if kind == "erc":
        sheets = entries(report, "sheets")
        if not sheets:
            raise ValueError("ERC report has no sheets")
        issues = [dict(issue, sheet=sheet.get("path", sheet.get("name", "")))
                  for sheet in sheets for issue in entries(sheet, "violations")]
        return {"violations": issues, "violations_count": len(issues), "sheet_count": len(sheets)}
    if kind != "drc":
        raise ValueError(f"Unknown check {kind}")
    issues = entries(report, "violations")
    opens = entries(report, "unconnected_items")
    return {"status": "violations_found" if issues or opens else "clean",
            "violations": issues, "violations_count": len(issues),
            "unconnected_items": opens, "unconnected_count": len(opens)}


def run_check(path, kind, *, parity=False):
    cli = shutil.which("kicad-cli") or r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
    domain = {"erc": "sch", "drc": "pcb"}[kind]
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "report.json"
        flags = ["--schematic-parity"] if parity and kind == "drc" else []
        proc = subprocess.run([cli, domain, kind, *flags, "--format", "json", "--output", str(out), path],
                              capture_output=True, timeout=300)
        if proc.returncode:
            raise RuntimeError(f"KiCad {kind} failed ({proc.returncode}): "
                               + proc.stderr.decode("utf8", errors="replace")[:1000])
        report = json.loads(out.read_text(encoding="utf8"))
        result = parse_report(report, kind)
        if flags:
            differences = report.get("schematic_parity")
            if not isinstance(differences, list):
                raise ValueError("Missing KiCad schematic parity result")
            result["schematic_parity"] = differences
            if differences:
                result["status"] = "violations_found"
        return result
