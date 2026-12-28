"""Strict ORBIT / 60 LAB Rev.C data reader. Not a generic CAM importer.
All XY values returned are in the exposed rear view, J1 north and J4 west.
Only use the exact supported aperture set of the exported Rev.C package.
"""
from pathlib import Path
from math import cos, pi, dist
from zipfile import ZipFile
import json, re, hashlib
from shapely.geometry import Point, LineString, Polygon, box
from shapely.ops import unary_union

NETS={'TP4':'V3V3','TP3':'VBUS','TP2':'GND','TP1':'V5P'}
PAPER=[(-55.,36.),(-35.,36.),(-35.,18.),(35.,18.),(35.,36.),(55.,36.),
       (55.,66.1),(13.5,66.1),(13.5,61.6),(-2.,61.6),(-2.,66.1),(-55.,66.1)]
FOLD=36.
GATE=5.4
def digest(file):return hashlib.sha256(Path(file).read_bytes()).hexdigest()
def read(file):return json.loads(Path(file).read_bytes())
def rear(x,y):return round(75.-x,6),round(y-75.,6)
def point(x,y):return rear(int(x)*1e-5,int(y)*1e-5)
def pad_disk(p,r):
    return Point(*p).buffer(r/cos(pi/256),quad_segs=64)
def hull(line,r):
    return line.buffer(r/cos(pi/256),quad_segs=64)
def opening(code,x,y):
    # Circumscribed circle approximation for safe lower bounds.
    # Rotated RoundRect flashes are enlarged to their axis-aligned bounding box.
    t,*d=code
    if t=='C':return pad_disk((x,y),d[0]/2)
    if t=='O':
        a,b=d;r=min(a,b)/2;dx=a/2-r;dy=b/2-r
        return hull(LineString([(x-dx,y-dy),(x+dx,y+dy)]),r)
    if t=='R':w,h=d
    elif t=='RoundRect':
        q,u,v,a,b=d
        w=q+2*max(abs(u),abs(a))
        h=q+2*max(abs(v),abs(b))
    else:raise ValueError(f'Unsupported flash {code}')
    return box(x-w/2,y-h/2,x+w/2,y+h/2)
def parse(lines):
    assert '%FSLAX45Y45*%'in lines and '%MOMM*%' in lines
    aps={}
    flashes=[];regions=[];paths=[];start=None;ring=None;d=None
    for line in lines.splitlines():
        a=re.fullmatch(r'%ADD(\d+)(\w+),([-.\dX]+)\*%',line)
        if a:
            aps[a[1]]=(a[2],*map(float,a[3].split('X')))
        if line.startswith('G54D'): d=aps[line[4:-1]]
        if line=='G36*':ring=[]
        if line=='G37*':
            assert ring[0]==ring[-1]
            regions.append(Polygon(ring));ring=None
        if not line.startswith('G01X'):continue
        p=re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D0([123])\*',line)
        if not p:raise ValueError(line)
        x,y=point(p[1],p[2]);op=int(p[3])
        if ring is not None:ring.append((x,y))
        elif op==3:flashes.append((x,y,d))
        elif op==1:
            assert d[0]=='C' and start
            paths.append((start,(x,y),d[1]))
        start=x,y
    return flashes,regions,paths
def drills(s):
    assert 'METRIC,LZ,0000.00000'in s and 'G90' in s
    tools={a:float(b)for a,b in re.findall(r'T(\d+)C([.\d]+)',s)}
    out=[]
    for l in s.splitlines():
        if re.fullmatch(r'T\d+',l):dia=tools[l[1:]]
        if l.startswith('X'):
            hits=[rear(float(a),float(b))for a,b in re.findall(r'X([.\d]+)Y([.\d]+)',l)]
            assert len(hits)==(2 if 'G85'in l else 1)
            out.append((hits[0],hits[-1],dia))
    return out
def board(pack):
    pack=Path(pack)
    layout=read(pack/'Checks/routed.json')
    with ZipFile(pack/'Fab/Orbit60_Gerber.zip')as z:
        def layer(ext):
            k,=[name for name in z.namelist() if name.endswith('.'+ext)]
            return z.read(k).decode('utf8')
        rear_mask,regions,lines=parse(layer('GBS'))
        assert len(rear_mask)==50 and not regions and not lines
        rear_copper,_,_=parse(layer('GBL'))
        front_mask,fields,lines=parse(layer('GTS'))
        assert len(front_mask)==812 and len(fields)==1 and not lines
        silk_a,silk_b,legend=parse(layer('GBO'))
        assert not silk_a and not silk_b and len(legend)>4000
        outline=layer('GKO')
        dpath=[point(x,y)for x,y in re.findall(r'G0[12]X(-?\d+)Y(-?\d+)',outline)]
        assert len(dpath)==5 and dpath[0]==dpath[-1]and outline.count('G02X')==4
        od=max(x for x,y in dpath)-min(x for x,y in dpath)
        assert abs(od-149.99995)<1e-6
        through,plain=[drills(z.read('Drill_'+k+'_Through.DRL').decode('utf8'))for k in ('PTH','NPTH')]
        flight=json.loads(z.read('FlyingProbeTesting.json'))
        assert flight['lengthUnit']=='mil'
    pads=layout['layoutEvidence']['freePads']
    inp={p['pin']:p for p in pads if p['pin'].startswith('TP')}
    fl={p[1].split('_')[-1]:p for p in flight['pins']['rows'] if p[5]=='TP'}
    assert inp.keys()==fl.keys()==NETS.keys()
    spots={}
    for ref,net in NETS.items():
        f,p=fl[ref],inp[ref]
        assert f[4]=='B'and f[6]==net and f[8:13]==['C',49.2,49.2,0,0]
        assert p['net']==net and p['layer']==2 and p['shape_mil']==['ELLIPSE',49.2,49.2]
        l=rear(p['x_mm'],p['y_mm']);ft=rear(f[2]*.0254,f[3]*.0254)
        x,y,ap=min(rear_copper,key=lambda k:dist(l,k[:2]))
        assert ap==('C',1.24968) and (x,y,('C',1.34971))in rear_mask
        assert dist(l,(x,y))<.001 and dist(ft,(x,y))<1.e-6
        assert (x,y,('C',1.34971)) not in front_mask
        spots[ref]=dict(net=net,xy=[x,y],front_xy=[-x,y],route_xy=l,flight_xy=ft,
                        Cu_diameter=ap[1],opening_diameter=1.34971)
    pitch=[round(v['xy'][0]-u['xy'][0],6)for u,v in zip(spots.values(),list(spots.values())[1:])]
    assert pitch==[2.99974]*3
    assert all(v['xy'][1]==64.40028 for v in spots.values())
    assert len(through)==430 and len(plain)==8
    mounts=[u for u,v,d in plain if d==3.19989]
    large=[h for h in through+plain if .5<h[2]<3]
    assert len(mounts)==4 and len(large)==46
    front=[opening(code,x,y)for x,y,code in front_mask if code!=('C',3.30149)]+fields
    circles=[f for f in rear_mask if f[2]not in [('C',3.30149),('C',1.34971)]]
    assert len(circles)==42
    rear_leads=[opening(code,x,y) for x,y,code in circles]
    vias=[]
    for u,v,d in through+plain:
        if d>3:continue
        obj=LineString([u,v])if u!=v else Point(*u)
        shape=hull(obj,d/2)
        vias.append(shape)
        if d>.5:rear_leads.append(shape)
    assert len(vias)==434
    lead_area=unary_union(rear_leads)
    keepout=hull(lead_area,.7)
    paper=Polygon(PAPER)
    active=paper.intersection(box(-60.,FOLD,60.,80.))
    for x,y in mounts:
        if y>0:active=active.difference(box(x-GATE/2,y-GATE/2,x+GATE/2,y+GATE/2))
    assert active.is_valid
    return dict(spots=spots,pitch=pitch,front=front,vias=vias,mounts=mounts,od=od,
                leads=lead_area,solder=keepout,holes=through+plain,rear_mask=rear_mask,
                legend=legend,paper=active,large=large)
