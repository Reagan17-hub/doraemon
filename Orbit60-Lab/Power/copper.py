"""ORBIT / 60 LAB Rev.C. Extract the actual full copper domains for DC sheet calculations.
Read-only inputs; all XY values are millimetres in Gerber coordinates. No cache or network.
"""
from dataclasses import dataclass
from pathlib import Path
from collections import defaultdict, Counter
import hashlib,json,math,re,zipfile
from typing import NamedTuple
import numpy as np
import gerbonara as gn
import shapely as sh
from shapely import Polygon,Point,LineString,box,affinity
from scipy.spatial import cKDTree

def require(ok,msg):
    if not ok:raise ValueError(msg)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def mm(a):
    return a['x_mm'],a['y_mm']
def parse_drills(body):
    require('METRIC,LZ,0000.00000' in body,'unsupported drill units')
    sizes={};size=None;rows=[]
    for s in body.splitlines():
        s=s.strip()
        if not s or s.startswith((';','METRIC')) or s in ('M48','%','G90','G05','M30','G80'):continue
        if m:=re.fullmatch(r'T(\d+)C([\d.]+)',s):
            sizes[m[1]]=float(m[2]);continue
        if m:=re.fullmatch(r'T(\d+)',s):
            size=sizes[m[1]];continue
        m=re.fullmatch(r'X([\d.]+)Y([\d.]+)(?:G85X([\d.]+)Y([\d.]+))?',s)
        require(m and size,'unsupported drill row '+s)
        a=(float(m[1]),float(m[2]))
        b=(float(m[3]),float(m[4])) if m[3] else a
        rows.append((*a,*b,size))
    return rows
def pieces(geom):
    if geom.is_empty:return []
    if isinstance(geom,Polygon):return [geom]
    return [p for a in geom.geoms for p in pieces(a)]
def shape(p):
    require(p.polarity_dark,'additive Gerber expected')
    k=type(p).__name__
    if k=='Rectangle':
        rect=box(p.x-p.w/2,p.y-p.h/2,p.x+p.w/2,p.y+p.h/2)
        return affinity.rotate(rect,p.rotation,(p.x,p.y),use_radians=True)
    if k=='Circle':return Point(p.x,p.y).buffer(p.r,quad_segs=48)
    if k=='ArcPoly':
        art=Polygon(p.approximate_arcs(max_error=.0002).outline if p.arc_centers else p.outline)
        return art if art.is_valid else art.buffer(0)
    require(k in ('Line','Arc'),k)
    path=[(p.x1,p.y1)]
    if k=='Arc':
        r=math.hypot(p.x1-p.cx,p.y1-p.cy)
        u=math.atan2(p.y1-p.cy,p.x1-p.cx)
        v=math.atan2(p.y2-p.cy,p.x2-p.cx)
        step=-((u-v)%math.tau) if p.clockwise else ((v-u)%math.tau)
        if abs(step)<1e-10:step=math.copysign(math.tau,-1 if p.clockwise else 1)
        n=max(8,math.ceil(abs(step)*math.sqrt(r/.0016)))
        path.extend((p.cx+r*math.cos(u+step*i/n),p.cy+r*math.sin(u+step*i/n))for i in range(1,n))
    path.append((p.x2,p.y2))
    return LineString(path).buffer(p.width/2,quad_segs=48)
@dataclass
class PointRef:
    name:str
    net:str
    xy:tuple
    width:float
    drill:tuple | None
    layer:int=1
    def patch(self,factor=.30):
        if self.drill:
            x,y,u,v,d=self.drill
            return LineString([(x,y),(u,v)]).buffer(d/2,quad_segs=48)
        return Point(*self.xy).buffer(self.width*factor,quad_segs=48)
@dataclass
class Area:
    layer:int
    net:str
    outline:Polygon
    points:dict
    label:str
    def carved(self,points=None,contact=.30):
        terms=points if points is not None else self.points
        cuts=[self.points[t].patch(contact)for t in terms if not self.points[t].drill]
        if not cuts:return self.outline
        out=self.outline.difference(sh.union_all(cuts))
        require(isinstance(out,Polygon) and len(out.interiors)==len(self.outline.interiors)+len(cuts),'invalid terminal topology '+self.label)
        return out
class Board:
    nets={'V5P':(4,),'V3V3':(3,),'GND':(2,5),'V5_SW':()}
    files=('TopLayer.GTL','InnerLayer1.G1','InnerLayer2.G2','InnerLayer3.G3','InnerLayer4.G4','BottomLayer.GBL')
    def __init__(self,root,verbose=False):
        self.root=Path(root);self.verbose=verbose
        self.paths=['Fab/Orbit60_Gerber.zip','Checks/routed.json','Docs/budget.md','Schematic/Orbit60_NET.net','Firmware/src/ring.c','Firmware/include/orbit.h']
        self.hash={f:sha(self.root/f)for f in self.paths}
        r=json.loads((self.root/self.paths[1]).read_text('utf8'))
        self.r=r
        self.units(r)
        with zipfile.ZipFile(self.root/self.paths[0])as z:
            self.drills(z,r)
            self.validate_netlist()
            self.areas=defaultdict(list);self.stats={}
            for l in (4,3,2,5,1,6):self.read(z,l)
        self.check_links()
    def units(self,r):
        stack=r['layoutEvidence']['stackup']
        require(stack['unit']=='mil','stack unit')
        self.layers={};z=0
        for entry in stack['layers']:
            t=entry['thickness']*25.4
            if entry['kind']=='copper':
                self.layers[len(self.layers)+1]=dict(
                    id=entry['layerId'],name=entry['layerName'],thick_um=round(t,5),depth_um=round(z+t/2,6))
            z+=t
        require(len(self.layers)==6 and abs(z-stack['totalThickness']*25.4)<.0001,'stack height')
        require([d['thick_um'] for d in self.layers.values()]==[35,15.2,15.2,15.2,15.2,35],'review copper layers')
        expected={15:'GND',16:'V3V3',17:'V5P',18:'GND'}
        require({p['layer']:p['net'] for p in r['pours']}==expected,'inner assignments')
    def drills(self,z,r):
        read=lambda name:parse_drills(z.read('Drill_'+name+'.DRL').decode('ascii'))
        through,other,via=map(read,('PTH_Through','NPTH_Through','PTH_Through_Via'))
        require((len(through),len(other),len(via))==(430,8,388) and len(set(through))==430 and set(via)<=set(through),'drill inventory')
        self.points={}
        self.links={}
        self.coords={}
        self.max_offset=0
        used=set()
        pth=[k for k in through if k not in set(via)]
        tree=cKDTree([((x+u)/2,(y+v)/2)for x,y,u,v,d in pth])
        vt=cKDTree([d[:2]for d in via])
        holes=[]
        for j,v in enumerate(r['vias']):
            dist,i=vt.query(mm(v));rec=via[i]
            self.max_offset=max(self.max_offset,float(dist))
            require(rec not in used and dist<.004 and abs(rec[-1]-v['drill_mil']*.0254)<.0001,'via position')
            used.add(rec)
            # Number from the actual Excellon via-only file, one based.
            tag=f'V{i+1:03d}'
            a=PointRef(tag,v['net'],rec[:2],rec[-1],rec,12)
            self.points[tag]=a
            holes.append(a.patch())
        tags=Counter(p['ref']+'.'+p['pin']for p in r['layoutEvidence']['pads'])
        idx=Counter()
        for pad in r['layoutEvidence']['pads']:
            tag=pad['ref']+'.'+pad['pin']
            idx[tag]+=1
            if tags[tag]>1:tag+=f'@{idx[tag]}'
            rec=None;xy=mm(pad)
            width=min(pad['shape_mil'][1:3])*.0254
            if pad['hole_mil']:
                dist,i=tree.query(xy);rec=pth[i]
                self.max_offset=max(self.max_offset,float(dist))
                require(rec not in used and dist<.005,f'PTH {tag} offset {dist}')
                used.add(rec)
                xy=((rec[0]+rec[2])/2,(rec[1]+rec[3])/2)
            a=PointRef(tag,pad['net'],xy,width,rec,pad['layer'])
            self.points[tag]=a
            if rec:holes.append(a.patch())
        require(len(used)==430,'not all PTH linked')
        for rec in other:holes.append(PointRef('','',(0,0),0,rec).patch())
        self.holes=sh.union_all(holes,grid_size=.000005)
        require(len(pieces(self.holes))==438,'drill geometry')
        self.ptkeys=[k for k,p in self.points.items()if p.net in self.nets]
        self.pthkeys=[k for k in self.ptkeys if self.points[k].drill]
        self.vias=[k for k in self.pthkeys if k.startswith('V')]
    def validate_netlist(self):
        text=(self.root/self.paths[3]).read_text('utf8')
        nets={n.strip():[t.split()[0].replace('-','.') for t in b.splitlines()] for n,b in re.findall(r'^\(\n([^\n]+)\n(.*?)\n\)$',text,re.S|re.M)}
        for n in self.nets:
            want=set(nets[n])
            have={k.split('@')[0] for k in self.ptkeys if self.points[k].net==n and not k.startswith('V')}
            require(want==have,f'{n} netlist/pad mismatch {want^have}')
    def read(self,z,l):
        body=z.read('Gerber_'+self.files[l-1]).decode('ascii')
        require('Dimensions in millimeters' in body,'expect mm')
        art=gn.GerberFile.from_string(body)
        geoms=[shape(p)for o in art.objects for p in o.to_primitives()]
        copper=sh.union_all(geoms,grid_size=.000005)
        polygons=sorted(pieces(copper),key=lambda a:-a.area)
        cut=sh.difference(copper,self.holes,grid_size=.000005)
        blocks=sorted((a for a in pieces(cut)if a.area>1e-6),key=lambda a:-a.area)
        require(all(a.is_valid for a in blocks),'invalid polygons')
        boardNet={2:'GND',3:'V3V3',4:'V5P',5:'GND'}.get(l)
        stats=dict(all_shapes=len(art.objects),after_drill_blocks=len(blocks),total_area_mm2=round(cut.area,6))
        if boardNet:
            primary=blocks[0]
            # Only the connected copper sheet. Foreign-net annular rings are
            # physically present in the artwork but are not part of this net.
            contacts={}
            for key,ref in self.points.items():
                if not ref.drill:continue
                gap=primary.distance(Point(*ref.xy))-ref.drill[-1]/2
                if ref.net==boardNet:
                    require(abs(gap)<.001,f'L{l} {key} not connected, gap={gap}')
                    contacts[key]=ref
                else:
                    require(gap>.05,f'L{l} foreign terminal {key}, gap={gap}')
            require(len(blocks)==1+430-len(contacts),f'L{l} floating annuli count')
            label=f'L{l}'
            self.areas[boardNet].append(Area(l,boardNet,primary,contacts,label))
            stats.update(net=boardNet,connected_terminals=len(contacts),holes=len(primary.interiors),
                         area_mm2=round(primary.area,6),boundary_nodes=sh.get_num_coordinates(primary).item() if hasattr(sh.get_num_coordinates(primary),'item')else sh.get_num_coordinates(primary))
        else:
            links=defaultdict(list)
            tree=sh.STRtree(blocks)
            other=defaultdict(list)
            for key,ref in self.points.items():
                if not ref.drill and not (l==1 and ref.layer==1 or l==6 and ref.layer==2):continue
                p=Point(*ref.xy)
                i=tree.nearest(p)
                gap=blocks[i].distance(p)-(ref.drill[-1]/2 if ref.drill else 0)
                require(abs(gap)<.002,f'L{l} {key} exterior gap {gap}')
                if ref.net in self.nets:links[int(i)].append(key)
                else:other[int(i)].append(key)
            for i,keys in sorted(links.items()):
                nets={self.points[k].net for k in keys}
                require(len(nets)==1 and i not in other,f'L{l} copper short? {keys} vs {other.get(i)}')
                n,=nets
                a=Area(l,n,blocks[i],{k:self.points[k]for k in keys},f'L{l}-{i+1:03d}')
                self.areas[n].append(a)
                for k in keys:self.links[l,k]=a
            stats.update(supply_or_ground_blocks=len(links))
        self.stats[l]=stats
        if self.verbose:print('Layer',l,stats,flush=True)
    def check_links(self):
        for n,areas in self.areas.items():
            for a in areas:
                if a.layer in (1,6):
                    require(n=='V5_SW' or any(t.drill for t in a.points.values()),a.label+' missing interlayer connection '+str(list(a.points)))
        require(len(self.areas['V5_SW'])==1 and set(self.areas['V5_SW'][0].points)=={'U2.6','R30.1','R29.1','C2.1'},'V5_SW connection')
        for k in self.ptkeys:
            require((1,k) in self.links,k+' missing L1 linkage')
        for k in self.pthkeys:require((6,k) in self.links,k+' missing L6 linkage')
    def summary(self):
        return {'files':self.hash,'stack':self.layers,'gerber':self.stats,
                'drill_max_offset_mm':self.max_offset,'drill_features':438,'vias':388,
                'nets':{n:dict(via=sum(self.points[k].net==n for k in self.vias),
                 pth_component=sum(self.points[k].net==n and not k.startswith('V') for k in self.pthkeys),
                 L1_clusters=sum(a.layer==1 for a in groups),L6_clusters=sum(a.layer==6 for a in groups))for n,groups in self.areas.items()}}
if __name__=='__main__':
    import sys
    board=Board(sys.argv[1],True)
    print(board.summary()['nets'])
    for n,areas in board.areas.items():
        for a in areas:
            if a.layer in (1,6) and (any(k in a.points for k in ('R29.2','U3.1','U3.5','J2.2','U13.8','J1.A12','J1.B12','BZ1.1')) or
                                      a.layer==6 and len(a.points)>1):
                print(a.label,n,round(a.outline.area,3),list(a.points))
