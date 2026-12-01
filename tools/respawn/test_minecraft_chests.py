import unittest
from minecraft_chests import placements


def chest(x,y,z,facing='north',kind='single',name='chest'):
    return (x,y,z,{'Name':'minecraft:'+name,'Properties':{'facing':facing,'type':kind}})


class ChestPlacementTests(unittest.TestCase):
    def test_single_is_at_block_center_and_preserves_facing(self):
        expected={'north':90,'south':-90,'east':0,'west':180}
        for facing,yaw in expected.items():
            r=placements([chest(0,2,0,facing)],anchor=(0,0,0))[0]
            self.assertEqual(r['origin'],[24,-24,96])
            self.assertEqual(r['angles'],[0,yaw,0])
            self.assertEqual(r['max_loot_entities'],2)

    def test_double_chest_pairs_all_four_orientations(self):
        for facing,delta in {'north':(1,0),'south':(-1,0),'east':(0,1),'west':(0,-1)}.items():
            rows=[chest(0,2,0,facing,'left'),chest(delta[0],2,delta[1],facing,'right')]
            result=placements(rows,anchor=(0,0,0))
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]['size'],'double')
            self.assertEqual(result[0]['max_loot_entities'],4)
            self.assertEqual(placements(list(reversed(rows)),anchor=(0,0,0)),result)

    def test_single_neighbors_and_different_chest_kinds_stay_separate(self):
        self.assertEqual(len(placements([chest(0,0,0),chest(1,0,0)])),2)
        rows=[chest(0,0,0,kind='left'),chest(1,0,0,kind='right',name='trapped_chest')]
        self.assertEqual(len(placements(rows)),2)

    def test_cropped_half_is_kept_and_wrong_facing_does_not_pair(self):
        r=placements([chest(0,0,0,kind='left')])[0]
        self.assertTrue(r['cropped_half'])
        self.assertEqual(r['size'],'single')
        self.assertEqual(len(placements([chest(0,0,0,kind='left'),chest(1,0,0,'south','right')])),2)


if __name__=='__main__':unittest.main()
