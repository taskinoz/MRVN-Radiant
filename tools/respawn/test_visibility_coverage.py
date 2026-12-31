"""Per-cell roots must all participate in coverage. GPL-2.0-or-later."""
import unittest
from build_minecraft_ports import visibility_coverage


class CoverageTests(unittest.TestCase):
    def test_empty_solid_root_does_not_hide_the_open_cell_root(self):
        empty=(0,0,0,0,0,0,0,0,0,0,0)
        open_root=(0,0,0,0,2,0,0,0,0,0,0)
        records={107:[(),()],119:[empty,open_root],120:[(0,),(1,)],123:[(0,0,2)]}
        self.assertEqual(visibility_coverage(records)['reachable_objects'],2)

    def test_missing_reference_still_fails(self):
        root=(0,0,0,0,1,0,0,0,0,0,0)
        with self.assertRaises(ValueError):
            visibility_coverage({107:[()],119:[root],120:[(0,)],123:[(0,0,2)]})


if __name__=='__main__':unittest.main()
