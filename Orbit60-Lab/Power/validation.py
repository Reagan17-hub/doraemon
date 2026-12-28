"""Checks independent of the Rev.C footprint coordinates and load budget."""
import numpy as np
import math
from shapely import Point,box
import qdldl
from sheets import Mesh,RHO
from copper import Area,PointRef,require

def remap(mesh,zero,source):
    free=~(zero|source)
    mesh.map=np.zeros(len(mesh.xy),dtype=np.int32)
    mesh.map[source]=1
    mesh.map[free]=np.arange(free.sum())+2
    mesh.n=int(free.sum())+2

def solve_plate(mesh):
    K=mesh.stiffness(15.2)
    rhs=np.zeros(mesh.n)
    rhs[1]=100
    u=np.zeros(mesh.n)
    u[1:]=qdldl.Solver(K[1:,1:].tocsc()).solve(rhs[1:])
    return u
def checks():
    desc={}
    a=Area(4,'test',box(0,0,10,2),{},'strip')
    m=Mesh(a,[],(.015,.015,0))
    x=m.xy[:,0]
    remap(m,x<1e-6,x>10-1e-6)
    u=solve_plate(m)
    expected=100*(1.7241e-8/15.2e-6*1000)*(10/2)
    err=abs(u[1]-expected)
    linear=np.max(abs(u[m.map]-x*expected/10))
    require(max(err,linear)<1e-7,'rectangular sheet')
    desc['rectangle']=dict(width_mm=2,length_mm=10,current_ma=100,thickness_um=15.2,
        expected_uv=expected,mesh_uv=float(u[1]),max_linear_error_uv=float(linear),triangles=len(m.tri))
    # Analytic solution for a concentric annulus. The outer boundary is tied,
    # the inner ring receives the current. Use a separate, very fine reference.
    ro,ri=5,.15
    ring=Point(0,0).buffer(ro,quad_segs=256).difference(Point(0,0).buffer(ri,quad_segs=64))
    inner=PointRef('contact','test',(0,0),ri*2,(0,0,0,0,ri*2),12)
    m=Mesh(Area(4,'test',ring,{'contact':inner},'annulus'),['contact'],(.0016,.0016,0))
    remap(m,m.mark==1,m.mark==2)
    u=solve_plate(m)
    expected=100*(1.7241e-8/15.2e-6*1000)*math.log(ro/ri)/(2*math.pi)
    error=(u[1]/expected-1)*100
    require(abs(error)<.25,f'annulus {error}%')
    desc['annulus']=dict(outer_radius_mm=ro,inner_radius_mm=ri,current_ma=100,thickness_um=15.2,
        expected_uv=expected,mesh_uv=float(u[1]),error_pct=float(error),triangles=len(m.tri))
    return desc

def reciprocal(network):
    # Inject 1 mA at each LED terminal with all other loads turned off.
    # For a passive linear sheet, Z(Di,Dj) must equal Z(Dj,Di).
    pin=1 if network.net=='V5P' else 3
    nodes=[f'D{i}.{pin}'for i in range(1,61)]
    ids=[network.terminal(k)for k in nodes]
    z=np.empty((60,60))
    for j,name in enumerate(nodes):
        u,rhs=network.solution({name:1.})
        z[:,j]=u[ids]
    residual=np.max(abs(z-z.T))
    require(residual<1e-7 and np.all(np.diag(z)>0),'reciprocity')
    return z,float(residual)
if __name__=='__main__':
    print(checks())
