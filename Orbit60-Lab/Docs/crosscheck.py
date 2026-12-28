"""ORBIT / 60 LAB Rev.C. Verify the supplier snapshot against both Protel netlists, BOM, and PnP.
Python 3.10+ stdlib. Run from any directory. Default mode is read-only; exits non-zero on mismatch.
Extra --snapshot argument is for the JLCEDA bridge routed.json geometry report.
"""
from pathlib import Path
import zipfile,argparse,collections,csv,datetime,hashlib,json,math,re,sys
from decimal import Decimal
here=Path(__file__).resolve().parent
def require(test,message):
    if not test:raise ValueError(message)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def load(path):return json.loads(path.read_text('utf-8-sig'))
def table(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f,delimiter='\t'))
def pinlist(path,catalog):
    txt=path.read_text(encoding='utf-8-sig')
    require(txt.startswith('PROTEL NETLIST 2.0'),path.name+' must be Protel 2.0')
    refs={};lines={};seen={}
    for s in re.findall(r'(?ms)^\[\n(.*?)^\]',txt):
        def get(key):
            a=re.search('(?m)^'+re.escape(key)+'\n(.*)',s)
            require(a,path.name+' missing field '+key)
            return a[1].strip()
        ref=get('DESIGNATOR')
        require(ref not in refs,path.name+' duplicate '+ref)
        c=get('Supplier Part')
        require(c in catalog,path.name+' missing part in snapshot '+c)
        item=catalog[c]
        require(ref in item['refs'],ref+' SKU mismatch in '+path.name)
        for key,field in [('Supplier Footprint','net_package'),('Manufacturer Part','mpn'),('Manufacturer','bom_brand'),('FOOTPRINT','footprint')]:
            require(get(key)==item[field],ref+' '+key+' mismatch in '+path.name)
        refs[ref]=c
    for s in re.findall(r'(?ms)^\(\n(.*?)^\)',txt):
        lines=s.splitlines();name=lines[0].strip()
        require(name not in seen,'duplicate net '+name)
        contacts=[p.split()[0] for p in lines[1:] if p.strip()]
        require(len(contacts)==len(set(contacts))>=2,'repeated/single pin '+name)
        seen[name]=sorted(contacts)
    pins={p:n for n,items in seen.items() for p in items}
    require(len(pins)==sum(len(v) for v in seen.values()),'one pin appears in multiple nets')
    require(all(p.split('-')[0] in refs for p in pins),'unknown part in netlist')
    return refs,pins,seen
MIXED={'J1','J4'}
HOLES={'BZ1':2,'J2':4,'J3':5,'R19':2,'SW1':4,'SW2':4,'SW3':4,'U10':3,'J1':4,'J4':4,'J5':6}
def trace(docs, catalog):
    def check_rows(name, key, fields):
        with (docs/name).open(encoding='utf-8-sig',newline='') as f:
            table=csv.DictReader(f)
            require(len(set(table.fieldnames))==len(table.fieldnames),name+' duplicate header')
            rows=list(table)
        index={r[key]:r for r in rows}
        require(len(rows)==len(index) and set(index)==set(catalog),name+' scope')
        for c,row in index.items():
            for column,field in fields.items():
                wanted=catalog[c][field]
                require(row[column]==(','.join(wanted) if field=='refs' else '' if wanted is None else str(wanted)),name+' '+c+' '+column)
        return index
    check_rows('catalog.csv','商品编号',dict(位号='refs',单板用量='qty',制造商='brand',型号='mpn',商城封装='package',分类='category',包装='packing',
               商城页库存原数='stock',有货标记='stock_status',商品状态='cycle',单组粒数='ratio',可用组数='valid_units',贴片库存字段='smt_stock',
               采集时间='retrieved',商品页='url',来源='source',记录页面='source_url',手册来源='datasheet_source',手册='datasheet',页面SHA256='sha256',库标称封装='library_package',工程标称封装='net_package',工程制造商='bom_brand',工程封装='footprint',工程封装ID='embedded',原库封装UUID='source_footprint',原库器件UUID='source_device'))
    cart=check_rows('procurement.csv','原工程码',dict(位号='refs',单板数量='qty',品牌='brand',制造商型号='mpn',工程封装='footprint',商城封装='package',
                    商城页粒数='stock',组粒数='ratio',贴片库存字段='smt_stock'))
    pending=[]
    for c,r in catalog.items():
        row=cart[c]
        stamp=datetime.datetime.fromisoformat(r['retrieved'])
        require(stamp.tzinfo and re.fullmatch('[0-9a-f]{64}',r['sha256']),c+' origin')
        require(r['ratio']>0 and r['stock']>=0 and r['stock']//r['ratio']==r['valid_units'],c+' sale units')
        order=((r['qty']+r['ratio']-1)//r['ratio'])*r['ratio']
        require(int(row['单板整组参考'])==order,c+' order quantity')
        manual=r['code']=='C97521'
        ok=not manual and r['stock_status']=='yes' and r['cycle']=='normal' and order<=min(r['valid_units']*r['ratio'],r['warehouse_total'])
        require(r['manual_lot']==manual and row['普通可估采购数']==(str(order) if ok else '') and row['待询单板需求']==('' if ok else str(r['qty'])),c+' order hold')
        require(row['工程制造商']==r['bom_brand'] and row['库标称封装']==r['library_package'] and row['工程标称封装']==r['net_package'] and row['库器件UUID']==r['source_device'] and row['库封装UUID']==r['source_footprint'],c+' library metadata')
        require(row['单板可用']==('另询小批' if manual else '有货标记' if ok else '待采购复核'),c+' procurement hold')
        if not ok:pending.append(c)
        for ref in r['refs']:
            process='混装' if ref in MIXED else '直插' if ref in HOLES else '贴片'
            require(row['工艺']==process,c+' mounting '+ref)
    require(set(pending)=={'C15849','C20619471','C520869','C221874','C2909890','C15134','C97521','C22859'},'review changed snapshot')
    orig=catalog['C520869'];alt=load(docs/'R19-C10081.json')
    require(orig['refs']==['R19'] and orig['approval_required'] and alt['code']==orig['optional_same_mpn_code']=='C10081','R19 signoff')
    require(not alt['refs'] and alt['qty']==0 and alt['code'] not in catalog,'alternate assigned')
    require(all(orig[k]==alt[k] for k in ('mpn','brand','package')),'R19 part mismatch')
    require(all(orig['params'][k]==alt['params'][k] for k in ('长度','宽度','高度','脚间距')),'R19 dimensions differ')
    bands={x['code']:x['params']['亮电阻@10Lux'] for x in (orig,alt)}
    require(bands=={'C520869':'10kΩ~20kΩ','C10081':'8kΩ~20kΩ'},'R19 resistance bins at 10 lx changed')
    evidence=load(docs/'R19-review.json');a=evidence['default'];b=evidence['optional_pending_signoff']
    for ref,r in ((a,orig),(b,alt)):
        require(ref['code']==r['code'] and ref['domestic']['page_sha256']==r['sha256'],r['code']+' record')
        require(ref['domestic']['light_resistance_10_lx']==bands[r['code']],r['code']+' optical bin')
    require(a['domestic']['datasheet_sha256']==b['domestic']['datasheet_sha256'],'R19 drawing mismatch')
    require(all(a['library'][k]==b['library'][k] for k in ('footprint_source','model_UUID','lands_mil')),'R19 land pattern differs')
    return dict(csv_rows=len(cart),pending=sorted(pending),ordinary_short=sorted(set(pending)-{'C97521'}),manual_lot=['C97521'],orderable_codes=len(cart)-len(pending),grouped_estimate=sum(int(q['普通可估采购数']or'0')for q in cart.values()),pending_pieces=sum(int(q['待询单板需求']or'0')for q in cart.values()),optional_unassigned=alt['code'],light_resistance_by_code_at_10_lx=bands,mixed=sorted(MIXED),through_hole=sorted(set(HOLES)-MIXED))
EXTRA={'C124380','C21190','C22859','C364357','C49851','C7377','C97521'}
def authority(docs,catalog,spec):
    rows=load(docs/'source-fields.json')
    sources={a['code']:a for a in rows}
    require(len(rows)==len(sources)==49 and set(sources)==set(catalog),'source snapshot scope')
    parts=spec['parts'];lands=spec['land_count'];added=spec['new_footprints']
    require(set(added)==EXTRA and len(parts)==255 and {p['page'] for p in parts.values()}=={'P'+str(i)for i in range(1,11)},'reference scope')
    names=collections.Counter(z['name']for z in lands.values())
    duplicates=sorted(k for k,count in names.items()if count>1)
    require(len(lands)==37 and len(names)==35 and duplicates==['R0603','SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL'],'footprint identity')
    require({v['embedded'] for v in catalog.values()}==set(lands) and len({v['device_id']for v in catalog.values()})==49,'embedded identity')
    aliases={'C49851':('VSSOP-10','MSOP-10','MSOP-10'),'C7377':('SOIC-8','SOIC-8_150mil','SOIC-8_150mil'),'C97521':('SOIC-8-208mil','SOIC-8_208mil','SOIC-8-208mil')}
    assigned=set();pins=unconnected=contacts=holes=suffixed=0;netnames=set()
    for c,r in catalog.items():
        raw=sources[c]
        for field,value in raw.items():
            if field=='order_fields':continue
            if c=='C49851'and field in ('datasheet','datasheet_source'):
                require(raw['datasheet'] is None and r['datasheet_source']=='TI' and r['datasheet']=='https://www.ti.com/lit/ds/symlink/ina226.pdf','U13 datasheet provenance')
                continue
            require(field in r and r[field]==value,c+' source mismatch '+field)
        require(r['brand']==r['bom_brand'] and r['library_brand'].casefold()==r['brand'].casefold(),c+' manufacturer mismatch')
        require((r['package'],r['library_package'],r['net_package'])==aliases.get(c,(r['package'],)*3),c+' package alias')
        require(r['source_url'].startswith('https://item.szlcsc.com/') and r['url'].startswith('https://item.szlcsc.com/') and r['datasheet'].endswith('.pdf')and r['mpn'],c+' incomplete origin')
        for key in ('device_id','embedded','source_device','source_footprint'):
            require(re.fullmatch('[0-9a-f]{%d}'%(16 if key in ('device_id','embedded')else 32),r[key]),c+' '+key)
        require(r['qty']==len(set(r['refs']))==len(r['refs'])>0,c+' quantity or duplicate position')
        footprint=lands[r['embedded']]
        require(footprint['count']==len(footprint['pads'])and footprint['name']==r['footprint'],c+' embedded land pattern')
        for ref in r['refs']:
            require(ref not in assigned and ref in parts,ref+' unexpected or repeated position')
            assigned.add(ref);p=parts[ref]
            require(p['lcsc']==c and p['mpn'].removesuffix('_'+c)==r['mpn'],ref+' design identity')
            suffixed+=int(p['mpn']!=r['mpn'])
            require(set(p['p']).isdisjoint(p['nc'])and set(p['p'])|set(p['nc'])==set(footprint['pads']),ref+' logical to physical pin map')
            require(footprint['holes']==HOLES.get(ref,0),ref+' drill count')
            pins+=len(p['p']);unconnected+=len(p['nc']);contacts+=footprint['count'];holes+=footprint['holes']
            netnames.update(p['p'].values())
        if c in EXTRA:
            fixed=added[c];orders=raw['order_fields']
            require(raw['datasheet']==r['catalog_datasheet'] and r['drawing_sha256']==fixed['datasheet_sha256'] and re.fullmatch('[0-9a-f]{64}',fixed['datasheet_sha256']),c+' drawing provenance')
            require((fixed['mpn'],fixed['source_uuid'],fixed['footprint_id'],fixed['datasheet'],fixed['library_datasheet'])==(r['mpn'],r['source_footprint'],r['embedded'],r['datasheet'],r['library_datasheet']),c+' drawing identity')
            require((orders['minBuyNumber'],orders['theRatio'],orders['validStockNumber'])==(r['min_buy'],r['ratio'],r['valid_units']),c+' packaging')
            require([z['num']for z in fixed['pads_mil']]==footprint['pads'],c+' pad numbers')
    require(assigned==set(parts)and (pins,unconnected,contacts,holes,len(netnames),suffixed)==(766,36,805,42,123,6),'reference aggregate')
    require({c for c,a in catalog.items()if a['package']in ('','-')}=={'C964721'},'BT1 manufacturer drawing required')
    require(catalog['C97521']['smt_stock'] is None and (catalog['C97521']['min_buy'],catalog['C97521']['ratio'],catalog['C97521']['valid_units'])==(30000,30000,1),'U14 group is not one piece')
    require(catalog['C49851']['stock']==catalog['C49851']['smt_stock']==1,'U13 independent stock fields')
    require('C22775' not in catalog and catalog['C22859']['refs']==['R30','R31','R45']and catalog['C21190']['refs']==['R40','R41','R42'],'resistor placement')
    for c,value in [('C22859','10Ω'),('C21190','1kΩ'),('C364357','100mΩ')]:
        require(catalog[c]['params']['阻值']==value==catalog[c]['net_value'],c+' resistor value')
    require([parts['J5']['p'][str(i)]for i in range(1,7)]=='GND PROBE_A PROBE_B GND SQUARE SMOOTH'.split(),'J5 order')
    require(parts['R29']['p']=={'1':'V5_SW','2':'V5P'}and parts['U2']['p']['6']==parts['C2']['p']['1']=='V5_SW','shunt insertion')
    header=added['C124380']
    require(header['datasheet_sha256']==header['library_drawing_sha256']=='53219f777f842b9c4552c9b0cebe7a9b0d3cd4359781e84dc912006c6c6606af','J5 drawing hash')
    for i,q in enumerate(header['pads_mil']):
        box=q['defaultPad'];hole=q['hole']
        require((q['centerX'],q['centerY'],q['layerId'])==(-250+100*i,0,12) and (box['padType'],box['width'],box['height'])==('ELLIPSE'if i else 'RECT',70.866,70.866),'J5 pitch, pad and pin 1')
        require((hole['holeType'],hole['width'],hole['height'])==('ROUND',47.244,47.244),'J5 drill')
    for c,n,pitch,row,w,h in [('C49851',5,19.7,83.1,11,63.8),('C97521',4,50,138.98,24.803,88.583),('C7377',4,50,109.15,23.15,80.512)]:
        for i,q in enumerate(added[c]['pads_mil']):
            sign=1 if i<n else -1;box=q['defaultPad']
            require(abs(q['centerX']-sign*((i%n)-(n-1)/2)*pitch)<.001 and q['centerY']==-sign*row and q['layerId']==1 and not q['hole'],c+' footprint pitch and span')
            require((box['padType'],box['width'],box['height'])==('OVAL',w,h),c+' copper dimensions')
    return dict(source_count=len(rows),devices=len(catalog),schematic_pages=10,footprint_titles=len(names),embedded_footprints=len(lands),same_title_different_ids=duplicates,
                positions=len(parts),device_names_with_exact_code_suffix=suffixed,connected_pins=pins,NC_pins=unconnected,all_lands=contacts,through_hole_lands=holes,SMT_lands=contacts-holes,nets=len(netnames),
                J5=dict(drill_mm=1.2,pad_mm=1.8,pitch_mm=2.54,span_mm=12.7,square_diagonal_max_mm=round(.66*math.sqrt(2),4)),new_codes=sorted(EXTRA))

def verify_placement(pads,pnp,spec,catalog,boms):
    positions=collections.defaultdict(list)
    for z in pads:
        ref=z['ref'];pin=z['pin'];positions[ref].append(pin)
        require(z['net']==spec['parts'][ref]['p'].get(pin,''),ref+'-'+pin+' NC or net mismatch')
        code=boms[ref]
        if code not in EXTRA:continue
        q=spec['new_footprints'][code]['pads_mil'][int(pin)-1];pad=q['defaultPad'];shape=z['shape_mil']
        require((shape[0],z['layer'])==(pad['padType'],q['layerId'])and max(abs(shape[j]-pad[k])for j,k in ((1,'width'),(2,'height')))<.051,ref+'-'+pin+' copper shape')
        require(z['hole_mil']==(['ROUND',47.244]if code=='C124380' else None),ref+'-'+pin+' drill')
        row=pnp[ref];angle=math.radians(float(row['Rotation']))
        dx=q['centerX']*.0254;dy=q['centerY']*.0254
        x=float(row['Ref X'][:-2])+dx*math.cos(angle)-dy*math.sin(angle)
        y=float(row['Ref Y'][:-2])+dy*math.cos(angle)+dx*math.sin(angle)
        require(math.hypot(x-z['x_mm'],y-z['y_mm'])<=.004,ref+'-'+pin+' copper center')
    for ref,code in boms.items():
        require(sorted(positions[ref])==sorted(spec['land_count'][catalog[code]['embedded']]['pads']),ref+' physical pin numbering')

def verify_project(project,catalog,spec):
    def sheets():
        if project.is_dir():
            for p in sorted(project.rglob('*.esch2')):yield p.name,p.read_text('utf-8-sig')
        else:
            with zipfile.ZipFile(project) as z:
                for name in sorted(z.namelist()):
                    if not name.endswith('.esch2'):continue
                    require(z.getinfo(name).file_size<=32*1024*1024,'sheet too large')
                    yield Path(name).name,z.read(name).decode('utf-8-sig')
    pages=set();devs=set();fps=set();byid={};copies=collections.Counter()
    for c,r in catalog.items():byid.setdefault(r['embedded'],r)
    for filename,content in sheets():
        require(filename not in pages,'duplicate schematic filename '+filename);pages.add(filename)
        kind=ident=None;used=set();records={};locals_on_page=set()
        for line in content.splitlines():
            if '||'not in line:continue
            head,data=line.split('||',1);tt=json.loads(head)['type']
            if tt not in ('DOCHEAD','META','PAD'):continue
            q=json.loads(data[:-1])
            if tt=='DOCHEAD':
                kind=q['docType'];ident=q['uuid'];continue
            if tt=='META'and kind=='DEVICE':
                a=q.get('attributes',{});c=a.get('Supplier Part','')
                if not c:continue
                require(c in catalog,c+' unexpected embedded part')
                r=catalog[c];require((ident,q.get('source','').split('|')[0])==(r['device_id'],r['source_device']),c+' embedded device identity')
                for key,field in [('Supplier Footprint','net_package'),('Manufacturer Part','mpn'),('Manufacturer','bom_brand'),('Footprint','embedded'),('Datasheet','net_datasheet'),('Value','net_value')]:
                    require(a.get(key,'')==r[field],filename+' '+c+' embedded '+key)
                devs.add(c);used.add(r['embedded']);locals_on_page.add(c)
            elif tt=='META'and kind=='FOOTPRINT'and ident in byid:
                r=byid[ident]
                require((q['title'],q.get('source','').split('|')[0])==(r['footprint'],'' if r['local_footprint']else r['source_footprint']),filename+' '+ident+' footprint identity')
                require(ident not in records,'duplicate embedded footprint')
                records[ident]=[];fps.add(ident)
            elif tt=='PAD'and kind=='FOOTPRINT'and ident in records:records[ident].append(q)
        require(used<=set(records),filename+' missing footprint definition')
        expected={p['lcsc']for p in spec['parts'].values()if p['page']==Path(filename).stem}
        require(expected==locals_on_page,filename+' embedded supplier scope')
        for ident,seq in records.items():
            model=spec['land_count'][ident]
            require(sorted(z['num'] for z in seq)==sorted(model['pads'])and sum(z['layerId']==12 and (z.get('hole')or{}).get('width',0)>0 for z in seq)==model['holes'],ident+' pad count or holes')
            for c,a in spec['new_footprints'].items():
                if a['footprint_id']!=ident:continue
                actual={z['num']:z for z in seq}
                for q in a['pads_mil']:
                    z=actual[q['num']]
                    require(all(z.get(k)==v for k,v in q.items()),ident+' pad geometry '+q['num'])
                copies[c]+=1
    require(pages=={f'P{i}.esch2'for i in range(1,11)}and devs==set(catalog)and fps==set(byid)and set(copies)==EXTRA,'embedded project scope')
    return dict(schematic_pages=len(pages),devices=len(devs),embedded_footprints=len(fps),new_codes_with_exact_pad_geometry=sorted(copies))

def inspect(fab,sch,docs,snap=None,project=None):
    files=[docs/'catalog.json',fab/'Orbit60_BOM.csv',fab/'Orbit60_PickAndPlace.csv',sch/'Orbit60_NET.net',fab/'Orbit60_PCB.net']
    files.extend(docs/f for f in ("catalog.csv","procurement.csv","R19-review.json","R19-C10081.json","source-fields.json","reference.json"))
    records=load(files[0]);catalog={item['code']:item for item in records}
    require(len(catalog)==len(records)==49,'expected 49 unique catalog rows')
    require(all(v['qty']==len(set(v['refs']))==len(v['refs']) for v in records),'repeated refs or quantity mismatch')
    require(sum(v['qty'] for v in records)==255,'expected 255 positions')
    require(all(v['source_url'].startswith('https://item.szlcsc.com/') and v['url'].startswith('https://item.szlcsc.com/') and v['datasheet'].endswith('.pdf') and v['brand'] and v['mpn'] for v in records),'incomplete catalog records')
    require({r['code'] for r in records if r['package'] in ('-','')}=={'C964721'},'recheck unlabelled packages')
    supply=trace(docs,catalog)
    spec=load(docs/'reference.json')
    proof=authority(docs,catalog,spec)
    archive=verify_project(project,catalog,spec) if project else None
    boms={};bill=table(files[1])
    for row in bill:
        require(row['Supplier']=='LCSC','supplier mismatch in BOM')
        c=row['Supplier Part'];item=catalog[c];refs=row['Designator'].split(',')
        require(sorted(refs)==sorted(item['refs']) and int(row['Quantity'])==item['qty'],c+' BOM quantity or positions')
        for a,b in [('Manufacturer','bom_brand'),('Manufacturer Part','mpn'),('Footprint','footprint')]:
            require(row[a]==item[b],c+' BOM mismatch '+a)
        for k in refs:
            require(k not in boms,'duplicate BOM position '+k);boms[k]=c
    require(len(boms)==255 and len(bill)==len(set(boms.values()))==49,'BOM scope')
    an,bn,nets=pinlist(files[3],catalog)
    ap,bp,nets2=pinlist(files[4],catalog)
    require(an==ap==boms,'component mismatch across exports')
    require(bn==bp and len(nets)==123 and len(bn)==766,'pin/net mismatch')
    want={f'{k}-{pin}':name for k,info in spec['parts'].items() for pin,name in info['p'].items()}
    require(bn==want,'both netlists must equal all 766 design-intent connections')
    pnp={};counts=collections.Counter()
    for row in table(files[2]):
        ref=row['Designator'];c=boms[ref];item=catalog[c]
        require(ref not in pnp,'duplicate placement '+ref)
        require(row['Footprint']==item['footprint'] and row['Device']==spec['parts'][ref]['mpn'] and row['Device'].removesuffix('_'+c)==item['mpn'],ref+' placement part mismatch')
        dp=row['Datasheet'].replace('ti.com/cn/','ti.com/')
        require(dp in (item['datasheet'],item['library_datasheet'],item['net_datasheet']) or (dp.startswith('https://item.szlcsc.com/datasheet/') and dp.endswith('/'+item['url'].split('/')[-1])),ref+' placement datasheet mismatch')
        require(row['Layer']=='T',ref+' unexpected placement side')
        require(row['Supplier']=='LCSC' and row['SMD']==('No' if ref in HOLES else 'Yes'),ref+' mounting/supplier in placement')
        require(int(row['Pins'])==spec['land_count'][item['embedded']]['count'],ref+' physical contacts')
        pnp[ref]=row
        counts[row['SMD']]+=1
    require(set(boms)==set(pnp),'PnP coverage')
    expected={
        'VBUS':'C1-1 D62-1 J1-A9 J1-B9 R4-2 U2-1 U2-3','USB_V3':'C38-1 U11-8',
        'HOST5':'C39-1 C40-1 C42-1 D66-5 J4-B4A9 J4-A4B9 R27-2 R28-2 U11-5 U12-7',
        'USB_N':'D66-1 D66-6 J4-B7 J4-A7 U11-2','USB_P':'D66-3 D66-4 J4-A6 J4-B6 U11-1',
        'CC1':'D63-1 J1-A5 R1-1','CC2':'D64-1 J1-B5 R2-1','CC3':'D67-1 J4-A5 R23-1','CC4':'D68-1 J4-B5 R24-1',
        'SDA':'J2-4 R11-1 U1-43 U4-15','SCL':'J2-3 R12-1 U1-42 U4-16',
        'SDA2':'R20-1 U1-22 U6-1 U7-4 U8-6 U9-5 U13-4','SCL2':'R21-1 U1-21 U6-2 U7-2 U8-4 U9-6 U13-5',
        'HOST_RX':'R27-1 U11-7 U12-8','HOST_TX':'R28-1 U11-6 U12-1','MCU_RX':'R26-1 U1-31 U12-4','MCU_TX':'R25-1 U1-30 U12-5',
        'ILIM':'R3-1 U2-5','FAULT':'D61-2 U2-4','FAULT_A':'D61-1 R4-1',
        'IR_IN':'U1-11 U10-1','IR_3V':'C36-1 C37-1 R22-2 U10-3','BUZZ':'R14-1 U1-18',
        'BZ_K':'BZ1-2 D65-2 Q1-3','RTC_BAT':'BT1-1 U4-14','LUX':'C16-1 R13-1 R19-2 U1-10'}
    expected.update(V5_SW='U2-6 C2-1 R29-1 R30-1',IS_P='C43-1 R30-2 U13-10',IS_N='C43-2 R31-2 U13-9',
        MEM_CS='R32-1 U1-14 U14-1',SPI_CLK='R35-1 U1-15',MEM_CLK='R35-2 U14-6',MEM_DO='U1-16 U14-2',MEM_DI='U1-17 U14-5',
        LAB_PWM='R42-1 R43-1 R44-1 U1-19',SQUARE='J5-5 D71-1 R42-2',SMOOTH='J5-6 D72-1 R43-2 C50-1',
        VBUF='R45-2 C49-1 C51-1 U15-8',ADC_A='C47-1 R40-2 U1-12',ADC_B='C48-1 R41-2 U1-13')
    for net,want in expected.items():require(nets[net]==sorted(want.split()),'check full node '+net)
    check_parts={'U2':'VBUS GND VBUS FAULT ILIM V5_SW','U3':'V5P GND V5P - V3V3','U5':'GND PIX_IN GND PIX_BUF V5P','U6':'SDA2 SCL2 V3V3 GND',
        'U7':'V3V3 SCL2 GND SDA2 GND V3V3 GND GND GND V3V3','U8':'V3V3 - - SCL2 GND SDA2 GND V3V3 - GND - GND - V3V3 - -',
        'U9':'GND GND GND GND SDA2 SCL2 GND V3V3','U10':'IR_IN GND IR_3V','U11':'USB_P USB_N GND - HOST5 HOST_TX HOST_RX USB_V3',
        'U12':'HOST_TX GND V3V3 MCU_RX MCU_TX V3V3 HOST5 HOST_RX','D65':'V3V3 BZ_K','D66':'USB_N GND USB_P USB_P HOST5 USB_N',
        'J2':'GND V3V3 SCL SDA','J3':'V3V3 SWDIO GND SWCLK NRST','BT1':'RTC_BAT GND','R20':'SDA2 V3V3','R21':'SCL2 V3V3',
        'R25':'MCU_TX V3V3','R26':'MCU_RX V3V3','R27':'HOST_RX HOST5','R28':'HOST_TX HOST5'}
    check_parts.update(U13='GND GND - SDA2 SCL2 V3V3 GND V5P IS_N IS_P',U14='MEM_CS MEM_DO MEM_WP GND MEM_DI MEM_CLK MEM_HOLD V3V3',
        U15='BUF_A BUF_A DIV_A GND DIV_B BUF_B BUF_B VBUF',J5='GND PROBE_A PROBE_B GND SQUARE SMOOTH',C2='V5_SW GND',
        R29='V5_SW V5P',R30='V5_SW IS_P',R31='V5P IS_N',C43='IS_P IS_N',R45='V3V3 VBUF')
    for i in range(1,61):
        check_parts['D'+str(i)]='V5P '+(f'LED{i:02}' if i<60 else '-')+f' GND LED{i-1:02}'
        check_parts['C'+str(100+i)]='V5P GND'
    for ref,line in check_parts.items():
        for i,want in enumerate(line.split(),1):
            pin=f'{ref}-{i}'; require(bn.get(pin,'-')==want,pin+' expected '+want)
    sums=collections.defaultdict(Decimal)
    caps=collections.defaultdict(list)
    for ref,c in boms.items():
        if ref[0]!='C':continue
        val=catalog[c]['params']['容值']
        mult={'uF':Decimal(1),'nF':Decimal('.001')}[val[-2:]]
        if ref=='C43':
            require(val=='100nF' and bn['C43-1']=='IS_P' and bn['C43-2']=='IS_N','C43 must be differential')
            continue
        require(bn[ref+'-2']=='GND',ref+' return')
        sums[bn[ref+'-1']]+=Decimal(val[:-2])*mult
        caps[bn[ref+'-1']].append(ref)
    rails={k:float(v) for k,v in sorted(sums.items())}
    require(rails['VBUS']==1.0 and rails['HOST5']==1.2 and rails['V5_SW']==10.0 and rails['V5P']==186.8 and rails['V3V3']==37.51 and rails['VBUF']==4.8 and rails['ADC_A']==rails['ADC_B']==.01 and rails['SMOOTH']==.1,'power node capacitance '+str(rails))
    for ref,ohms in {'R1':'5.1kΩ','R2':'5.1kΩ','R23':'5.1kΩ','R24':'5.1kΩ','R3':'56kΩ','R11':'4.7kΩ','R12':'4.7kΩ','R20':'2kΩ','R21':'2kΩ','R13':'10kΩ','R22':'33Ω','R29':'100mΩ','R30':'10Ω','R31':'10Ω','R35':'33Ω','R36':'100kΩ','R37':'100kΩ','R38':'100kΩ','R39':'100kΩ','R40':'1kΩ','R41':'1kΩ','R42':'1kΩ','R43':'10kΩ','R44':'100kΩ','R45':'10Ω'}.items():
        pr=catalog[boms[ref]]['params']; require(pr['阻值']==ohms and pr['精度']=='±1%',ref+' resistor value')
    result=dict(status='pass',scope='ORBIT / 60 LAB Rev.C. Frozen supplier snapshot, not live stock or assembly approval.',refs=len(pnp),SKUs=len(catalog),nets=len(nets),connected_pins=len(bn),pnp_smd_flag=dict(counts),procurement=supply,specific_full_nodes_checked=len(expected),specific_pin_tables_checked=len(check_parts),
                exact_part_in_both_netlists_bom_and_pnp=len(pnp),supplier_package_nonempty=48,source_records=proof,differential_C43_uF=.1,missing_label={'C964721':'BT1, supplier package is "-" in the catalog and netlists. See the manufacturer layout.'},nominal_capacitance_uF=rails,sha256={f.name:sha(f) for f in files})
    if archive:result['project']=archive
    if snap:
        raw=load(snap);pads=raw['layoutEvidence']['pads'];net_pads=[p for p in pads if p['net']]
        holes=collections.Counter(p['ref'] for p in pads if p['hole_mil'])
        lands=collections.Counter(p['ref'] for p in pads)
        require(len(pads)==805 and len(net_pads)==769 and holes==HOLES,'through-hole/surface land counts')
        require(lands=={k:int(r['Pins']) for k,r in pnp.items()},'placement vs physical land counts')
        require(all(p['net']=='GND' for p in pads if p['hole_mil'] and p['ref'] in MIXED),'USB shell ground')
        pins={};cnt=collections.Counter()
        for p in net_pads:
            pin=p['ref']+'-'+p['pin']
            require(pins.setdefault(pin,p['net'])==p['net'],pin+' inconsistent shared lands')
            cnt[pin]+=1
        shared={k:v for k,v in cnt.items() if v>1}
        require(shared=={'J1-7':4} and pins==bn,'snapshot pads mismatch')
        verify_placement(pads,pnp,spec,catalog,boms)
        pos={c['designator']:c for c in raw['components']}
        require(set(pos)==set(boms),'position scope')
        err=[];rot=[]
        for ref,c in pos.items():
            p=pnp[ref]
            require(c['supplierPart']==boms[ref] and c['layer']==1 and c['part']==catalog[boms[ref]]['mpn'] and c['footprint']==catalog[boms[ref]]['embedded'],ref+' placement code/model/side')
            err.append(math.hypot(float(p['Ref X'][:-2])-c['x_mm'],float(p['Ref Y'][:-2])-c['y_mm']))
            rot.append(abs((float(p['Rotation'])-c['rotation']+180)%360-180))
        require(max(err)<.00025 and max(rot)<.001,'placement coordinates/rotations')
        contacts={p['pin']:{'net':p['net'],'X':round(p['x_mm']-75,3),'Y':round(p['y_mm']-75,3)} for p in raw['layoutEvidence']['freePads'] if p['pin'].startswith('TP') and p['layer']==2}
        require({k:d['net'] for k,d in contacts.items()}=={'TP1':'V5P','TP2':'GND','TP3':'VBUS','TP4':'V3V3'},'rear test points')
        result['snapshot']=dict(sha256=sha(snap),all_component_lands=len(pads),connected_lands=len(net_pads),smd_lands=len(pads)-sum(holes.values()),through_lands=sum(holes.values()),usb_shell_slots=sum(holes[k] for k in MIXED),shared_pin_lands=shared,unknown_net_mismatches=0,
                                max_position_difference_mm=round(max(err),8),max_rotation_difference_deg=round(max(rot),8),rear_contacts_mm_front_view_origin_board_center=contacts)
    return result
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fab',type=Path,default=here.parent/'Fab');parser.add_argument('--sch',type=Path,default=here.parent/'Schematic')
    parser.add_argument('--docs',type=Path,default=here);parser.add_argument('--snapshot',type=Path)
    parser.add_argument('--project',type=Path,help='JLCEDA ZIP or extracted project directory')
    parser.add_argument('--catalog-only',action='store_true',help='Source snapshot, reference, pricing units and aliases only')
    args=parser.parse_args()
    if args.catalog_only:
        records=load(args.docs/'catalog.json')
        catalog={r['code']:r for r in records}
        ref=load(args.docs/'reference.json')
        require(len(records)==len(catalog)==49,'catalog rows')
        result=dict(status='catalog_only',source_records=authority(args.docs,catalog,ref),procurement=trace(args.docs,catalog))
        if args.project:result['project']=verify_project(args.project,catalog,ref)
    else:result=inspect(args.fab,args.sch,args.docs,args.snapshot,args.project)
    print(json.dumps(result,indent=2,ensure_ascii=True))
