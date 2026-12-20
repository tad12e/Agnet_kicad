"""Pure geometry tests for the KiCad Inspector. No GUI or pcbnew required."""
from pathlib import Path
from types import ModuleType, SimpleNamespace
import sys
import unittest
from unittest.mock import patch

pkg = ModuleType("inspector_test")
pkg.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
with patch.dict(sys.modules, {"inspector_test": pkg}):
    from inspector_test.visual_model import Sheet, bounds, viewport


class VisualChecks(unittest.TestCase):
    def test_marker_keeps_wire_together(self):
        sheet = Sheet(by_id={"id":[(1,2),(3,4)]})
        issue = SimpleNamespace(source="ERC", sheet="/", items=[{"uuid":"id"}])
        self.assertEqual(sheet.markers(issue, []), [[(1,2),(3,4)]])
        issue.sheet = "/other"
        self.assertEqual(sheet.markers(issue, []), [])

    def test_no_ambiguous_reference(self):
        s = Sheet(refs={"U1":[(2,3),(3,4)],"R1":[(5,6)]})
        self.assertEqual(s.markers(None,["U1","R1"]),[[(5,6)]])

    def test_wire_crossing_is_not_a_junction(self):
        s = Sheet(pins={("U1","3"):[(0,0)]},
                  wires=[((0,0),(2,0)),((2,0),(4,0)),((1,-1),(1,1))])
        points,segments = s.path([("U1","3")])
        self.assertEqual(points, {(0,0)})
        self.assertEqual(segments,s.wires[:2])
        self.assertEqual(s.path([("U1","2")]),(set(),[]))

    def test_bounds(self):
        self.assertIsNone(bounds([]))
        self.assertEqual(bounds([(1,4),(-2,7)],1),(-3,3,2,8))

    def test_svg_zoom(self):
        svg = '<svg width="100mm" height="100mm" viewBox="0 0 100 100"></svg>'
        self.assertIn(b'viewBox="1 2 3 4"',viewport(svg,300,400,(1,2,3,4)))
        with self.assertRaises(ValueError):
            viewport("<svg/>",4,4,(0,0,1,1))


if __name__ == "__main__":
    unittest.main()
