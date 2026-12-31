"""Regression for collapsed retail debris triangles. GPL-2.0-or-later."""
import unittest
import numpy as np
from build_source_ports import prop_charts, choose_spawns
from types import SimpleNamespace


class PropChartsTests(unittest.TestCase):
    def test_collapsed_zero_normal_triangle_is_not_exported(self):
        positions=np.array([[0,0,0],[1,0,0],[0,1,0],[2,2,2]],float)
        normals=np.array([[0,0,-1]]*3+[[0,0,0]],float)
        charts=prop_charts(positions,normals,np.zeros((4,2)),np.array([[0,1,2],[3,3,3]]))
        self.assertEqual(len(charts),1)
        vertices,indices=charts[0]
        self.assertEqual(len(indices),3)
        self.assertEqual(len(vertices),3)
        self.assertTrue(all(np.linalg.norm(v[1])>0 for v in vertices))

    def test_entirely_collapsed_mesh_produces_no_charts(self):
        zeros=np.zeros((3,3))
        self.assertEqual(prop_charts(zeros,zeros,np.zeros((3,2)),np.array([[0,1,2]])),[])

    def test_deathmatch_sites_take_priority_over_single_player_start(self):
        entities=[dict(classname='info_player_deathmatch',origin=f'{i*256} 0 16') for i in range(8)]
        entities.append(dict(classname='info_player_start',origin='9999 9999 0'))
        teams=choose_spawns(SimpleNamespace(entities=entities),(0,0))
        self.assertEqual([len(teams[t]) for t in (2,3)],[4,4])
        self.assertTrue(set(teams[2]).isdisjoint(teams[3]))
        self.assertTrue(all(p[2]==16 for sites in teams.values() for p in sites))


if __name__=='__main__':unittest.main()
