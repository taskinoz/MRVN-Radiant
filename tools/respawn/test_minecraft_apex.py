"""Dense importer checks independent of native game assets."""
import unittest
from unittest.mock import patch
import numpy as np
import build_minecraft_apex as port


class SurfaceTests(unittest.TestCase):
    def test_exposure_matches_neighbor_queries(self):
        rng=np.random.default_rng(42)
        solid=rng.random((7,5,9))>.35
        masks=port.exposure(solid)
        for p in np.ndindex(solid.shape):
            for i,face in enumerate(port.mc.FACES):
                q=tuple(p[a]+port.mc.STEPS[face][a] for a in range(3))
                inside=all(0<=q[a]<solid.shape[a] for a in range(3))
                self.assertEqual(bool(masks[i][p]),not(inside and solid[q]))

    def test_sealed_interior_is_not_a_surface(self):
        solid=np.ones((3,3,3),bool)
        masks=port.exposure(solid)
        self.assertFalse(any(m[1,1,1] for m in masks))
        solid[1,2,1]=False
        self.assertTrue(port.exposure(solid)[1][1,1,1])

    def test_chunk_axis_order_and_cropped_negative_origin(self):
        values=np.zeros(4096,dtype=int)
        values[3+5*16+7*256]=1
        chunk=((-32,32,-16),[{'Name':'minecraft:air'},{'Name':'minecraft:stone'}],values)
        with patch.object(port,'sections',return_value=iter([chunk])):
            volume,states=port.palette_volume('unused',[-30,36,-12,-20,44,-4])
        self.assertEqual(volume.shape,(11,9,9))
        self.assertEqual(states[int(volume[1,3,1])]['Name'],'minecraft:stone')
        self.assertEqual(np.count_nonzero(volume),1)

    def test_transform_keeps_full_island_at_original_scale(self):
        self.assertEqual(port.transform(port.ANCHOR),(0,0,0))
        self.assertEqual(port.transform((-1077,65,-1120)),(24000,24000,48))

    def test_survival_height_matches_on_both_vms_and_ground_reset_is_authored(self):
        script=port.survival_level_script((-35500,-35500,-2000),(35500,35500,12000),(-24,936,-236))
        self.assertIn('SURVIVAL_SetPlaneHeight( 8192 )',script)
        self.assertIn('Freefall_SetPlaneHeight( 8192 )',script)
        self.assertIn('player.GetPlayerNetBool( "playerInPlane" )',script)
        self.assertIn('<-24.0,936.0,-236.0>',script)
        self.assertEqual(script.count('#if'),script.count('#endif'))
        self.assertIn('SERVER || CLIENT',port.shared_rson(port.LEVEL))


if __name__=='__main__':unittest.main()
