"""High-fidelity SVG vector renderers for KiCad schematics and PCBs.

Renders .kicad_sch and .kicad_pcb file contents directly into clean, responsive SVG
strings suitable for inline browser embedding and interactive layer toggling.
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Tuple


def kicad_pcb_to_svg(pcb_content: str) -> str:
    """Render .kicad_pcb into an SVG string with board edge, tracks, pads, vias, and silkscreen."""
    lines = []
    edge_pts: List[Tuple[float, float]] = []

    # 1. Edge.Cuts (Board Outlines)
    for m in re.finditer(
        r'\(gr_line\s+\(start\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(end\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+.*?\bEdge\.Cuts\b',
        pcb_content,
    ):
        x1, y1, x2, y2 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        lines.append(("Edge.Cuts", x1, y1, x2, y2, 0.4))
        edge_pts.extend([(x1, y1), (x2, y2)])

    for m in re.finditer(
        r'\(gr_rect\s+\(start\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(end\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+.*?\bEdge\.Cuts\b',
        pcb_content,
    ):
        x1, y1, x2, y2 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        lines.append(("Edge.Cuts", x1, y1, x2, y1, 0.4))
        lines.append(("Edge.Cuts", x2, y1, x2, y2, 0.4))
        lines.append(("Edge.Cuts", x2, y2, x1, y2, 0.4))
        lines.append(("Edge.Cuts", x1, y2, x1, y1, 0.4))
        edge_pts.extend([(x1, y1), (x2, y2)])

    # 2. Segments (Copper Tracks)
    segments = []
    for m in re.finditer(
        r'\(segment\s+\(start\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(end\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(width\s+([\d\.\-]+)\)\s+\(layer\s+"([^"]+)"\)',
        pcb_content,
    ):
        x1, y1, x2, y2 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        w = float(m.group(5))
        layer = m.group(6)
        segments.append((layer, x1, y1, x2, y2, w))
        edge_pts.extend([(x1, y1), (x2, y2)])

    # 3. Vias
    vias = []
    for m in re.finditer(
        r'\(via\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(size\s+([\d\.\-]+)\)\s+\(drill\s+([\d\.\-]+)\)',
        pcb_content,
    ):
        vx, vy, vs, vd = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        vias.append((vx, vy, vs, vd))
        edge_pts.append((vx, vy))

    # 4. Footprints & Pads
    footprints = []
    fp_blocks = re.findall(
        r'\(footprint\s+"?([^"\s\)]+)"?[\s\S]*?(?=\n\t\(footprint|\n\t\(segment|\n\t\(via|\n\t\(gr_|\Z)',
        pcb_content,
    )

    for block in fp_blocks:
        at_m = re.search(r'\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', block)
        if not at_m:
            continue
        fx, fy = float(at_m.group(1)), float(at_m.group(2))
        f_rot = float(at_m.group(3) or 0)
        rad = math.radians(f_rot)
        cos_r, sin_r = math.cos(rad), math.sin(rad)

        ref_m = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', block)
        ref = ref_m.group(1) if ref_m else ""

        pads = []
        for pm in re.finditer(
            r'\(pad\s+"?([^"\s\)]+)"?\s+(thru_hole|smd)\s+(\w+)\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)\s+\(size\s+([\d\.\-]+)\s+([\d\.\-]+)\)(?:[\s\S]*?\(drill\s+([\d\.\-]+)\))?',
            block,
        ):
            pnum = pm.group(1)
            ptype = pm.group(2)
            pshape = pm.group(3)
            px_rel, py_rel = float(pm.group(4)), float(pm.group(5))
            pw, ph = float(pm.group(7)), float(pm.group(8))
            drill = float(pm.group(9) or 0)

            gx = fx + (px_rel * cos_r - py_rel * sin_r)
            gy = fy + (px_rel * sin_r + py_rel * cos_r)
            pads.append((pnum, ptype, pshape, gx, gy, pw, ph, drill))
            edge_pts.append((gx, gy))

        fp_lines = []
        for lm in re.finditer(
            r'\(fp_line\s+\(start\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(end\s+([\d\.\-]+)\s+([\d\.\-]+)\)[\s\S]*?\b(?:F|B)\.SilkS\b',
            block,
        ):
            lx1, ly1 = float(lm.group(1)), float(lm.group(2))
            lx2, ly2 = float(lm.group(3)), float(lm.group(4))
            glx1 = fx + (lx1 * cos_r - ly1 * sin_r)
            gly1 = fy + (lx1 * sin_r + ly1 * cos_r)
            glx2 = fx + (lx2 * cos_r - ly2 * sin_r)
            gly2 = fy + (lx2 * sin_r + ly2 * cos_r)
            fp_lines.append((glx1, gly1, glx2, gly2))

        footprints.append({
            "ref": ref,
            "x": fx, "y": fy, "rot": f_rot,
            "pads": pads,
            "lines": fp_lines,
        })

    if not edge_pts:
        edge_pts = [(0, 0), (100, 100)]
    xs = [p[0] for p in edge_pts]
    ys = [p[1] for p in edge_pts]
    min_x, max_x = min(xs) - 6, max(xs) + 6
    min_y, max_y = min(ys) - 6, max(ys) + 6
    bw = max(max_x - min_x, 10)
    bh = max(max_y - min_y, 10)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x:.2f} {min_y:.2f} {bw:.2f} {bh:.2f}" class="w-full h-full select-none" style="background-color: #0e1217;">',
        '<defs>',
        '  <pattern id="pcb-grid" width="2.54" height="2.54" patternUnits="userSpaceOnUse">',
        '    <circle cx="1.27" cy="1.27" r="0.12" fill="rgba(255,255,255,0.07)"/>',
        '  </pattern>',
        '</defs>',
        f'<rect x="{min_x:.2f}" y="{min_y:.2f}" width="{bw:.2f}" height="{bh:.2f}" fill="url(#pcb-grid)"/>',
    ]

    # Edge.Cuts
    svg.append('<g id="layer-edge-cuts">')
    for _, x1, y1, x2, y2, w in lines:
        svg.append(f'  <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#43e188" stroke-width="{w:.2f}" stroke-linecap="round"/>')
    svg.append('</g>')

    # B.Cu (Blue)
    svg.append('<g id="layer-b-cu">')
    for layer, x1, y1, x2, y2, w in segments:
        if "B.Cu" in layer:
            svg.append(f'  <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#3877ff" stroke-width="{w:.2f}" stroke-linecap="round" opacity="0.9"/>')
    svg.append('</g>')

    # F.Cu (Red/Copper)
    svg.append('<g id="layer-f-cu">')
    for layer, x1, y1, x2, y2, w in segments:
        if "F.Cu" in layer:
            svg.append(f'  <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#ff4757" stroke-width="{w:.2f}" stroke-linecap="round" opacity="0.95"/>')
    svg.append('</g>')

    # Vias
    svg.append('<g id="layer-vias">')
    for vx, vy, vs, vd in vias:
        svg.append(f'  <circle cx="{vx:.2f}" cy="{vy:.2f}" r="{vs/2:.2f}" fill="#ffbf70" stroke="#ff4757" stroke-width="0.1"/>')
        svg.append(f'  <circle cx="{vx:.2f}" cy="{vy:.2f}" r="{vd/2:.2f}" fill="#0e1217"/>')
    svg.append('</g>')

    # Silkscreen
    svg.append('<g id="layer-silkscreen">')
    for fp in footprints:
        for lx1, ly1, lx2, ly2 in fp["lines"]:
            svg.append(f'  <line x1="{lx1:.2f}" y1="{ly1:.2f}" x2="{lx2:.2f}" y2="{ly2:.2f}" stroke="#ffffff" stroke-width="0.15" opacity="0.45"/>')
        if fp["ref"]:
            svg.append(f'  <text x="{fp["x"]:.2f}" y="{fp["y"] - 1.6:.2f}" fill="#d5c4b3" font-size="2" font-family="JetBrains Mono, monospace" font-weight="bold" text-anchor="middle">{fp["ref"]}</text>')
    svg.append('</g>')

    # Pads
    svg.append('<g id="layer-pads">')
    for fp in footprints:
        for pnum, _, pshape, gx, gy, pw, ph, drill in fp["pads"]:
            if pshape == "circle" or pw == ph:
                svg.append(f'  <circle cx="{gx:.2f}" cy="{gy:.2f}" r="{pw/2:.2f}" fill="#e0a458" stroke="#ffbf70" stroke-width="0.15"/>')
            else:
                svg.append(f'  <rect x="{gx - pw/2:.2f}" y="{gy - ph/2:.2f}" width="{pw:.2f}" height="{ph:.2f}" rx="0.3" fill="#e0a458" stroke="#ffbf70" stroke-width="0.15"/>')
            if drill > 0:
                svg.append(f'  <circle cx="{gx:.2f}" cy="{gy:.2f}" r="{drill/2:.2f}" fill="#0e1217"/>')
            svg.append(f'  <text x="{gx:.2f}" y="{gy + 0.35:.2f}" fill="#472a00" font-size="0.8" font-family="JetBrains Mono, monospace" font-weight="bold" text-anchor="middle">{pnum}</text>')
    svg.append('</g>')

    svg.append('</svg>')
    return '\n'.join(svg)


def kicad_sch_to_svg(sch_content: str) -> str:
    """Render .kicad_sch into an SVG string with symbols, wires, labels, and junctions."""
    pts: List[Tuple[float, float]] = []
    wires = []
    for m in re.finditer(
        r'\(wire\s+\(pts\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\s+\(xy\s+([\d\.\-]+)\s+([\d\.\-]+)\)\)',
        sch_content,
    ):
        x1, y1, x2, y2 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        wires.append((x1, y1, x2, y2))
        pts.extend([(x1, y1), (x2, y2)])

    junctions = []
    for m in re.finditer(r'\(junction\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)\)', sch_content):
        jx, jy = float(m.group(1)), float(m.group(2))
        junctions.append((jx, jy))
        pts.append((jx, jy))

    labels = []
    for m in re.finditer(r'\(label\s+"([^"]+)"\s+\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)', sch_content):
        text = m.group(1)
        lx, ly = float(m.group(2)), float(m.group(3))
        labels.append((text, lx, ly))
        pts.append((lx, ly))

    symbols = []
    for m in re.finditer(
        r'\(symbol\s+[\s\S]*?\(at\s+([\d\.\-]+)\s+([\d\.\-]+)(?:\s+([\d\.\-]+))?\)[\s\S]*?\(property\s+"Reference"\s+"([^"]+)"[\s\S]*?\(property\s+"Value"\s+"([^"]+)"',
        sch_content,
    ):
        sx, sy = float(m.group(1)), float(m.group(2))
        sref = m.group(4)
        sval = m.group(5)
        symbols.append((sref, sval, sx, sy))
        pts.append((sx, sy))

    if not pts:
        pts = [(50, 50), (200, 150)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs) - 15, max(xs) + 15
    min_y, max_y = min(ys) - 15, max(ys) + 15
    bw = max(max_x - min_x, 20)
    bh = max(max_y - min_y, 20)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x:.2f} {min_y:.2f} {bw:.2f} {bh:.2f}" class="w-full h-full select-none" style="background-color: #0e1217;">',
        '<defs>',
        '  <pattern id="sch-grid" width="2.54" height="2.54" patternUnits="userSpaceOnUse">',
        '    <circle cx="1.27" cy="1.27" r="0.12" fill="rgba(255,255,255,0.06)"/>',
        '  </pattern>',
        '</defs>',
        f'<rect x="{min_x:.2f}" y="{min_y:.2f}" width="{bw:.2f}" height="{bh:.2f}" fill="url(#sch-grid)"/>',
    ]

    svg.append('<g id="sch-wires">')
    for x1, y1, x2, y2 in wires:
        svg.append(f'  <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#43e188" stroke-width="0.35" stroke-linecap="round"/>')
    svg.append('</g>')

    svg.append('<g id="sch-junctions">')
    for jx, jy in junctions:
        svg.append(f'  <circle cx="{jx:.2f}" cy="{jy:.2f}" r="0.65" fill="#43e188"/>')
    svg.append('</g>')

    svg.append('<g id="sch-symbols">')
    for sref, sval, sx, sy in symbols:
        svg.append(f'  <rect x="{sx - 7:.2f}" y="{sy - 6:.2f}" width="14" height="12" rx="1.5" fill="#1c2025" stroke="#ffbf70" stroke-width="0.35"/>')
        svg.append(f'  <text x="{sx:.2f}" y="{sy - 1.2:.2f}" fill="#ffbf70" font-size="2" font-family="JetBrains Mono, monospace" font-weight="bold" text-anchor="middle">{sref}</text>')
        svg.append(f'  <text x="{sx:.2f}" y="{sy + 2.8:.2f}" fill="#e0e2ea" font-size="1.4" font-family="Inter, sans-serif" text-anchor="middle">{sval}</text>')
    svg.append('</g>')

    svg.append('<g id="sch-labels">')
    for text, lx, ly in labels:
        svg.append(f'  <text x="{lx:.2f}" y="{ly - 1.2:.2f}" fill="#3877ff" font-size="1.5" font-family="JetBrains Mono, monospace" font-weight="bold">{text}</text>')
    svg.append('</g>')

    svg.append('</svg>')
    return '\n'.join(svg)

