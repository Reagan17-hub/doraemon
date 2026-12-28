"""Replay ORBIT / 60 LAB's two-bend comparison from the accepted CAM and archived deltas.
Python 3.12 with gerbonara 1.6.3, shapely 2.2.0. Offline, read-only.
The geometry digest preserves primitive multiplicity and, for signed artwork, draw order.
Trial source receipts are archived evidence. This script does not rerun the editor.
"""
import sys, hashlib, json, math, warnings, zipfile
from collections import Counter
from pathlib import Path
sys.dont_write_bytecode=True
import reference as ref
from reference import sh,gn,box,Point,LineString,require,drill,pieces
from shapely.affinity import rotate,translate
from shapely.ops import nearest_points
ROOT=Path(__file__).resolve().parent.parent
CAM=ROOT/'Fab/Orbit60_Gerber.zip'
DATA=ROOT/'Checks/bend.json'
TAGS='GTL G1 G2 G3 G4 GBL GKO GTS GBS GTP GBP GTO GBO GDL GDD'.split()
HOLES=['Drill_'+s+'.DRL' for s in ('PTH_Through','NPTH_Through','PTH_Through_Via')]
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def packed(items,ordered=False):
    data=list(items)if ordered else sorted(items)
    return [len(data),hashlib.sha256(('\n'.join(data)+'\n').encode('utf8')).hexdigest()]
def gerber(z,ext):
    name,=[k for k in z.namelist() if k.endswith('.'+ext)]
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        art=gn.GerberFile.from_string(z.read(name).decode('ascii'))
    return [p for o in art.objects for p in o.to_primitives()]
def local(p):
    if type(p).__name__!='Line':return False
    # U1 pin 22 to the fixed SDA2 via. No other segment matches either endpoint.
    return math.dist((p.x1,p.y1),(76.751,61.75))<.0001 or math.dist((p.x2,p.y2),(77.15,64.38))<.0001
def strip(g):
    fix=[p for p in g if not local(p)]
    line=sorted((p for p in g if local(p)),key=lambda p:p.y1)
    require(len(line)==2 and all(p.polarity_dark and abs(p.width-.1778)<.000001 for p in line),'2 x 7mil')
    require((line[0].x2,line[0].y2)==(line[1].x1,line[1].y1),'Disconnected elbow')
    return fix,line
def qpath(line):
    return [[t.x1,t.y1]for t in line]+[[line[-1].x2,line[-1].y2]]
def objects(path):
    from gerbonara.graphic_primitives import Line
    return [Line(*a,*b,.1778,polarity_dark=True)for a,b in zip(path,path[1:])]
def examine(z):
    common={}
    for tag in TAGS:
        prim=gerber(z,tag)
        ordered=any(not p.polarity_dark for p in prim)
        require(ordered==(tag=='GDD'),'Review signed layers')
        if tag=='GTL':
            full=packed(map(repr,prim))
            prim,line=strip(prim)
            fixed=prim
        common[tag]=packed(map(repr,prim),ordered)
        if ordered:common[tag].append("preserve order and polarity")
    for name in HOLES:
        common[name]=packed(s.strip()for s in z.read(name).decode('ascii').splitlines() if s.strip()and not s.strip().startswith(';'))
    return common,full,fixed,line
def shape(p):
    if type(p).__name__=='Rectangle'and p.rotation:
        require(p.polarity_dark,'Polarity')
        return rotate(box(p.x-p.w/2,p.y-p.h/2,p.x+p.w/2,p.y+p.h/2),-p.rotation,(p.x,p.y),use_radians=True)
    return ref.primitive(p)
def geometry(z,fixed):
    region=box(74.95,60.6,78.85,65.5)
    holes=sh.union_all([g for k in HOLES[:2]for g in drill(z.read(k).decode()) if g.intersects(region)])
    ground,rings=ref.plane(z,'G1',holes)
    land,=[p for p in rings if p.covers(Point(77.15,64.38))]
    via=Point(77.15001,64.38001)
    start=Point(76.751,61.74999)
    gnd=Point(77.4,63.5)
    copper=sh.union_all([g for p in fixed if (g:=shape(p)).intersects(region)],grid_size=.000005).intersection(region)
    shapes=pieces(copper)
    pad,=[p for p in shapes if p.covers(start)]
    hole,=[p for p in shapes if p.covers(via)]
    stitch,=[p for p in shapes if p.covers(gnd)]
    require(hole.symmetric_difference(land).area<.00001,'Land radius')
    others=sh.union_all([p for p in shapes if not p.covers(via)and not p.covers(start)])
    return ground.intersection(region),land,pad,others,stitch
def score(geo,path):
    surface,land,pad,other,gnd=geo
    trace=LineString(path)
    require(pad.covers(Point(path[0])) and land.covers(Point(path[2])),'End points')
    ink=sh.union_all([shape(o)for o in objects(path)])
    # Entire line width, keeping only copper outside both fixed lands.
    route=ink.difference(land).difference(pad)
    outside=trace.difference(surface)
    points=sh.points(sh.get_coordinates(sh.segmentize(outside,.001)))
    peak=float(max(sh.distance(points,land)))
    area=route.difference(surface).area
    nearest=nearest_points(ink,other)
    # Illustrative rigid L2 registration translations, not a factory tolerance.
    sweeps=[]
    for radius in (.025,.050,.075):
        y=[route.difference(translate(surface,radius*math.cos(i*math.tau/144),radius*math.sin(i*math.tau/144))).area for i in range(144)]
        sweeps.append(dict(radius_um=round(radius*1000),min_mm2=round(min(y),8),mean_mm2=round(sum(y)/144,8),max_mm2=round(max(y),8),samples_mm2=[round(v,8)for v in y]))
    return dict(length_mm=round(trace.length,8),gap_mm=round(ink.distance(other),8),
                nearest=[[round(k,7)for k in p.coords[0]]for p in nearest],
                stitch_gap_mm=round(ink.distance(gnd),8),over_void_mm=round(outside.length,8),
                peak_mm=round(peak,8),over_void_mm2=round(area,8),sweep=sweeps)
def verify(report,cam=CAM):
    require(sha(cam)==report['cases'][1]['cam'],'Unexpected Gerber ZIP')
    with zipfile.ZipFile(cam)as z:
        common,full,fixed,line=examine(z)
        geo=geometry(z,fixed)
    require(common==report['same'],'Unchanged primitive digest')
    require(qpath(line)==report['cases'][1]['path'],'Accepted artwork')
    require(len(report['cases'])==3,'Three endpoints sets expected')
    for c in report['cases']:
        trial=objects(c['path'])
        require(c['gtl']==packed(map(repr,fixed+trial)),'GTL delta '+c['id'])
        require(c['path'][::2]==qpath(line)[::2],'Changed endpoint')
        result=score(geo,c['path'])
        require(c['result']==result,'Geometry changed in '+c['id'])
        require(c['drc']==c['rats']==0 and c['ipc']==1200,'Saved evidence')
    a,b,c=report['cases']
    m,n,p=[v['result']for v in (a,b,c)]
    require(n['gap_mm']>m['gap_mm']>p['gap_mm'],'Trace clearance')
    require(n['length_mm']<m['length_mm'] and n['over_void_mm2']<m['over_void_mm2'],'Coverage')
    require(n['peak_mm']<.264<m['peak_mm'],'Classification')
    require([len(t['flags'])for t in (a,b,c)]==[1,0,0],'Reference flags')
    require(all(t['max_mm2']<u['max_mm2']for t,u in zip(n['sweep'],m['sweep'])),'Registration sweep')
    print('PASS  All 3 top copper multisets from 2 lines each and the same remaining artwork')
    print('PASS  15 Gerber layers and 3 drill files evaluated, 3 x 432 translated cases')
    print('PASS  Chosen bend. Local trace clearance %.6f mm. Unreferenced trace area %.7f mm2.'%(n['gap_mm'],n['over_void_mm2']))
if __name__=='__main__':verify(json.loads(DATA.read_text('utf8')))
