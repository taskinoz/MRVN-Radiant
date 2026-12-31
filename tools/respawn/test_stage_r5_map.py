import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

import stage_r5_map


class StageR5MapTests(unittest.TestCase):
    def test_spawn_is_found_in_either_partition(self):
        with tempfile.TemporaryDirectory() as folder:
            spawn, script = (Path(folder) / f"m_{p}.ent" for p in ("spawn", "script"))
            spawn.write_text('ENTITIES02 num_models=1\n')
            script.write_text('{\n"origin" "0 -5000 16"\n"classname" "info_player_start"\n}\n')
            self.assertEqual(stage_r5_map.first_spawn(spawn, script), [0, -5000, 16])
            script.unlink()
            self.assertIsNone(stage_r5_map.first_spawn(spawn, script))

    def test_cubemaps_take_the_staged_name(self):
        with tempfile.TemporaryDirectory() as folder:
            bsp = Path(folder) / "m.bsp"
            store = io.BytesIO()
            with zipfile.ZipFile(store, "w") as archive:
                archive.comment = b"XZP1 0"
                archive.writestr("materials/maps/m/cubemaps.hdr.vtf", b"cube")
                archive.writestr("materials/maps/m/other.txt", b"text")
            data = bytearray(16 + 16 * 128)
            entry = 16 + 16 * stage_r5_map.PAKFILE
            struct.pack_into("<2I", data, entry, len(data), len(store.getvalue()))
            bsp.write_bytes(data + store.getvalue() + b"end")
            self.assertTrue(stage_r5_map.rename_cubemaps(bsp, "mp_mrvn_new"))
            result = bsp.read_bytes()
            offset, length = struct.unpack_from("<2I", result, entry)
            with zipfile.ZipFile(io.BytesIO(result[offset:offset + length])) as archive:
                self.assertEqual(archive.namelist(), ["materials/maps/mp_mrvn_new/cubemaps.hdr.vtf", "materials/maps/m/other.txt"])
                self.assertEqual((archive.read(archive.namelist()[0]), archive.comment), (b"cube", b"XZP1 0"))
            self.assertFalse(stage_r5_map.rename_cubemaps(bsp, "mp_mrvn_new"))

    def test_level_script_sets_a_drop_ship_height_and_leaves_its_riders(self):
        script = stage_r5_map.level_script("mp_x", (-100, -200, -10), (300, 200, 990), (1, 2, 16))
        self.assertIn("vector start = <1.0,2.0,88.0>", script)
        self.assertIn("SURVIVAL_SetMapCenter( <100.0,0.0,0> )", script)
        self.assertIn("SURVIVAL_SetMapDelta( 1512.0 )", script)
        self.assertIn("SURVIVAL_PlaceGroundItems()", script)
        self.assertLess(script.index("player.GetParent()"), script.index("player.SetOrigin"))
        self.assertEqual(script.count("{"), script.count("}"))
        self.assertNotIn("SURVIVAL_", stage_r5_map.level_script("mp_x", (0, 0, 0), (1, 1, 1), (0, 0, 0), survival=False))
        self.assertNotIn("MRVN_SpawnPlayers", script)
        self.assertIn("p.x < -612.0", script)
        self.assertIn("p.x < -100.0", stage_r5_map.level_script("mp_x", (-100, -200, -10), (300, 200, 990), (1, 2, 16), pad=0))

    def test_level_script_spawns_players_where_tdm_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            spawn, script = (Path(folder) / f"m_{p}.ent" for p in ("spawn", "script"))
            point = '{\n"origin" "%s"\n"classname" "%s"\n"angles" "0 90 0"\n}\n'
            script.write_text(point % ("0 0 8", "info_player_start"))
            self.assertEqual(stage_r5_map.player_spawns(spawn, script), [((0, 0, 8), 90)])
            spawn.write_text("".join(point % p for p in (("1 2 3", "info_spawnpoint_human_start"), ("1 2 3", "info_spawnpoint_human"),
                                                         ("4 5 6", "info_spawnpoint_human"), ("7 8 9", "info_spawnpoint_titan"))))
            places = stage_r5_map.player_spawns(spawn, script)
            self.assertEqual(places, [((1, 2, 3), 90), ((4, 5, 6), 90)])
        text = stage_r5_map.level_script("mp_x", (0, 0, 0), (1, 1, 1), (0, 0, 0), spawns=places)
        self.assertIn("places = [ <1.0,2.0,3.0>, <4.0,5.0,6.0> ]", text)
        self.assertIn("thread MRVN_SpawnPlayers()", text)
        # without the capacity the ammo pool stays empty in tdm and the pistol never reloads
        self.assertLess(text.index("AmmoPool_SetCapacity( 65535 )"), text.index("AmmoPool_SetCount( ammoType, 60 )"))
        self.assertEqual(text.count("{"), text.count("}"))


if __name__ == "__main__":
    unittest.main()
