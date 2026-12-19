"""Internal signal connections for small, explicitly identified circuit blocks."""
from .pin_geometry import resolve_symbol_pins_detailed
from .sexpr_summary import summarize_schematic_text

PROFILES = ("led", "voltage_divider", "rc_filter")


def infer_connections(profile, parts, text=None):
    """Infer only the common internal node. External rails and values need separate intent."""
    if profile not in PROFILES or len(parts) != 2:
        raise ValueError("Select a supported two-component block or provide explicit connections")
    by_ref = {p["reference"]: p["lib_id"] for p in parts}
    if len(by_ref) != 2 or any(not ref or "?" in ref for ref in by_ref):
        raise ValueError("Unique annotated references required")
    resistors = sorted(ref for ref, lib in by_ref.items() if lib == "Device:R")
    if profile == "voltage_divider":
        if len(resistors) != 2:
            raise ValueError("Expected two Device:R symbols")
        high = next((p["reference"] for p in parts if p.get("role") == "upper"), None)
        low = next((p["reference"] for p in parts if p.get("role") == "lower"), None)
        if not high and not low and resistors == ["R1", "R2"]:
            high, low = resistors
        if not high or not low or high == low:
            raise ValueError("Identify upper and lower resistors explicitly")
        return [f"{high}.2={low}.1"]
    if len(resistors) != 1:
        raise ValueError("Expected one Device:R symbol")
    resistor = resistors[0]
    other = next(ref for ref in by_ref if ref != resistor)
    if profile == "rc_filter" and by_ref[other] == "Device:C":
        return [f"{resistor}.2={other}.1"]
    if profile == "led" and by_ref[other] == "Device:LED":
        pins = resolve_symbol_pins_detailed("Device:LED", 0, 0, sch_text=text) or {}
        anodes = [n for n, p in pins.items() if p["name"].upper() in {"A", "ANODE"}]
        if len(anodes) == 1:
            return [f"{resistor}.2={other}.{anodes[0]}"]
    raise ValueError("Symbols or pin functions do not match the requested circuit")


def infer_sheet(profile, source):
    text = source.read_text(encoding="utf8")
    sheet = summarize_schematic_text(text)
    if sheet["sheets"]:
        raise ValueError("Profiles require a single standalone block")
    return infer_connections(profile, sheet["symbols"], text)
