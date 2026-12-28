"""Recalculate return-plane coverage and full-speed USB centre-line paths for ORBIT / 60 LAB Rev.C.
Python 3.11+, gerbonara==1.6.3, shapely==2.2.0. Offline. Inputs are read only.
The parser handles this specific metric drill/Gerber convention. Do not apply it blindly to other jobs.
"""
from pathlib import Path
from collections import Counter, defaultdict
import csv, hashlib, heapq, io, json, math, re, sys, zipfile
import shapely as sh
from shapely import Point, LineString, Polygon, box, union_all, STRtree
import gerbonara as gn
root=Path(__file__).resolve().parent.parent
report=Path(__file__).resolve().parent
def require(expression,what):
    if not expression:raise ValueError(what)
def xy(v):
    return v['x_mm'],v['y_mm']
def xyz(v,k):
    return v['x'+str(k)+'_mm'],v['y'+str(k)+'_mm']
def pieces(g,kind='Polygon'):
    if g.is_empty:return []
    if g.geom_type==kind:return [g]
    return [c for h in getattr(g,'geoms',[]) for c in pieces(h,kind)]
def drill(text):
    require('METRIC,LZ,0000.00000' in text,'Unexpected drill scale')
    tools={};coords=[];dia=None
    for l in text.splitlines():
        s=l.strip()
        if not s or s.startswith((';','METRIC')) or s in ('%','G05','G90','G80','M30','M48'):continue
        if m:=re.fullmatch('T([0-9]+)C([0-9.]+)',s):tools[m[1]]=float(m[2]);continue
        if m:=re.fullmatch('T([0-9]+)',s):dia=tools[m[1]];continue
        m=re.fullmatch(r'X([\d.]+)Y([\d.]+)(?:G85X([\d.]+)Y([\d.]+))?',s)
        require(m is not None and dia,s)
        a=(float(m[1]),float(m[2]))
        b=(float(m[3]),float(m[4])) if m[3] else a
        coords.append(LineString([a,b]).buffer(dia/2,quad_segs=48))
    return coords
def primitive(p):
    require(p.polarity_dark,'Unexpected clear polarity')
    k=type(p).__name__
    if k=='ArcPoly':
        geom=Polygon(p.approximate_arcs(max_error=.00025).outline if p.arc_centers else p.outline)
        return geom if geom.is_valid else geom.buffer(0)
    if k=='Circle':return Point(p.x,p.y).buffer(p.r,quad_segs=48)
    if k=='Rectangle':
        require(not p.rotation,'Unexpected rectangle rotation')
        return box(p.x-p.w/2,p.y-p.h/2,p.x+p.w/2,p.y+p.h/2)
    require(k in ('Arc','Line'),k)
    a=(p.x1,p.y1);b=(p.x2,p.y2);pts=[a]
    if k=='Arc':
        r=math.hypot(p.x1-p.cx,p.y1-p.cy)
        u=math.atan2(p.y1-p.cy,p.x1-p.cx);v=math.atan2(p.y2-p.cy,p.x2-p.cx)
        t=-((u-v)%math.tau) if p.clockwise else ((v-u)%math.tau)
        if abs(t)<1e-9:t=math.tau if not p.clockwise else -math.tau
        n=max(8,math.ceil(abs(t)*math.sqrt(r/.0016)))
        pts.extend((p.cx+r*math.cos(u+t*j/n),p.cy+r*math.sin(u+t*j/n)) for j in range(1,n))
    pts.append(b)
    return LineString(pts).buffer(p.width/2,quad_segs=48)
def plane(z,ext,holes):
    key,=[n for n in z.namelist() if n.endswith('.'+ext)]
    art=gn.GerberFile.from_string(z.read(key).decode('ascii'))
    copper=union_all([primitive(p) for o in art.objects for p in o.to_primitives()],grid_size=.000005)
    polys=sorted(pieces(copper),key=lambda a:-a.area)
    require(polys[0].area>16000 and polys[1].area<12,'Unexpected plane topology')
    cut=polys[0].difference(holes)
    require(len(pieces(cut))==1,'Split reference after drilling')
    return cut,polys[1:]
def usb(d,net):
    # Distinct copper on each face. A via is an undirected link with zero planar length.
    def node(layer,coords):return (layer,*(round(x,4) for x in coords))
    edges=defaultdict(list)
    def link(a,b,w):
        edges[a].append((b,w));edges[b].append((a,w))
    for t in d['tracks']:
        if t['net']==net:
            a,b=[xyz(t,i) for i in (1,2)]
            link(node(t['layer'],a),node(t['layer'],b),math.dist(a,b))
    for v in d['vias']:
        if v['net']==net:link(node(1,xy(v)),node(2,xy(v)),0)
    labels={p['ref']+'.'+str(p['pin']):node(1,xy(p)) for p in d['layoutEvidence']['pads'] if p['net']==net}
    require(all(i in edges for i in labels.values()),'Pin not exactly on track end')
    require(sum(map(len,edges.values()))==2*(len(edges)-1),'Non-tree path')
    dest,=[k for k in labels if k.startswith('U11.')]
    paths={}
    for src in sorted(k for k in labels if k.startswith('J4.')):
        q=[(0,labels[src],[])];seen=set()
        while q:
            w,a,prev=heapq.heappop(q)
            if a in seen:continue
            seen.add(a);walk=prev+[a]
            if a==labels[dest]:
                order=[k for i in walk for k,j in labels.items() if j==i]
                nv=sum(i[0]!=j[0] for i,j in zip(walk,walk[1:]))
                require(nv==2 and sum(k.startswith('D66.')for k in order)==2,'Unexpected via / ESD path')
                paths[src]=dict(net=net,end=dest,pins=order,vias=nv,mm=round(w,6))
            for b,distance in edges[a]:heapq.heappush(q,(w+distance,b,walk))
        require(src in paths and len(seen)==len(edges),'Disconnected pad')
    return paths
def evaluate(folder=root):
    gp=folder/'Fab/Orbit60_Gerber.zip';rp=folder/'Checks/routed.json'
    d=json.loads(rp.read_text('utf8'))
    require([p['net'] for p in sorted(d['pours'],key=lambda p:p['layer'])]==['GND','V3V3','V5P','GND'],'Wrong stack')
    with zipfile.ZipFile(gp) as z:
        plated,unplated,subset=[drill(z.read('Drill_'+k+'.DRL').decode()) for k in ('PTH_Through','NPTH_Through','PTH_Through_Via')]
        require((len(plated),len(unplated),len(subset))==(430,8,388) and len(set(subset))==388 and set(subset)<=set(plated),'Drill membership mismatch')
        holes=plated+unplated
        require(len(holes)==438,len(holes))
        h=union_all(holes)
        layers={1:plane(z,'G1',h),2:plane(z,'G4',h)}
    netlist=sorted(d['nets'])
    pads=d['layoutEvidence']['pads']+d['layoutEvidence']['freePads']
    gnd=[xy(v) for v in d['vias'] if v['net']=='GND']
    require(all(all(f.distance(Point(*a))<.154 for a in gnd) for f,_ in layers.values()),'GND stitching mismatch')
    transfers=[];gaps=[];rows=[];islands={};voids=[]
    rules=d['layoutEvidence']['rules']['current']['config']
    clearance=rules['Plane']['Plane Zone']['innerPlane']['form']['data']['1']['lineClearance']
    require(clearance==.254 and rules['Spacing']['Safe Spacing']['copperThickness1oz']['tables']['1']['content'][7]==[clearance]*8,'Review clearance')
    for v in d['vias']:
        if v['net']=='GND':continue
        pt=xy(v);at=min(gnd,key=lambda a:math.dist(a,pt))
        transfers.append(dict(net=v['net'],x_mm=round(pt[0],4),y_mm=round(pt[1],4),gnd_x_mm=at[0],gnd_y_mm=at[1],nearest_mm=round(math.dist(at,pt),6)))
    transfers.sort(key=lambda a:(a['net'],a['x_mm'],a['y_mm']))
    # Classify the real cut. Never expand the plane. A void is local only if EVERY
    # sample (including both ends) is nearest an isolated same-net land, within
    # the native plane relief plus 10 um for conversion. Merged voids remain logged.
    for l,(surface,rings) in layers.items():
        tree=STRtree(rings);labels={}
        for p in d['vias']+[p for p in pads if p.get('hole_mil')]:
            if p['net']=='GND':continue
            a=Point(*xy(p))
            hit=tree.query(a,predicate='intersects')
            require(len(hit)==1,('Unmatched isolated land',p))
            require(hit[0] not in labels,'Duplicate land')
            labels[hit[0]]=p['net'] or 'NPTH'
        require(len(labels)==len(rings),'Orphan islands')
        islands[l]=(tree,labels)
        sh.prepare(surface)
    for net in netlist:
        wires=[t for t in d['tracks'] if t['net']==net]
        total=own=other=0.;by=Counter();count=len(gaps)
        for t in wires:
            lay=t['layer'];surface=layers[lay][0]
            seg=LineString([xyz(t,i) for i in (1,2)])
            total+=seg.length;by[lay]+=seg.length
            if net=='GND' or surface.covers(seg):continue
            z=seg.difference(surface)
            for a in pieces(z,'LineString'):
                if a.length<1e-6:continue
                tree,labels=islands[lay]
                pts=sh.points(sh.get_coordinates(sh.segmentize(a,.010)))
                (samp,hit),dt=tree.query_nearest(pts,return_distance=True)
                labels_seen=sorted(set(labels[i] for i in hit))
                local=labels_seen==[net] and max(dt)<=clearance+.010
                c=a.interpolate(.5,normalized=True)
                item=dict(net=net,layer='L1' if lay==1 else 'L6',x_mm=round(c.x,5),y_mm=round(c.y,5),length_mm=round(a.length,6),width_mm=round(t['width_mm'],6),nearest='/'.join(labels_seen),max_land_mm=round(float(max(dt)),6),own=bool(local),ends=[[round(x,6),round(y,6)]for x,y in [a.coords[0],a.coords[-1]]])
                voids.append(item)
                if local:own+=a.length
                else:other+=a.length;gaps.append(item)
        tv=[t['nearest_mm'] for t in transfers if t['net']==net]
        rows.append(dict(net=net,segments=len(wires),L1_mm=round(by[1],6),L6_mm=round(by[2],6),sum_mm=round(total,6),vias=sum(v['net']==net for v in d['vias']),
            max_nearest_GND_via_mm=max(tv,default=None),own_void_mm=round(own,6) if net!='GND' else None,elsewhere_mm=round(other,6) if net!='GND' else None,fragments=len(gaps)-count))
    paths=usb(d,'USB_N')|usb(d,'USB_P')
    delta={side:round(paths['J4.'+side+'6']['mm']-paths['J4.'+side+'7']['mm'],6) for side in 'AB'}
    return dict(gerberSHA256=hashlib.sha256(gp.read_bytes()).hexdigest(),snapshotSHA256=hashlib.sha256(rp.read_bytes()).hexdigest(),
        ground_mm2=[round(s.area,4)for s,_ in layers.values()],ground_vias=len(gnd),drills=len(holes),relief_mm=clearance,slack_mm=.01,interval_mm=.01,voids=voids,
        usb=paths,usb_P_minus_N_mm=delta,nets=rows,transfers=transfers,gaps=gaps)
def export(data):
    outputs={'reference.json':(json.dumps(data,indent=2,ensure_ascii=False)+'\n').encode()}
    for key in ['nets','voids','transfers']:
        if not data[key]:continue
        f=io.StringIO(newline='')
        w=csv.DictWriter(f,fieldnames=data[key][0].keys());w.writeheader();w.writerows(data[key])
        outputs['reference-'+key+'.csv']=f.getvalue().encode('utf-8-sig')
    return outputs
if __name__=='__main__':
    results=evaluate()
    for file,blob in export(results).items():
        if sys.argv[1:]==['--write']: (report/file).write_bytes(blob)
        else:require((report/file).read_bytes()==blob,'Updated comparison: '+file)
    print('Evaluated',len(results['nets']),'nets,',len(results['transfers']),'non-GND vias,',len(results['gaps']),'uncovered line fragments outside same-net transitions')
    print('USB A, B planar P minus N / mm',results['usb_P_minus_N_mm'])
