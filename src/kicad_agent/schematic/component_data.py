"""Evidence-backed component lookup and interval checks for engineering tools."""
import math
from pathlib import Path
import re

TI = "https://www.ti.com/lit/ds/symlink/lm340.pdf"
REFERENCE = {
    "part": "LM7805", "manufacturer": "Texas Instruments", "revision": "SNOSBT0L",
    "datasheet": TI, "circuit": TI + "#page=14", "figure": 18,
    "conditions_page": 6, "package": "TO-220", "pins": {"1": "VIN", "2": "GND", "3": "VOUT"},
    "input_v": [7.5, 20], "output_v": [4.75, 5.25], "load_ma": [5, 1000],
    "conditions": "Section 6.6, junction 0 to 125 C, PD <=15 W, pulsed test conditions. Not a continuous current rating.",
    "capacitors": [{"net": "VIN", "return": "GND", "uf": 0.22},
                   {"net": "VOUT", "return": "GND", "uf": 0.1}],
    "notes": "Input bypass when remote from the supply filter. Output bypass for transient response. Place near regulator.",
}


SPECS = {
    "LM7805": (5, [7.5, 20], [4.75, 5.25], 6),
    "LM7812": (12, [14.5, 27], [11.4, 12.6], 7),
    "LM7815": (15, [17.5, 30], [14.25, 15.75], 8),
}


def reference(part):
    name = part.strip().upper().removeprefix("REGULATOR_LINEAR:").removesuffix("_TO220")
    if name not in SPECS:
        raise ValueError("No curated circuit for this exact part. Inspect its datasheet before design.")
    nominal, vin, vout, page = SPECS[name]
    return dict(REFERENCE, part=name, nominal_v=nominal, input_v=vin, output_v=vout,
                conditions_page=page, conditions=REFERENCE["conditions"].replace("6.6", f"6.{page}"))


def read_pdf(path, pages=None):
    from pypdf import PdfReader
    file = Path(path).resolve(strict=True)
    if file.suffix.lower() != ".pdf" or file.stat().st_size > 32000000:
        raise ValueError("Choose a local PDF under 32 MB")
    doc = PdfReader(file)
    if doc.is_encrypted:
        raise ValueError("Supply a readable unencrypted document")
    chosen = pages if pages is not None else range(1, min(len(doc.pages), 40) + 1)
    if not chosen or len(chosen) > 40 or any(type(n) is not int or not 1 <= n <= len(doc.pages) for n in chosen):
        raise ValueError("Select 1 to 40 valid one-based page numbers")
    results, tables, figures = [], [], []
    for n in chosen:
        text = doc.pages[n-1].extract_text() or ""
        flat = " ".join(text.split())
        headings = [line.strip()[:135] for line in text.splitlines() if re.search(
            r"electrical characteristics|recommended operating|absolute maximum|supply voltage|input voltage|output current|typical application|pin functions", line, re.I)]
        if headings:
            results.append({"page": n, "matches": headings[:6]})
        for line in text.splitlines():
            if re.match(r"^\s*(Figure|Fig\.)\s*\d+", line, re.I) and re.search(
                    r"application|circuit|regulator|schematic|connection|configuration", line, re.I):
                figures.append({"page": n, "caption": line.strip()[:140]})
        # Parse only the known table format. Unrecognized tables remain evidence for review.
        heading = re.search(r"6\.([678]) LM340 / (LM7805|LM7812|LM7815) Electrical Characteristics", flat)
        if "SNOSBT0L" in flat and heading:
            m = re.search(r"PD ≤ 15 W, ([\d.]+) mA ≤ IO ≤ ([\d.]+) A ([\d.]+) V ≤ VIN ≤ ([\d.]+) V ([\d.]+) ([\d.]+) V", flat)
            cap = re.search(r"([\d.]+)-[μµ]F capacitor from input to ground and a ([\d.]+)-[μµ]F capacitor from output", flat)
            if m and cap:
                lo, hi, a, b, c, d = map(float, m.groups())
                tables.append({"part": heading[2], "page": n, "section": "6."+heading[1],
                               "input_v": [a,b], "output_v": [c,d], "load_ma": [lo, hi*1000],
                               "test_capacitors_uf": list(map(float, cap.groups())),
                               "conditions": reference(heading[2])["conditions"]})
    return {"document": file.name, "pages": len(doc.pages), "scanned": list(chosen),
            "requirements": tables, "reference_figures": figures[:40], "evidence": results,
            "review_needed": not bool(tables), "scope": "Text PDF only. Check original tables and conditions."}


def interval(values):
    if (not isinstance(values, (tuple, list)) or len(values) != 2
            or any(type(x) not in (float, int) or not math.isfinite(x) for x in values)
            or values[0] > values[1]):
        raise ValueError("Use finite ordered [min, max] values")
    return values


def compatibility(source_v, receiver_v, available_ma, required_ma, source_interface,
                  receiver_interface, logic=None):
    lo, hi = interval(source_v)
    vmin, vmax = interval(receiver_v)
    if min(lo, vmin) < 0:
        raise ValueError("Only nonnegative DC supplies supported")
    for x in (available_ma, required_ma):
        if type(x) not in (float, int) or not math.isfinite(x) or x <= 0:
            raise ValueError("Specify positive finite current values")
    source, receiver = source_interface.lower(), receiver_interface.lower()
    if {source, receiver} - {"dc", "uart", "i2c", "spi", "gpio"}:
        raise ValueError("Unsupported interface")
    checks = {"voltage": vmin <= lo and hi <= vmax, "current": available_ma >= required_ma,
              "interface": source == receiver}
    review = []
    if source != "dc" or receiver != "dc":
        if logic is None:
            review.append("Missing logic thresholds")
        else:
            low, high = interval([logic["vol_max"], logic["voh_min"]])
            vil, vih = interval([logic["vil_max"], logic["vih_min"]])
            checks.update(low=low <= vil, high=high >= vih)
        review.append("Check direction, timing, pull-ups, loading, absolute limits and reverse path separately")
    return {"checks": checks, "margin_ma": available_ma-required_ma, "review": review,
            "result": "incompatible" if not all(checks.values()) else ("review" if review else "within_supplied_limits")}
