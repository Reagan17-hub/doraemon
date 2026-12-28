"""ORBIT / 60 LAB Rev.C. One-piece, passive inspection cradle. Dimensions in mm.

Stand-alone build from this source in a copy. Z=0 lies on the print bed.
Look down at the exposed PCB rear. +Y points to J1. -X points to J4.
Contact faces sit at Z=16. The plate is not a drill jig or a probe guide.
"""
from pathlib import Path
from math import sqrt, hypot, atan2, pi, tan, sin, cos, radians
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from shapely.geometry.polygon import orient
from OCP.gp import gp_Pnt, gp_Vec, gp_Ax2, gp_Dir
from OCP.GC import GC_MakeArcOfCircle
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeEdge,
                               BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon)
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeCone
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse, BRepAlgoAPI_Cut
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.StlAPI import StlAPI_Writer
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder

ROOT = Path(__file__).resolve().parents[1]
NAME = "Orbit60Lab-Cradle"
A = 94.75241/2
FRAME = 4.0
SEAT = 16.
TAB = .8
MARK = .8
PEG = 1.20
PEG_TOP = .90
SPOTS = [(-A,A),(A,A),(-A,-A),(A,-A),(-19.60,68.50),(19.60,68.50)]
CONTACT = [3.20]*4 + [1.80]*2
NAMES = ['NW','NE','SW','SE','J1-L','J1-R']
FOOT = 4.6
CROWN = 11.0
LEGEND = [('4','3V3'),('3','VBUS'),('2','GND'),('1','V5P')]

def vadd(a,b):return a[0]+b[0], a[1]+b[1]
def vsub(a,b):return a[0]-b[0], a[1]-b[1]
def mult(a,n):return a[0]*n, a[1]*n
def unit(a):return mult(a,1/hypot(*a))
def vertex(a,z):return gp_Pnt(*a,z)

def rounded(points,radii,z):
    # Fillets computed from true circular arcs for both convex and reentrant corners.
    turns=[]
    for i,(p,r) in enumerate(zip(points,radii)):
        u=unit(vsub(points[i-1],p))
        v=unit(vsub(points[(i+1)%len(points)],p))
        bisector=unit(vadd(u,v))
        alpha=atan2(abs(u[0]*v[1]-u[1]*v[0]),u[0]*v[0]+u[1]*v[1])/2
        reach=r/tan(alpha)
        mid=vadd(p,mult(bisector,r/sin(alpha)-r))
        turns.append((vadd(p,mult(u,reach)),mid,vadd(p,mult(v,reach)),reach))
    w=BRepBuilderAPI_MakeWire()
    for i,(begin,mid,end,reach) in enumerate(turns):
        prev=turns[i-1]
        if prev[3]+reach>=hypot(*vsub(points[i],points[i-1]))-.01:
            raise ValueError(f'Overlapping corner at {points[i]}')
        w.Add(BRepBuilderAPI_MakeEdge(vertex(prev[2],z),vertex(begin,z)).Edge())
        curve=GC_MakeArcOfCircle(*[vertex(a,z)for a in (begin,mid,end)]).Value()
        w.Add(BRepBuilderAPI_MakeEdge(curve).Edge())
    return w.Wire()

def filleted_prism(pts,radii,z,t):
    w=rounded(pts,radii,z)
    face=BRepBuilderAPI_MakeFace(w).Face()
    return BRepPrimAPI_MakePrism(face,gp_Vec(0,0,t)).Shape()

def combine(a,b,minus=False):
    operation=(BRepAlgoAPI_Cut if minus else BRepAlgoAPI_Fuse)(a,b)
    operation.Build()
    if not operation.IsDone():
        raise RuntimeError('Boolean operation failed')
    operation.SimplifyResult(True,True)
    return operation.Shape()

def batch(shapes):
    c=TopoDS_Compound()
    b=BRep_Builder()
    b.MakeCompound(c)
    for item in shapes: b.Add(c,item)
    return c

def column(x,y,base,top,r,rt=None):
    ax=gp_Ax2(gp_Pnt(x,y,base),gp_Dir(0,0,1))
    if rt is None:
        return BRepPrimAPI_MakeCylinder(ax,r,top-base).Shape()
    return BRepPrimAPI_MakeCone(ax,r,rt,top-base).Shape()

def chassis():
    body=Polygon(SPOTS).convex_hull
    rail=5.60
    inside=list(body.buffer(-4.80,join_style='mitre').exterior.coords)[:-1]
    left=[(x,y) for x,y in body.buffer(rail,join_style='mitre').exterior.coords if x<0 and y>0]
    top,outer=max(left,key=lambda p:p[1]),min(left,key=lambda p:p[0])
    a=A+rail
    outline=[(-a,-a),(a,-a),(a,48.),(62.,67.),(82.,67.),(82.,92.4),
             (14.,92.4),(14.,74.1),top,outer]
    deck=filleted_prism(outline,[rail,rail,9.,6.,4.,4.,4.,3.,rail,rail],0.,FRAME)
    deck=combine(deck,filleted_prism(inside,[6.8]*6,-1.,FRAME+2.),True)
    relief=[(31.,68.),(50.1,54.3),(56.8,68.)]
    return combine(deck,filleted_prism(relief,[1.8,2.5,3.],-1.,FRAME+2.),True)

# Single-line glyphs in a 3 x 5 cell. No font files are needed for the STEP.
GLYPH = {
    '1':[[(.35,3.8),(1.65,5),(1.65,0)],[(.1,0),(3,0)]],
    '2':[[(0,4),(1,5),(2,5),(3,4),(3,3.2),(0,0),(3,0)]],
    '3':[[(0,5),(3,5),(1,2.85),(2.2,2.85),(3,2),(3,.8),(2.2,0),(.7,0),(0,.65)]],
    '4':[[(2.35,0),(2.35,5),(0,1.6),(3,1.6)]],
    '5':[[(3,5),(0,5),(0,2.85),(2.15,2.85),(3,2.1),(3,.8),(2.15,0),(.8,0),(0,.65)]],
    'B':[[(0,0),(0,5),(2.1,5),(3,4.3),(3,3.3),(2.1,2.55),(0,2.55)],
         [(2.1,2.55),(3,1.8),(3,.7),(2.1,0),(0,0)]],
    'D':[[(0,0),(0,5),(1.7,5),(3,3.9),(3,1.1),(1.7,0),(0,0)]],
    'G':[[(3,4.25),(2.25,5),(.75,5),(0,4.25),(0,.75),(.75,0),(3,0),(3,2.25),(1.7,2.25)]],
    'N':[[(0,0),(0,5),(3,0),(3,5)]],
    'J':[[(3,5),(3,.8),(2.15,0),(.85,0),(0,.8),(0,1.45)],[(1.35,5),(3,5)]],
    'P':[[(0,0),(0,5),(2.2,5),(3,4.25),(3,3),(2.2,2.25),(0,2.25)]],
    'S':[[(3,4.25),(2.2,5),(.8,5),(0,4.25),(0,3.3),(.8,2.6),(2.2,2.6),(3,1.85),(3,.75),(2.2,0),(.8,0),(0,.75)]],
    'U':[[(0,5),(0,.8),(.8,0),(2.2,0),(3,.8),(3,5)]],
    'V':[[(0,5),(1.5,0),(3,5)]],
}
def markings():
    polys=[]
    def stroke(vertices,width):
        polys.append(LineString(vertices).buffer(width/2,cap_style='square',join_style='mitre',mitre_limit=1.45))
    def text(label,cx,cy,sx,sy,w,gap,turn=0):
        for i,ch in enumerate(label):
            dx=(i-(len(label)-1)/2)*(sx*3+gap)
            for line in GLYPH[ch]:
                u=[(dx+(x-1.5)*sx,(y-2.5)*sy) for x,y in line]
                if turn:u=[(-y,x)for x,y in u]
                stroke([(cx+x,cy+y)for x,y in u],w)
    for i,(digit,name) in enumerate(LEGEND):
        x=23.7+i*16.2
        text(digit,x,87.0,1.20,1.10,1.04,1.5)
        text(name,x,79.6,.73,.87,.80,1.72)
        if digit=='2':stroke([(x-5.65,75.38),(x+5.65,75.38)],.92)
        if i<3:stroke([(x+8.1,84.1),(x+8.1,89.55)],.84)
    text('J1',-3.2,68.75,.9,.96,.85,1.65)
    polys.append(Polygon([(2.9,66.75),(8.1,66.75),(5.5,71.)]))
    text('J4',-A,-4.05,.9,.97,.85,1.6,1)
    polys.append(Polygon([(-A+1.8,3.2),(-A+1.8,8.4),(-A-2.55,5.8)]))
    collection=unary_union(polys)
    return [orient(p.simplify(.006),sign=1.)for p in collection.geoms]

def plaque(polys):
    def path(ring):
        wire=BRepBuilderAPI_MakePolygon()
        for xy in list(ring.coords)[:-1]:wire.Add(vertex(xy,FRAME-.2))
        wire.Close()
        return wire.Wire()
    def relief(poly):
        f=BRepBuilderAPI_MakeFace(path(poly.exterior))
        for h in poly.interiors:f.Add(path(h))
        return BRepPrimAPI_MakePrism(f.Face(),gp_Vec(0,0,MARK+.2)).Shape()
    return batch([relief(p)for p in polys])

def cradle():
    rails=chassis()
    supports=[]
    for i,((x,y),r) in enumerate(zip(SPOTS,CONTACT)):
        stem=combine(column(x,y,FRAME,CROWN,FOOT,r),column(x,y,CROWN,SEAT,r))
        if i<2:
            stub=combine(column(x,y,SEAT,SEAT+TAB,PEG),column(x,y,SEAT+TAB,SEAT+TAB+.2,PEG,PEG_TOP))
            stem=combine(stem,stub)
        supports.append(stem)
    model=combine(combine(rails,batch(supports)),plaque(markings()))
    it=TopExp_Explorer(model,TopAbs_SOLID)
    count=0
    while it.More():count+=1; it.Next()
    if count!=1 or not BRepCheck_Analyzer(model).IsValid():
        raise RuntimeError(f'Expected one healthy solid, found {count}')
    return model

def save(root=ROOT):
    model=cradle()
    st=STEPControl_Writer()
    if st.Transfer(model,STEPControl_AsIs)!=IFSelect_RetDone or st.Write(str(root/(NAME+'.step')))!=IFSelect_RetDone:
        raise RuntimeError('STEP write failed')
    mesh=BRepMesh_IncrementalMesh(model,.012,False,.065,False)
    if not mesh.IsDone():raise RuntimeError('Mesh failed')
    out=StlAPI_Writer()
    out.ASCIIMode=False
    if not out.Write(model,str(root/(NAME+'.stl'))):raise RuntimeError('STL write failed')
    print('One passive cradle, printed in inspection orientation. Dimensions in mm.')

if __name__=='__main__':save()
