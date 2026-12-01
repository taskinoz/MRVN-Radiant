"""Dense importer checks independent of native game assets."""
import math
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
        self.assertNotIn('Distance2D',script)
        domed=port.survival_level_script((-9,-9,-9),(9,9,9),(0,0,0),(24,-456,24064))
        self.assertIn('( Distance2D( p, <24.0,-456.0,0> ) > 24064.0 || p.x <',domed)
        self.assertIn('SERVER || CLIENT',port.shared_rson(port.LEVEL))

    def test_glass_faces_between_cells_are_hidden(self):
        cubes=port.glass_cubes({(0,0,0),(1,0,0)})
        faces=port.mc.FACES
        # Shared sides disappear; outer sides remain for the transparent block.
        self.assertEqual(cubes[(0,0,0)][faces.index('east')],'_hidden')
        self.assertEqual(cubes[(1,0,0)][faces.index('west')],'_hidden')
        self.assertEqual(cubes[(0,0,0)][faces.index('west')],'glass')
        self.assertEqual(cubes[(1,0,0)][faces.index('up')],'glass')

    def test_sphere_fit_recovers_the_shell_and_ignores_interior_panes(self):
        centre,rng=np.array((4.5,20.5,-9.5)),17.0
        cells=set()
        for x in range(-20,30):
            for y in range(-5,45):
                for z in range(-30,15):
                    if abs(np.linalg.norm((x+.5,y+.5,z+.5)-centre)-rng)<.6:cells.add((x,y,z))
        cells.update({(4,20,-9),(5,20,-9),(4,21,-9)})  # panes inside, not on the shell
        found,radius=port.sphere_fit(cells)
        np.testing.assert_allclose(found,centre,atol=.35)
        self.assertAlmostEqual(radius,rng,delta=.35)

    def test_glass_shell_separates_the_enclosure_from_interior_panes(self):
        cells={(100,0,0),(101,0,0),(0,0,0)}
        shell,panes=port.glass_shell(cells,(100.5,0.5,0.5),1.0)
        self.assertEqual(panes,{(0,0,0)})
        self.assertEqual(shell,cells-panes)

    def test_glass_dome_patches_sit_on_the_sphere_and_tile_per_block(self):
        centre,radius=(4.5,64.5,-9.5),17.0
        patches=port.glass_dome('world/glass',centre,radius,sectors=8,band=8)
        r=radius*port.SCALE
        self.assertEqual(len(patches),8*round(2*r/(8*port.SCALE)))
        import re
        points=[tuple(float(v) for v in g) for g in
                re.findall(r'\( (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) \)',
                           '\n'.join(patches).replace('( 3 3 0 0 0 )',''))]
        self.assertTrue(points)
        r=radius*port.SCALE
        cx,cy,cz=port.transform(centre)
        for x,y,z,u,v in points:
            # Patch vertices are on the sphere, and one texture tile covers a block.
            self.assertAlmostEqual(np.linalg.norm((x-cx,y-cy,z-cz)),r,delta=1e-3)
        # Each sector spans its share of whole block tiles, from a wrapped start.
        tiles=round(math.tau*r/port.SCALE)
        for i in range(0,len(points),9):
            patch_points=points[i:i+9]
            self.assertAlmostEqual(patch_points[6][3]-patch_points[0][3],tiles/8,delta=1e-3)
            self.assertLess(patch_points[0][3],1)

    def test_glass_dome_faces_inward(self):
        patch=port.glass_dome('m',(0,64,0),100.0,sectors=8)[0]
        import re
        p=[np.array([float(v) for v in g]) for g in
           re.findall(r'\( (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) -?[\d.]+ -?[\d.]+ \)',patch)]
        # Same row/column order as minecraft_scenery.sky_dome, which faces inward.
        sky=port.sky_dome('m','f',radius=1000,base=0,height=1000)[2]
        q=[np.array([float(v) for v in g]) for g in
           re.findall(r'\( (-?[\d.e+-]+) (-?[\d.e+-]+) (-?[\d.e+-]+) -?[\d.e+-]+ -?[\d.e+-]+ \)',sky)]
        side=lambda v,c:np.dot(np.cross(v[3]-v[0],v[1]-v[0]),v[4]-c)
        self.assertEqual(np.sign(side(p,np.array(port.transform((0,64,0))))),np.sign(side(q,np.zeros(3))))


if __name__=='__main__':unittest.main()
