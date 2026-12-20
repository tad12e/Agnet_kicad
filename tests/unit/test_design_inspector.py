"""Read-only checks without loading KiCad or wxPython."""
import importlib.util
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest

spec = importlib.util.spec_from_file_location("inspection", Path(__file__).resolve().parents[2] / "plugin/inspection.py")
ins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ins)


class InspectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"sample.kicad_pcb"
        self.path.touch()
        self.sch = self.path.with_suffix(".kicad_sch")
        self.sch.touch()

    def test_sync_and_unrouted(self):
        entry = {"severity": "warning", "description": "missing C1"}
        rows = ins.parse(dict(violations=[], unconnected_items=[entry],
                              schematic_parity=[entry]), "DRC", True)
        self.assertEqual([r.source for r in rows],["Unrouted","Sync"])
        self.assertEqual(len(json.loads(ins.report(self.path,{},rows))["findings"]),2)

    def test_all_sheets(self):
        sheet = {"path":"/LED","violations":[{"description":"Floating pin","severity":"error"}]}
        rows = ins.parse({"sheets":[{"violations":[]},sheet]}, "ERC")
        self.assertEqual(rows[0].sheet,"/LED")

    def test_missing_data(self):
        for value, kind in [({}, "DRC"),({"sheets":[]},"ERC"),
                            (dict(violations=[],unconnected_items=[]), "DRC")]:
            with self.assertRaises(ValueError):
                ins.parse(value,kind,True)

    def test_fallback(self):
        def fake(path, kind, compare, cancel):
            if compare:
                raise RuntimeError("Mismatch unavailable")
            return []
        states,_ = ins.scan(self.path,Event(),lambda *_:None,fake)
        self.assertTrue(states["Sync"].startswith("Unavailable"))
        self.assertEqual(states["DRC"],"Complete")

    def test_cancel(self):
        stop = Event()
        stop.set()
        states,_ = ins.scan(self.path,stop,lambda *_:None)
        self.assertEqual(set(states.values()),{"Cancelled"})

    def test_board_only_and_stale(self):
        before = ins.fingerprint(self.path)
        self.sch.unlink()
        self.assertNotEqual(before,ins.fingerprint(self.path))
        states,_ = ins.scan(self.path,Event(),lambda *_:None,lambda *_:[])
        self.assertEqual(states["ERC"],"No matching schematic")
        self.assertEqual(states["DRC"],"Complete")


if __name__=="__main__":
    unittest.main()

