"""Reader for the specific eprj3 project delivered with ORBIT / 60 LAB Rev.C, JLCEDA Pro 4.1.126.
Resolve revisions by section and ID and honor tombstones. No changes are written.
"""
import collections,json
def parse(text):
    docs={}
    for i,row in enumerate(text.splitlines(),1):
        if not row.strip():continue
        a,b=row.removesuffix('|').split('||',1);h=json.loads(a);v=json.loads(b) if b else None
        k=h['type']
        if k=='DOCHEAD':
            loc=(v['docType'],v.get('uuid',''))
            d=docs.setdefault(loc,{})
            d[('DOCHEAD','')]=((0,0),v)
        else:
            key=k,h.get('id','')
            rank=h.get('ticket',0),i
            if key not in d or rank>d[key][0]:d[key]=rank,v
    res={}
    for (kind,ident),d in docs.items():
        live=collections.defaultdict(dict)
        for (k,key),(_,obj) in d.items():
            if obj is not None:live[k][key]=obj
        res.setdefault(kind,{})[ident]=dict(live)
    return res

import math
def require(x,description):
    if not x:raise ValueError(description)
def attrs(d):
    result=collections.defaultdict(dict)
    for attr in d['ATTR'].values():
        pid=attr['parentId']
        require(attr['key'] not in result[pid],'Repeated attribute '+str(attr['key'])+' on '+str(pid))
        result[pid][attr['key']]=attr.get('value')
    return result
def geometry(d,pads):
    # Shapes are in the unplaced footprint frame. Check every instance of a repeated pin number separately.
    remaining=dict(d['PAD'])
    for p in pads:
        def centre(a):
            return max(abs(a['centerX']*.0254-p['x']),abs(a['centerY']*.0254-p['y']))
        key=min((i for i,a in remaining.items() if a['num']==p['n']),key=lambda i:centre(remaining[i]))
        a=remaining.pop(key)
        require(centre(a)<.000006 and a['layerId']==p['layer'],'Pad centre '+p['n'])
        b=a['defaultPad']
        require(a['padAngle'] in (0,90,180,270) and p['kind']==b['padType'],'Pad shape '+p['n'])
        w,h=b['width']*.0254,b['height']*.0254
        if a['padAngle'] in (90,270):w,h=h,w
        require(max(abs(w-p['w']),abs(h-p['h']))<.000006,'Pad size '+p['n'])
        hole=a['hole']
        has_hole=bool(hole and (hole['width'] or hole['height']))
        require(has_hole==bool(p.get('drill')),'Pad hole type '+p['n'])
        if has_hole:
            require(hole['holeType']==('ROUND' if p['drill'][0]==p['drill'][1] else 'SLOT'),'Drill shape '+p['n'])
            shape=sorted([a['hole'][v]*.0254 for v in ('width','height')])
            require(max(abs(i-j)for i,j in zip(shape,sorted(p['drill'])))<.00001,'Pad drill '+p['n'])
    require(not remaining,'Unexpected footprint land')
def compare(proj,r,catalog,land,lib):
    """Compare the current raw records with the captured native live snapshot and 49 supplier rows."""
    docs=parse((proj/'pcb/PCB1.epcb2').read_text('utf8'))
    uid,=docs['PCB']
    require(uid==r['layoutEvidence']['pcbUuid'],'PCB ID')
    p=docs['PCB'][uid];a=attrs(p)
    require(len(docs['DEVICE'])==len(docs['SYMBOL'])==49 and len(docs['FOOTPRINT'])==37,'Missing embedded libraries')
    require(set(catalog)=={x['META']['META']['attributes']['Supplier Part'] for x in docs['DEVICE'].values()},'Part set')
    def device(book,row):
        value=book['DEVICE'][row['device_id']]['META']['META']
        require(value['source'].split('|')[0]==row['source_device'],'Device UUID '+row['code'])
        props=value['attributes']
        for k,j in [('Supplier Part','code'),('Manufacturer Part','mpn'),('Manufacturer','brand'),('Footprint','embedded')]:
            require(props[k]==row[j],row['code']+' '+k)
        fp=book['FOOTPRINT'][row['embedded']]
        require(fp['META']['META']['title']==row['footprint'],'Footprint '+row['code'])
        source=fp['META']['META'].get('source','').split('|')[0]
        require((source==row['source_footprint'] and not row['local_footprint'])or
                (not source and row['local_footprint'] and row['code'] in ('C165948','C2909890','C5362283')),'Footprint origin '+row['code'])
        return props
    for x in catalog.values():
        device(docs,x)
        geometry(docs['FOOTPRINT'][x['embedded']],lib[x['code']]['pads'])
    comp={i['designator']:i for i in r['components']}
    require(len(comp)==len(r['components'])==len(p['COMPONENT'])==len(land)==255,'PCB component count')
    refByID={}
    for ident,obj in p['COMPONENT'].items():
        attr=a[ident];name=attr['Designator'];refByID[ident]=name
        c=comp[name];row=catalog[c['supplierPart']]
        # U14 and U15 inherit their package from DEVICE rather than storing an instance override.
        attr.setdefault('Footprint',docs['DEVICE'][attr['Device']]['META']['META']['attributes']['Footprint'])
        require(c['primitiveId']==ident and c['uniqueId']==obj['attrs']['Unique ID'] and c['supplierPart']==land[name]['code'],'PCB UID '+name)
        require(c['footprint']==attr['Footprint']==row['embedded'] and attr['Device']==row['device_id'],'PCB library '+name)
        require(c['layer']==obj['layerId']==1 and abs(c['rotation']-obj['angle'])%360<1e-5,'Orientation '+name)
        require(math.hypot(c['x_mm']-obj['x']*.0254,c['y_mm']-obj['y']*.0254)<.001,'Placement '+name)
    require(len(set(refByID.values()))==255,'Duplicate designator')
    paired=collections.Counter()
    for key,pad in p['PAD_NET'].items():
        typ,ident,num,oid=json.loads(key)
        fp=docs['FOOTPRINT'][a[ident]['Footprint']]
        require(typ=='PAD_NET' and num==fp['PAD'][oid]['num'],'PAD_NET key '+key)
        paired[refByID[ident],num,pad['padNet']]+=1
    original=collections.Counter((v['ref'],v['pin'],v['net'])for v in r['layoutEvidence']['pads'])
    require(paired==original and sum(original.values())==805,'Native pad ↔ net')
    require(len(p['PAD'])==11 and {v['num']:v['netName'] for v in p['PAD'].values() if v['num']}=={v['pin']:v['net'] for v in r['layoutEvidence']['freePads'] if v['pin']},'Free pads')
    pp=collections.Counter((v['layerId'],v['netName']) for v in p['POUR'].values())
    require(pp==collections.Counter((v['layer'],v['net'])for v in r['pours'])and len(p['POURED'])==4,'Copper zones')
    require({json.loads(v)[1]for v in p['NET'] if json.loads(v)[1]}==set(r['nets']),'PCB net set')
    def mil(x):return round(x*.0254,8)
    def mm(x):return round(x,8)
    seg=collections.Counter((v['netName'],v['layerId'],*(mil(v[k]) for k in ('startX','startY','endX','endY','width'))) for v in p['LINE'].values())
    compare_lines=collections.Counter((v['net'],v['layer'],*(mm(v[k+'_mm'])for k in ('x1','y1','x2','y2','width')))for v in r['tracks'])
    require(seg==compare_lines,'Tracks '+str(list((seg-compare_lines).elements())[:1]))
    vias=collections.Counter((v['netName'],round(mil(v['centerX']),3),round(mil(v['centerY']),3),v['holeDiameter'],v['viaDiameter'])for v in p['VIA'].values())
    compare_vias=collections.Counter((v['net'],mm(v['x_mm']),mm(v['y_mm']),v['drill_mil'],v['diameter_mil'])for v in r['vias'])
    require(vias==compare_vias,'Vias '+str(list((vias-compare_vias).elements())[:1]))
    seen=set()
    for j in range(1,11):
        page='P'+str(j)
        sch=parse((proj/'sch/Schematic1'/(page+'.esch2')).read_text('utf8'))
        q,=sch['SCH_PAGE'].values()
        require(q['META']['META']['title']==page,page)
        for i,at in attrs(q).items():
            if i not in q['COMPONENT'] or not at.get('Designator'):continue
            name=at['Designator'];v=comp[name];row=catalog[v['supplierPart']]
            require(name not in seen and land[name]['page']==page,'Page / duplicate '+name);seen.add(name)
            require(at['Device']==row['device_id'] and at['Unique ID']==v['uniqueId'],'Schematic ID '+name)
            props=device(sch,row)
            fid=row['embedded']
            require(docs['FOOTPRINT'][fid]['PAD']==sch['FOOTPRINT'][fid]['PAD'],'Schematic/PCB land differences '+name)
            require(props['Symbol']==at['Symbol'] and at['Symbol'] in sch['SYMBOL'],'Symbol '+name)
            for k in ('Footprint','Supplier Part','Manufacturer','Manufacturer Part'):
                require((at.get(k) or props[k])==props[k],'Unexpected per-instance override '+name+' '+k)
    require(seen==set(comp),'Missing schematic refs '+str(set(comp)-seen))
    return len(seen),len(docs['DEVICE']),len(docs['FOOTPRINT']),sum(paired.values())
