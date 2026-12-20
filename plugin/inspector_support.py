"""Inspector settings, diagnostics and local report formats. No AI credentials."""
import csv
from datetime import datetime
from html import escape
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile

from .inspection import cli_binary, report

THEMES = ("Dark", "Light", "High contrast")
LEVELS = ("All severities", "Error", "Warning", "Excluded")
FORMATS = ("HTML", "CSV", "JSON")
DEFAULTS = dict(theme=THEMES[0], severity=LEVELS[0], format=FORMATS[0],
                auto_scan=False, welcome=True)


def settings_path():
    return Path(os.getenv("APPDATA") or Path.home())/"kicad_ai_agent"/"inspector.json"


def normalize(data):
    prefs = DEFAULTS.copy()
    if isinstance(data,dict):
        for key,options in (("theme",THEMES),("severity",LEVELS),("format",FORMATS)):
            if data.get(key) in options:
                prefs[key] = data[key]
        for key in ("auto_scan","welcome"):
            if isinstance(data.get(key),bool):
                prefs[key] = data[key]
    return prefs


def load_settings():
    try:
        return normalize(json.loads(settings_path().read_text(encoding="utf8")))
    except (OSError,ValueError):
        return DEFAULTS.copy()


def write_file(path,text):
    if path.is_symlink():
        raise ValueError("Choose a regular file.")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        name = Path(tmp.name)
    try:
        name.write_text(text,encoding="utf8",newline="")
        os.replace(name,path)
    finally:
        name.unlink(missing_ok=True)


def save_settings(data):
    path = settings_path()
    path.parent.mkdir(exist_ok=True,parents=True)
    write_file(path,json.dumps(normalize(data),indent=2))


def diagnostics(pcb):
    cli = shutil.which(cli_binary())
    sch = pcb.with_suffix(".kicad_sch")
    return "\n".join(["Board    "+pcb.name,
                      "Schematic    "+(sch.name if sch.is_file() else "Missing. Board checks only."),
                      "KiCad CLI    "+(cli or "Missing. Check your KiCad installation."),
                      "PDF reader    "+("Bundled" if (Path(__file__).parent/"_vendor/pypdf/__init__.py").is_file()
                                        else "Bundle not detected. Check the plugin installation.")])


def status(states):
    return "Complete" if all(states.get(k)=="Complete" for k in ("ERC","DRC","Sync")) else "Incomplete"


def cell(value):
    text = str(value)
    return "'"+text if text.lstrip().startswith(("=","+","-","@")) else text


def render(pcb,states,rows,fmt,scanned):
    if fmt=="JSON":
        doc = json.loads(report(pcb,states,rows))
        doc.update(scan_started=scanned,coverage=status(states))
        return json.dumps(doc,indent=2,ensure_ascii=False)
    checks = dict.fromkeys(("ERC","DRC","Sync"),"Not run")
    checks.update(states)
    if fmt=="CSV":
        stream = StringIO(newline="")
        writer = csv.writer(stream)
        def write(*values):
            writer.writerow([cell(v) for v in values])
        write("Board","Scan started","Coverage","Record","Check","Level or status","Rule","Sheet","Description","Items")
        prefix = (pcb.name,scanned,status(states))
        for k,v in checks.items():
            write(*prefix,"Coverage",k,v,"","","","")
        for row in rows:
            write(*prefix,"Finding",row.source,row.severity,row.rule,row.sheet,row.description,
                  " | ".join(item_text(i) for i in row.items))
        return "\ufeff"+stream.getvalue()
    if fmt!="HTML":
        raise ValueError("Unsupported report format.")
    title = escape(pcb.name)
    tally = lambda level: sum(r.severity==level for r in rows)
    cover = "".join(f"<li><strong>{escape(k)}</strong> &nbsp; {escape(v)}</li>" for k,v in checks.items())
    body = []
    for r in rows:
        items = "".join(f"<div>{escape(item_text(i))}</div>" for i in r.items)
        style = "error" if r.severity=="error" else "warning" if r.severity=="warning" else ""
        body.append(f'<tr><td>{escape(r.source)}</td><td class="{style}">{escape(r.severity)}</td>'
                    f'<td>{escape(r.description)}{items}<small>{escape(r.sheet)} &nbsp; {escape(r.rule)}</small></td></tr>')
    empty = "No findings returned by completed checks." if "Complete" in states.values() else "No completed checks."
    table = ('<table><thead><tr><th>Check</th><th>Level</th><th>Finding and location</th></tr></thead>'
             '<tbody>'+"".join(body)+'</tbody></table>') if body else '<p>'+empty+'</p>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{title} · Design inspection</title>
<style>
body{{background:#f7f1e8;color:#241f1a;font:16px/1.5 system-ui;margin:4% auto;max-width:980px;padding:0 3%;overflow-wrap:anywhere}}
header{{border-top:6px solid #c2410c;padding-top:18px}}h1{{margin:.2em 0;line-height:1.2}}
strong,small{{color:#24594e}}small,td div{{display:block;margin-top:5px}}small{{font-family:monospace}}
section{{background:#fffcf7;padding:16px 22px;margin:24px 0;border-left:5px solid #2f6f5e}}
ul{{list-style:none;padding:0}}table{{width:100%;border-collapse:collapse;text-align:left}}
th,td{{border-bottom:1px solid #cfc6b8;padding:10px;vertical-align:top}}td:first-child{{width:14%}}
.error{{color:#9e2116;font-weight:bold}}.warning{{color:#864009}}footer{{margin:30px 0}}
@media print{{body{{margin:0;font-size:10pt;background:white}}tr,section{{break-inside:avoid}}}}
</style><body><header><strong>KICAD DESIGN INSPECTOR &nbsp; / &nbsp; SAVED FILES</strong>
<h1>{title}</h1>Scan started {escape(scanned)}</header>
<section><b>{status(states)} coverage</b> &nbsp; / &nbsp; {len(rows)} findings &nbsp; · &nbsp;
{tally('error')} errors &nbsp; · &nbsp; {tally('warning')} warnings &nbsp; · &nbsp; {tally('excluded')} excluded
<ul>{cover}</ul></section>{table}<footer>All findings, including unrouted items. Display filters do not affect this report.
Check coverage and review electrical requirements separately before fabrication.</footer></body></html>"""


def item_text(item):
    pos = item.get("pos") or {}
    label = item.get("description","")
    if "x" in pos and "y" in pos:
        label += f"  ({pos['x']}, {pos['y']} mm)"
    return label


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")

