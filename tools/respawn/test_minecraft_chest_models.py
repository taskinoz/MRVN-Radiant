"""Geometry and scoped native-hook regression checks. GPL-2.0-or-later."""
import math
import unittest

from build_minecraft_chest_models import cube
from package_minecraft_chests import patch_camera, patch_lootbin, script


class ChestTests(unittest.TestCase):
    def test_faces_have_outward_winding(self):
        for material, vertices in cube((-21,-21,0),(21,21,30),'test',0):
            a,b,c = [v[0] for v in vertices]
            u = [b[i]-a[i] for i in range(3)]
            v = [c[i]-a[i] for i in range(3)]
            cross = (u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
            self.assertGreater(sum(cross[i]*vertices[0][1][i] for i in range(3)),0)
            for _,normal,uv,bone in vertices:
                self.assertTrue(all(0 <= n <= 1 for n in uv))

    def test_hook_is_scoped_idempotent_and_fails_on_unknown_source(self):
        native = '\tif( GetCurrentPlaylistVarBool("lootbin_loot_enable", true) == true)\n\tvector ang = AnglesCompose( lootbin.GetAngles(), <10, 0, 0> )'
        native += '\n' + 'LOOT_BIN_CLOSABLE || GetCurrentPlaylistVarBool( "lootbins_infinite", false )\n' * 2
        native += '\tif ( !LootBin_IsOpen( lootBin ) )\n\t\tanythingToOpen = true'
        for action in ('open', 'close'):
            native += f'\n\tif ( IsValid( lootbinParent ) )\n\t\twaitthread PlayAnim( lootbin, "loot_bin_01_{action}", lootbinParent, "ref" )'
        patched = patch_lootbin(native)
        self.assertEqual(patch_lootbin(patched),patched)
        self.assertEqual(patched.count('GetMapName() == "mp_mrvn_minecraft_survival_games"'),3)
        with self.assertRaises(AssertionError):
            patch_lootbin('unknown native code')

    def test_model_sizes_and_rolls_preserved(self):
        text = script([dict(size='single',origin=[1,2,3],angles=[0,90,0],id='single'),
                       dict(size='double',origin=[4,5,6],angles=[0,0,0],id='double')])
        self.assertIn('"single", 1 )',text)
        self.assertIn('"double", 2 )',text)
        self.assertIn('FlagWait( "EntitiesDidLoad" )',text)
        self.assertIn('InitLootBin( bin )',text)

    def test_waiting_camera_patch_is_scoped_and_repeatable(self):
        native='if( GetCurrentPlaylistVarBool( "r5reloaded_AnimatedCharacterSelect", true ) )\n\tswitch(map)\n\t{\n\t\tcase "mp_rr_desertlands_64k_x_64k":\n\t\tbreak\n\t}\n'
        once=patch_camera(native)
        self.assertEqual(patch_camera(once),once)
        self.assertIn('case "mp_mrvn_minecraft_survival_games":',once)
        self.assertIn('( GetMapName() != "mp_mrvn_minecraft_survival_games" && GetCurrentPlaylistVarBool',once)
        self.assertIn('case "mp_rr_desertlands_64k_x_64k":',once)
        with self.assertRaises(AssertionError):patch_camera('unknown')

    def test_door_leaf_turns_around_for_negative_hinges(self):
        row=dict(origin=[1,2,3],angles=[0,90,0],id='d',model='iron_negative')
        text=script([],[row,dict(row,model='iron_positive',id='e')])
        self.assertIn('MRVN_MinecraftDoor( <1,2,3>, <0,270,0>, "d" )',text)
        self.assertIn('MRVN_MinecraftDoor( <1,2,3>, <0,90,0>, "e" )',text)

    def test_chest_front_uses_the_latch_strip_upside_down(self):
        front=[v for m,vs in cube((-21,-21,0),(21,21,30),'t',0,(0,19),(14,10,14)) for v in vs if v[1]==(1,0,0)]
        self.assertTrue(all(42/64<=v[2][0]<=56/64 for v in front))
        top=[v[2][1] for v in front if v[0][2]==30];bottom=[v[2][1] for v in front if v[0][2]==0]
        self.assertLess(max(top),min(bottom))  # sheet row 43 (low v) is the top edge


if __name__ == '__main__':
    unittest.main()
