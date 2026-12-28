"""Read STEP geometry from the distribution. No EDA installation is used."""
import csv
from math import pi, dist, hypot
import numpy as np
import trimesh, manifold3d
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.gp import gp_Trsf, gp_Pnt
from OCP.TopLoc import TopLoc_Location
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.STEPControl import STEPControl_Reader
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool as ST
from OCP.TDocStd import TDocStd_Document
from OCP.TDataStd import TDataStd_Name
from OCP.TCollection import TCollection_ExtendedString as E
from OCP.TDF import TDF_LabelSequence
from OCP.TopAbs import TopAbs_WIRE, TopAbs_FACE
from cradle import *
from contacts import digest,read

def bounds(shape):
    b=Bnd_Box()
    BRepBndLib.AddOptimal_s(shape,b,False,False)
    return list(b.Get())

def nearest(a,b):
    op=BRepExtrema_DistShapeShape(a,b)
    assert op.IsDone() and op.NbSolution()>0
    return op.Value()

def volume(shape):
    p=GProp_GProps()
    BRepGProp.VolumeProperties_s(shape,p)
    return p.Mass()

def common(a,b):
    op=BRepAlgoAPI_Common(a,b)
    assert op.IsDone()
    return abs(volume(op.Shape()))

def items(shape,kind):
    it=TopExp_Explorer(shape,kind)
    while it.More():
        yield it.Current()
        it.Next()

def labels(fn,*args):
    q=TDF_LabelSequence()
    fn(*args,q)
    return [q.Value(i+1)for i in range(q.Length())]

def same_shape(a,b,e=1.e-5):
    assert len(a)==len(b) and max(abs(x-y)for x,y in zip(a,b))<e,(a,b)

def get_cradle():
    file=ROOT/(NAME+'.step')
    rd=STEPControl_Reader()
    assert rd.ReadFile(str(file))==IFSelect_RetDone and rd.TransferRoots()==1
    part=rd.OneShape()
    assert BRepCheck_Analyzer(part).IsValid() and len(list(items(part,TopAbs_SOLID)))==1
    v=volume(part)
    assert v>0
    raw=cradle()
    assert abs(volume(raw)-v)<1.e-5
    same_shape(bounds(part),bounds(raw))
    # Read back the six coplanar feet and the two tips from the actual STEP.
    top=[b for b in map(bounds,items(part,TopAbs_FACE))if abs(b[2]-SEAT)<1.e-5 and abs(b[5]-SEAT)<1.e-5]
    pins=[b for b in map(bounds,items(part,TopAbs_FACE))if abs(b[2]-SEAT-1)<1.e-5]
    assert len(top)==6 and len(pins)==2,(top,pins)
    for (x,y),r in zip(SPOTS,CONTACT):
        same_shape(min(top,key=lambda b:dist((b[0],b[1]),(x-r,y-r))),[x-r,y-r,SEAT,x+r,y+r,SEAT])
    for (x,y)in SPOTS[:2]:
        same_shape(min(pins,key=lambda b:dist((b[0],b[1]),(x-PEG_TOP,y-PEG_TOP))),
                   [x-PEG_TOP,y-PEG_TOP,SEAT+1,x+PEG_TOP,y+PEG_TOP,SEAT+1])
    mesh=trimesh.load_mesh(ROOT/(NAME+'.stl'))
    assert mesh.is_watertight and mesh.is_winding_consistent and mesh.is_volume
    assert len(mesh.split(only_watertight=False))==1 and mesh.euler_number==-2
    assert (np.bincount(mesh.edges_unique_inverse)==2).all()
    assert mesh.area_faces.min()>0
    ext=manifold3d.Manifold(manifold3d.Mesh(np.array(mesh.vertices,dtype='float32'),
                                             np.array(mesh.faces,dtype='uint32')))
    assert ext.status()==manifold3d.Error.NoError
    assert abs(mesh.volume/v-1)<.0006
    same_shape(list(mesh.bounds.ravel()),bounds(part),.003)
    # An individual extruded stroke must not bridge to its neighbor.
    glyphs=markings()
    gap=min(a.distance(b)for i,a in enumerate(glyphs)for b in glyphs[:i])
    assert gap>.50
    return part,dict(STEP_solids=1,STEP_valid=True,volume_mm3=v,
        STEP_bounds=bounds(part),STL_bounds=list(mesh.bounds.ravel()),STL_volume_mm3=float(mesh.volume),
        STL_faces=len(mesh.faces),STL_single_shell=True,STL_watertight=True,manifold3d='OK',
        STL_min_face_area_mm2=float(mesh.area_faces.min()),STL_relative_volume_error=abs(float(mesh.volume)/v-1),
        seats=len(top),pegs=len(pins),raised_stroke_gap_min=gap)

def read_board(pack,d):
    # Desk axes. A true 180 degree turn about Y, not a reflection of the STEP.
    top=SEAT+read(pack/'Mechanical/CAD/verification.json')['board']['thickness_model_mm']
    tr=gp_Trsf()
    tr.SetValues(-1.,0.,0.,75., 0.,1.,0.,-75., 0.,0.,-1.,top)
    loc=TopLoc_Location(tr)
    path=pack/'Mechanical/CAD'
    file=path/'Orbit60Lab-PCBA.step'
    control=read(path/'verification.json')
    assert digest(file)==control['models'][0]['hash']
    with (path/'Component-Fit.csv').open(encoding='utf-8-sig',newline='')as f:
        rows=list(csv.reader(f))[1:]
    refs={r[0]:list(map(float,r[-6:]))for r in rows}
    assert len(rows)==len(refs)==255
    doc=TDocStd_Document(E('MDTV-XCAF'))
    tab=XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    rd=STEPCAFControl_Reader()
    rd.SetNameMode(True)
    assert rd.ReadFile(str(file))==IFSelect_RetDone and rd.Transfer(doc)
    root,=labels(tab.GetFreeShapes)
    shapes={};count=0
    for label in labels(ST.GetComponents_s,root):
        key=TDataStd_Name();assert label.FindAttribute(TDataStd_Name.GetID_s(),key)
        ref=key.Get().ToExtString()
        assert ref not in shapes
        original=ST.GetShape_s(label)
        count+=sum(1 for _ in items(original,TopAbs_SOLID))
        if ref!='PCB':same_shape(bounds(original),refs[ref],.00002)
        shapes[ref]=original.Moved(loc)
    assert count==772 and shapes.keys()==refs.keys()|{'PCB'}
    material=shapes.pop('PCB')
    bb=bounds(material)
    assert abs(bb[2]-SEAT)<1.e-6 and abs(bb[5]-top)<1.e-6,bb
    sky,=[f for f in items(material,TopAbs_FACE)if bounds(f)[2]>top-1.e-6]
    openings=[(a,b,e,f)for a,b,c,e,f,g in (bounds(w)for w in items(sky,TopAbs_WIRE))if e-a<10]
    assert len(openings)==len(d['holes'])==438
    hole_err=[]
    for p,q,diam in d['holes']:
        r=diam/2
        expect=[min(p[0],q[0])-r,min(p[1],q[1])-r,max(p[0],q[0])+r,max(p[1],q[1])+r]
        err,j=min((max(abs(a-b)for a,b in zip(w,expect)),j)for j,w in enumerate(openings))
        hole_err.append(err)
        del openings[j]
    assert max(hole_err)<.000002
    return top,material,shapes,dict(board_STEP_sha256=digest(file),STEP_parts=len(shapes),
        STEP_solids=count,board_bounds=bb,holes=len(hole_err),max_drill_bbox_error=max(hole_err),
        original_to_desk=[[-1,0,0,75],[0,1,0,-75],[0,0,-1,top],[0,0,0,1]])

def fit(cradle_shape,top,material,shapes):
    # Independent read-back. Tangent faces may touch, but the PCBA must have no overlap.
    w=common(cradle_shape,material)
    assert w<.000001 and nearest(cradle_shape,material)<.000001,w
    bearings=[]
    for j,((x,y),r)in enumerate(zip(SPOTS,CONTACT)):
        gauge=column(x,y,SEAT,SEAT+.05,r)
        area=common(gauge,material)/.05
        nominal=pi*(r*r-((3.19989/2)**2 if j<4 else 0.))
        assert abs(area-nominal)<.0001,(j,area,nominal)
        bearings.append(dict(site=NAMES[j],projected_laminate_mm2=area))
    # True lower distance to a conservative superset of each standoff + all base features.
    # Check B-rep distances on remaining candidates only.
    envelopes={k:bounds(s)for k,s in shapes.items()}
    rows=[]
    for ref,b in envelopes.items():
        bound=b[2]-(FRAME+MARK) # infinite plane at the highest raised label
        for (x,y),r in zip(SPOTS,CONTACT):
            radius=FOOT if b[2]<=CROWN else r
            xy=hypot(max(0,x-b[3],b[0]-x),max(0,y-b[4],b[1]-y))
            # Two separate cylinders cover the frustum and the upper post.
            bound=min(bound,hypot(max(xy-FOOT,0),max(b[2]-CROWN,0)),
                      max(xy-r,0))
        rows.append((max(0.,bound),ref))
    exact=[];best=float('inf')
    for floor,k in sorted(rows):
        if floor>best+.00001:break
        gap=nearest(shapes[k],cradle_shape)
        assert gap>0,k
        exact.append((gap,k));best=min(gap,best)
    return envelopes,dict(board_cradle_material_common_mm3=w,projected_seating=bearings,
         components_checked=len(rows),exact_distances=len(exact),minimum_distance_to_component=sorted(exact)[0],
         lowest_component_from_table=min((a[2],k)for k,a in envelopes.items()),
         tallest_rear_lead=max((a[5]-top,k)for k,a in envelopes.items()))

def plug_clearance(frame,top,boxes):
    # Same assumed boot dimensions as the mechanical stand. The larger swept reserve
    # includes the remainder of the straight insertion path, independently of the frame.
    poses={'J1':[-8,boxes['J1'][4],top-8,8,boxes['J1'][4]+55,top+2],
           'J4':[boxes['J4'][0]-55,-8,top-8,boxes['J4'][0],8,top+2]}
    reserve={'J1':[-10,74,top-10,10,150,top+3],'J4':[-150,-10,top-10,-74,10,top+3]}
    output={}
    def block(t):return BRepPrimAPI_MakeBox(gp_Pnt(*t[:3]),gp_Pnt(*t[3:])).Shape()
    for k,t in poses.items():
        a=block(t)
        channel=block(reserve[k])
        direct=nearest(frame,a)
        swept=nearest(frame,channel)
        comp=min((sqrt(sum(max(t[i]-bb[i+3],bb[i]-t[i+3],0.)**2 for i in range(3))),ref)
                 for ref,bb in boxes.items()if ref!=k)
        assert min(direct,swept,comp[0])>0
        output[k]=dict(boot=t,boot_to_frame=direct,boot_to_other_body_lower_bound=comp,
            boot_above_table=t[2],swept_reserve=reserve[k],swept_to_frame=swept)
    sep=nearest(block(reserve['J1']),block(reserve['J4']))
    assert sep>90
    output.update(pair_clearance=sep,
        guarded_min_height=15.8+1.45-.15-10,
        guarded_deck_clearance=15.8+1.45-.15-10-(FRAME+MARK+.2))
    return output
