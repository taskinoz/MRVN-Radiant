import unittest
import numpy as np
from convex_carve import parse_brush,subtract
from build_source_ports import valve_box,valve_face

def cap(n,d):return valve_face(n,d,'world/test',(1,0,0,0),(0,1,0,0))

class CarveTests(unittest.TestCase):
    def test_translate_and_reparse(self):
        p=parse_brush(valve_box((0,0,0),(10,20,30),'world/test'),(100,-50,7))
        np.testing.assert_allclose(p.bounds,[[100,-50,7],[110,-30,37]])
        np.testing.assert_allclose(parse_brush(p.text()).bounds,p.bounds)

    def test_remove_central_corridor_preserves_volume(self):
        p=parse_brush(valve_box((0,0,0),(10,10,10),'world/test'))
        cutter=parse_brush(valve_box((3,-1,-1),(7,11,11),'world/test'))
        pieces=subtract(p,cutter.normals,cutter.distances,cap)
        volume=sum(np.prod(hi-lo) for lo,hi in (v.bounds for v in pieces))
        self.assertAlmostEqual(volume,600)
        self.assertEqual(len(pieces),2)
        for piece in pieces:
            q=parse_brush(piece.text());self.assertEqual(len(q.vertices),8)
            self.assertFalse(np.any(np.all((q.vertices>[3.01,0,0])&(q.vertices<[6.99,10,10]),axis=1)))

    def test_disjoint_and_complete_removal(self):
        p=parse_brush(valve_box((0,0,0),(10,10,10),'world/test'))
        for lo,hi,count in [((20,20,20),(30,30,30),1),((-1,-1,-1),(11,11,11),0)]:
            cutter=parse_brush(valve_box(lo,hi,'world/test'))
            self.assertEqual(len(subtract(p,cutter.normals,cutter.distances,cap)),count)

    def test_oblique_cut_keeps_expected_half_space(self):
        p=parse_brush(valve_box((0,0,0),(10,10,10),'world/test'))
        n=np.array([[1.,1.,0.]])/np.sqrt(2)
        pieces=subtract(p,n,np.array([10./np.sqrt(2)]),cap)
        self.assertEqual(len(pieces),1)
        result=parse_brush(pieces[0].text())
        samples=np.array([(x+.37,y+.41,z+.29) for x in range(10) for y in range(10) for z in range(10)])
        retained=np.all(samples@result.normals.T<=result.distances+0.001,axis=1)
        np.testing.assert_array_equal(retained,samples[:,0]+samples[:,1]>=10)

    def test_many_plane_collision_hull(self):
        faces=[cap([0,0,-1],0),cap([0,0,1],10)]
        for angle in np.linspace(0,2*np.pi,64,endpoint=False):
            faces.append(cap([np.cos(angle),np.sin(angle),0],10))
        poly=parse_brush('{\n'+'\n'.join(faces)+'\n}')
        np.testing.assert_allclose(poly.bounds,[[-10,-10,0],[10,10,10]],atol=.002)
        self.assertEqual(len(poly.vertices),128)

    def test_redundant_collision_planes_do_not_create_diagonal_edges(self):
        text=valve_box((0,0,0),(10,10,10),'world/test')
        faces=[line for line in text.splitlines() if line.startswith('(')]
        poly=parse_brush('{\n'+'\n'.join(faces*100)+'\n}')
        self.assertEqual(len(poly.vertices),8)
        self.assertEqual(len(poly.faces),6)

if __name__=='__main__':unittest.main()
