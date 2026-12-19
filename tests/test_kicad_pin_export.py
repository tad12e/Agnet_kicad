"""Exercise file generation and check electrical connectivity with KiCad 10."""
import shutil
import subprocess
from pathlib import Path

import pytest

from kicad_agent.agent.tools import tool_call_to_action
from kicad_agent.backends.sexpr import SexprBackend, get_pad_nets_from_netlist
from kicad_agent.utils.paths import get_kicad_symbols_dir


def test_export_pin_pair(tmp_path):
    cli = shutil.which("kicad-cli") or r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
    if not Path(cli).exists() or not (Path(get_kicad_symbols_dir()) / "Device.kicad_sym").exists():
        pytest.skip("Requires KiCad CLI and symbol libraries")
    sch = tmp_path / "pair.kicad_sch"
    backend = SexprBackend(sch_filepath=str(sch))

    def execute(tool, **args):
        result = backend.execute(tool_call_to_action(tool, args))
        assert result.success, result.error

    for n in (1, 2):
        execute("add_symbol", reference=f"R{n}", value="1k", lib_id="Device:R", x=50, y=25*n)
    execute("add_wire", start={"reference": "R1", "pin": "2"}, end={"reference": "R2", "pin": "1"})
    subprocess.run([cli, "sch", "export", "netlist", "-o", str(sch.with_suffix(".net")), str(sch)],
                   check=True, timeout=120)
    board = str(sch.with_suffix(".kicad_pcb"))
    a, b = (get_pad_nets_from_netlist(board, ref) for ref in ("R1", "R2"))
    assert a["2"] == b["1"]
    assert a["1"] != a["2"] != b["2"]
