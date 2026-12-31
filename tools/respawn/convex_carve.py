"""Convex brush subtraction used when joining independently sealed Source levels."""
from dataclasses import dataclass
from itertools import combinations
import re
import numpy as np

EPS = 0.005
POINT = r'\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)'


def face_hull(vertices, indices, normal):
    """Boundary of a planar face; collinear/interior points are not hull edges."""
    axes=[a for a in range(3) if a!=int(np.argmax(np.abs(normal)))]
    ordered=sorted(indices,key=lambda i:tuple(vertices[i,axes]))
    def cross(a,b,c):
        u=vertices[b,axes]-vertices[a,axes];v=vertices[c,axes]-vertices[a,axes]
        return u[0]*v[1]-u[1]*v[0]
    def chain(order):
        result=[]
        for i in order:
            while len(result)>1 and cross(result[-2],result[-1],i)<=EPS*EPS:result.pop()
            result.append(i)
        return result
    if len(ordered)<3:return []
    return chain(ordered)[:-1]+chain(ordered[::-1])[:-1]


@dataclass
class Poly:
    normals: np.ndarray
    distances: np.ndarray
    faces: list
    vertices: np.ndarray

    @property
    def bounds(self):
        return self.vertices.min(0), self.vertices.max(0)

    def clip(self, normal, distance, face):
        normal = np.asarray(normal, dtype=float)
        signed = self.vertices @ normal - distance
        if signed.max() <= EPS:
            return self
        if signed.min() >= -EPS:
            return None
        on = np.abs(self.vertices @ self.normals.T-self.distances) < EPS*4
        points = self.vertices[signed <= EPS]
        edges=set()
        for i,n in enumerate(self.normals):
            hull=face_hull(self.vertices,np.flatnonzero(on[:,i]),n)
            for a,b in zip(hull,hull[1:]+hull[:1]):edges.add(tuple(sorted((a,b))))
        crossing=[(a,b) for a,b in edges if signed[a]*signed[b]<0]
        a=np.array([e[0] for e in crossing],dtype=int);b=np.array([e[1] for e in crossing],dtype=int)
        if len(a):
            t=signed[a]/(signed[a]-signed[b])
            points=np.vstack((points,self.vertices[a]+t[:,None]*(self.vertices[b]-self.vertices[a])))
        vertices = np.unique(np.round(points, 5), axis=0)
        if len(vertices) < 4 or np.linalg.matrix_rank(vertices[1:]-vertices[0], tol=EPS) < 3:
            return None
        normals=np.vstack((self.normals,normal));distances=np.append(self.distances,distance)
        faces=self.faces+[face]
        # Subtraction can apply hundreds of planes. Discard constraints that no
        # longer support a face, keeping later edge tests bounded by the hull.
        keep=[]
        for k,(n,d) in enumerate(zip(normals,distances)):
            surface=vertices[np.abs(vertices@n-d)<EPS*4]
            if len(surface)>=3 and np.linalg.matrix_rank(surface[1:]-surface[0],tol=EPS)>=2:
                keep.append(k)
        return Poly(normals[keep],distances[keep],[faces[k] for k in keep],vertices)

    def text(self):
        keep=[]
        for n,d,face in zip(self.normals,self.distances,self.faces):
            vertices=self.vertices[np.abs(self.vertices@n-d)<EPS*4]
            if len(vertices)>=3 and np.linalg.matrix_rank(vertices[1:]-vertices[0],tol=EPS)>=2:
                keep.append(face)
        if len(keep)<4:
            raise ValueError('Carved brush has fewer than four faces')
        return '{\n'+'\n'.join(keep)+'\n}'


def parse_brush(text, offset=(0,0,0)):
    offset=np.asarray(offset,dtype=float)
    faces=[];normals=[];distances=[]
    for line in text.splitlines():
        points=re.findall(POINT,line)
        if len(points)!=3:continue
        p=np.asarray(points,dtype=float)
        n=np.cross(p[2]-p[0],p[1]-p[0]);length=np.linalg.norm(n)
        if length<1e-8:continue
        n/=length;d=np.dot(n,p[0]+offset)
        line=re.sub(POINT,lambda m:'( '+' '.join(f'{float(m[k+1])+offset[k]:.5f}' for k in range(3))+' )',line)
        def uv(m):
            values=list(map(float,m[1].split()))
            if len(values)!=4:raise ValueError('Expected Valve 220 texture axes')
            values[3]-=np.dot(values[:3],offset)
            return '[ '+' '.join(f'{v:.7g}' for v in values)+' ]'
        line=re.sub(r'\[([^\]]+)\]',uv,line)
        parallel=next((i for i,q in enumerate(normals) if np.max(np.abs(q-n))<1e-6),None)
        if parallel is not None:
            if d<distances[parallel]:normals[parallel]=n;distances[parallel]=d;faces[parallel]=line
        else:faces.append(line);normals.append(n);distances.append(d)
    n=np.asarray(normals);d=np.asarray(distances)
    if len(n)<4:raise ValueError('Not a convex brush')
    if len(n)>18:
        # Detailed prop collision hulls can have hundreds of planes. Enumerating
        # every plane triple is cubic; clip a containing cube instead.
        cube_n=np.vstack((np.eye(3),-np.eye(3)))
        cube_v=np.array([(x,y,z) for x in (-65536.,65536.) for y in (-65536.,65536.) for z in (-65536.,65536.)])
        poly=Poly(cube_n,np.full(6,65536.),[faces[0]]*6,cube_v)
        for k in sorted(range(len(n)),key=lambda i:-np.max(np.abs(n[i]))):
            poly=poly.clip(n[k],d[k],faces[k])
            if poly is None:raise ValueError('Empty source brush')
        return poly
    indices=np.array(list(combinations(range(len(n)),3)))
    matrices=n[indices];valid=np.abs(np.linalg.det(matrices))>1e-7
    vertices=np.linalg.solve(matrices[valid],d[indices[valid]][...,None])[...,0]
    vertices=vertices[np.all(vertices@n.T<=d+EPS,axis=1)]
    vertices=np.unique(np.round(vertices,5),axis=0)
    if len(vertices)<4:raise ValueError('Empty source brush')
    return Poly(n,d,faces,vertices)


def subtract(poly, normals, distances, cap_face):
    """Disjoint convex pieces of poly outside a convex cutter; preserve face UVs."""
    if any(np.min(poly.vertices@n-d)>=-EPS for n,d in zip(normals,distances)):
        return [poly]
    pieces=[];inside=poly
    for n,d in zip(normals,distances):
        outside=inside.clip(-np.asarray(n),-d,cap_face(-np.asarray(n),-d))
        if outside is not None:pieces.append(outside)
        inside=inside.clip(n,d,cap_face(n,d))
        if inside is None:break
    return pieces
