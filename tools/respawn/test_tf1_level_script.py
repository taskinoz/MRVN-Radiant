"""Original synthetic entities; no game data."""
import unittest

from tf1_level_script import level_scripts


def entity(classname, origin='0 0 0', **keys):
    return dict(classname=classname, origin=origin, **keys)


class LevelScriptTests(unittest.TestCase):
    def script(self, entities):
        scripts, warnings = level_scripts(entities, 'mp_test')
        return scripts['scripts/vscripts/mp/mp_test.nut'], scripts, warnings

    def test_map_without_nodes_turns_evac_off(self):
        text, scripts, warnings = self.script([entity('info_player_start')])
        self.assertIn('level.evacEnabled = false', text)
        self.assertNotIn('Evac_', text)
        self.assertEqual(len(scripts), 1)
        self.assertTrue(warnings)

    def test_nodes_cameras_and_space_node(self):
        text, _, warnings = self.script([
            entity('info_target', '10 20 300', targetname='escape_node2', angles='0 90 0'),
            entity('info_target', '1 2 3', targetname='evac_location1'),
            entity('info_target', '4 5 6', targetname='spec_cam1', angles='7 8 9'),
            entity('info_target', '0 0 -9000', targetname='intro_spacenode', angles='0 45 0'),
            entity('sky_camera', '1 1 1'),
            entity('info_target', targetname='escape_node_old')])
        self.assertEqual(text.count('Evac_AddLocation'), 2)
        self.assertLess(text.index('"evac_location1", Vector( 4.000, 5.000, 6.000 ), Vector( 7.000, 8.000, 9.000 )'),
                        text.index('"escape_node2", Vector( 10.000, -680.000, 600.000 ), Vector( 20.000, 90.000, 0.000 )'))
        self.assertIn('CreateScriptRef( Vector( 0.000, 0.000, -9000.000 ), Vector( 0.000, 45.000, 0.000 ) )', text)
        self.assertNotIn('evacEnabled', text)
        self.assertEqual(warnings, [])

    def test_space_node_falls_back_to_the_sky_room_then_above_the_node(self):
        node = entity('info_target', '10 20 300', targetname='escape_node1')
        text, _, warnings = self.script([node, entity('sky_camera', '5 6 -7000')])
        self.assertIn('CreateScriptRef( Vector( 5.000, 6.000, -7000.000 )', text)
        self.assertIn('sky_camera', warnings[0])
        text, _, warnings = self.script([node])
        self.assertIn('CreateScriptRef( Vector( 10.000, 20.000, 1300.000 )', text)
        self.assertEqual(len(warnings), 1)

    def test_turrets_get_their_client_script(self):
        _, scripts, _ = self.script([entity('npc_turret_mega')])
        client = scripts['scripts/vscripts/client/levels/cl_mp_test.nut']
        self.assertIn('IncludeFileAllowMultipleLoads( "client/objects/cl_ai_turret" )', client)
        self.assertNotIn('_bb', client)

    def test_bad_positions_fail(self):
        for origin in ('1 2', '1 2 inf'):
            with self.assertRaises(ValueError):
                level_scripts([entity('info_target', origin, targetname='escape_node1')], 'mp_test')


if __name__ == '__main__':
    unittest.main()
