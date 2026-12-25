"""Tests for tf2_cold_load.py without a game. Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile

import tf2_cold_load as cold


def make_zip(path, names):
    with zipfile.ZipFile(path, 'w') as stream:
        for name in names:
            stream.writestr(name, b'{}')
    return path


class FakeSession:
    """The parts of the ARES Session that play() uses."""
    errors = []

    def __init__(self, game, output, profile, mods, map_name, hostport):
        self.profile, self.output, self.mods, self.crash_dumps = Path(game) / profile, Path(output), mods, []

    def __enter__(self):
        self.profile.mkdir()
        (self.profile / 'marker').write_text('x')
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def script_errors(self):
        return self.errors


class ColdLoad(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.loads = []

        def run_checks(session, checks, mode, run, timeout):
            self.loads.append((session.output.name, run['map']))
            run['loaded'] = run['finished'] = True
        self.harness = types.SimpleNamespace(
            Session=FakeSession, PROFILE_MARKER='marker', run_checks=run_checks, read_json=lambda p: {},
            validate_checks=lambda c: c, expectation_errors=lambda events, expect: [])

    def run_tool(self, missing=(), *extra, errors=()):
        archive = make_zip(self.root / 'mod.zip', ['My.Mod/mod.json', 'My.Mod/mod/maps/mp_x.bsp'])
        report = {'map': 'mp_x', 'missing': list(missing), 'counts': {}, 'warnings': []}
        output = self.root / 'out'
        with mock.patch.object(cold.tf2_dependencies, 'check_with_game', return_value=report), \
                mock.patch.dict(sys.modules, northstar_harness=self.harness), \
                mock.patch.object(FakeSession, 'errors', list(errors)), \
                contextlib.redirect_stdout(io.StringIO()):
            code = cold.main([str(archive), 'mp_x', '--game', str(self.root), '--rsx', 'rsx', '--output', str(output), *extra])
        return code, json.loads((output / 'cold_load.json').read_text())

    def test_loads_the_map_again_after_another(self):
        code, result = self.run_tool()
        self.assertEqual(code, 0)
        self.assertTrue(result['ingame_tested'])
        self.assertEqual(self.loads, [('cold', 'mp_x'), ('other', 'mp_coliseum'), ('again', 'mp_x')])
        self.assertFalse((self.root / cold.PROFILE).exists())

    def test_repeat(self):
        code, result = self.run_tool((), '--repeat', '2')
        self.assertEqual(code, 0)
        self.assertEqual([label for label, _ in self.loads], ['cold', 'other', 'again', 'other2', 'again2'])
        self.assertIsNone(result['loads']['again2']['memory_mb'])

    def test_missing_asset_is_a_failure_and_stops_before_the_game(self):
        code, result = self.run_tool([{'kind': 'model', 'name': 'models/a.mdl', 'needed_by': 'mp_x', 'hint': 'in no retail VPK'}])
        self.assertEqual(code, 1)
        self.assertFalse(result['ingame_tested'])
        self.assertEqual(self.loads, [])
        self.assertIn({'name': 'model models/a.mdl, needed by mp_x', 'passed': False, 'hint': 'in no retail VPK'}, result['checks'])

    def test_script_error_fails(self):
        code, result = self.run_tool(errors=['SCRIPT ERROR: x'])
        self.assertEqual(code, 1)
        self.assertIn('SCRIPT ERROR: x', result['errors'])

    def test_existing_profile_is_left_alone(self):
        (self.root / cold.PROFILE).mkdir()
        code, result = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn('needs a new profile', result['errors'][0])
        self.assertTrue((self.root / cold.PROFILE).exists())

    def test_thunderstore_layout_and_unsafe_paths(self):
        archive = make_zip(self.root / 't.zip', ['manifest.json', 'mods/A/mod.json', 'mods/A/mod/maps/mp_x.bsp', 'mods/B/mod.json'])
        mods = cold.unpack(archive, self.root / 't')
        self.assertEqual([m.name for m in mods], ['A', 'B'])
        self.assertEqual(cold.map_mod(mods, 'mp_x').name, 'A')
        with self.assertRaisesRegex(ValueError, 'expected one'):
            cold.map_mod(mods, 'mp_y')
        for name in ('../evil.txt', 'C:/evil.txt', '/evil.txt'):
            with self.assertRaisesRegex(ValueError, 'unsafe path'):
                cold.unpack(make_zip(self.root / 'e.zip', ['mod.json', name]), self.root / 'e')

    def test_no_checks_is_not_a_pass(self):
        self.assertFalse(cold.finish({'checks': [], 'errors': []})['passed'])


if __name__ == '__main__':
    unittest.main()
