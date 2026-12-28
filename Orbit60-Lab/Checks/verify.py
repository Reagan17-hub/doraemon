"""Read-only ORBIT / 60 LAB Rev.C delivery check. Python 3.10+ standard library.
Run from the extracted directory with python -B -X utf8 Checks/verify.py
Use --design to skip the outer file manifest after adding your own files.
This checks the released revision, not arbitrary modified projects.
"""
from pathlib import Path, PurePosixPath
from collections import Counter
from xml.etree import ElementTree as ET
import argparse,csv,hashlib,io,json,math,re,sys,zipfile
sys.dont_write_bytecode=True
import native_read
from native_read import require
ROOT=Path(__file__).resolve().parent.parent
ARCHIVE='Orbit60Lab-JLCEDA-RevC.zip'
EXPECTED={
    ARCHIVE:'9cb73322029d48d2db4437b63d221139afb5993e3f733318a77ba57de1d258d3',
    'Fab/Orbit60_Gerber.zip':'d16a298d64e8bd4694330139eba6fd933528ff7fbdac978a3b34c6bc19106697',
    'Docs/catalog.json':'e6b0bd5ca42aa0acb43fd5956c14c076b5e65e29b535002bad8877747a2a87c4',
    'Firmware/release/orbit-lab.bin':'b863cd1ef1b9f33881d20ff83d6da9e98d606fbb5204c46eebe3a000dda69479'
}
def safe(name):
    p=PurePosixPath(name)
    require(not p.is_absolute()and name and not any(x in name for x in ['\\',':','\0','\n','\r']) and all(v not in ('','.','..')for v in name.split('/')) and (ROOT/name).resolve().is_relative_to(ROOT),'Bad path '+name)
    return ROOT/name
def load(name):return json.loads(safe(name+'.json').read_text('utf8'))
def digest(name):
    h=hashlib.sha256()
    with safe(name).open('rb') as f:
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
    return h.hexdigest()
def match(name,d):require(digest(name)==d,'SHA256 mismatch '+name)
def hashes():
    seen=set();errors=[]
    for line in (ROOT/'SHA256SUMS').read_text('utf8').splitlines():
        d,sep,name=line.partition('  ')
        require(sep and re.fullmatch('[a-f0-9]{64}',d) and name.casefold() not in seen,'Bad manifest line '+line[:100])
        seen.add(name.casefold())
        try:match(name,d)
        except (ValueError,OSError) as e:errors.append(str(e))
    require(not errors,'\n'.join(errors[:20]))
    require({f.casefold()for f in (*EXPECTED,'index.html','README.md','Checks/native_read.py','Checks/verify.py','Checks/routed.json','Project/Orbit60Lab/Orbit60Lab.eprj3')}<=seen,'Incomplete manifest')
    return len(seen)
def archive():
    proof=load('Checks/archive')
    require(proof['name']==ARCHIVE and proof['cleanExtract'] and proof['sha256']==EXPECTED[ARCHIVE],'Archive receipt')
    expected={'Orbit60Lab/'+k:v for k,v in proof['sources'].items()}
    with zipfile.ZipFile(ROOT/ARCHIVE)as z:
        require(len(z.infolist())==len(expected)==14 and set(z.namelist())==expected.keys(),'Native file names')
        for k,d in expected.items():
            require(hashlib.sha256(z.read(k)).hexdigest()==d,'Archive member '+k)
            match('Project/'+k,d)
def workbook(data,count):
    """Read the exact one-sheet exports. Retain sparse cells, non-ASCII and quotation marks."""
    tag='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(data))as z:
        require(len([n for n in z.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml',n)])==1,'Unexpected sheet count')
        strings=[''.join(x.itertext())for x in ET.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml'in z.namelist()else []
        doc=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    rows=[]
    for j,row in enumerate(doc.iter(tag+'row'),1):
        require(int(row.get('r'))==j,'Row mismatch')
        cells=['']*count;seen=set()
        for c in row.findall(tag+'c'):
            require(c.find(tag+'f')is None,'Unexpected formula')
            cell=c.get('r');kind=c.get('t')
            require(re.fullmatch('[A-Z]'+str(j),cell)and cell not in seen,'Bad cell '+cell)
            seen.add(cell);i=ord(cell[0])-65;v=c.findtext(tag+'v') or ''
            if kind=='s':v=strings[int(v)]
            elif kind=='inlineStr':v=''.join(c.itertext())
            require(i<count or not v,'Extra cell '+cell)
            if i<count:cells[i]=v
        rows.append(cells)
    # The BOM has a styled, empty row after its 49 item rows.
    while rows and not any(rows[-1]):rows.pop()
    return rows
def exports(stem,width,size):
    p=ROOT/'Fab'/('Orbit60_'+stem)
    t=list(csv.reader(io.StringIO(p.with_suffix('.csv').read_text('utf-8-sig')),delimiter='\t'))
    x=workbook(p.with_suffix('.xlsx').read_bytes(),width)
    require(len(t)==len(x)==size+1 and all(len(s)==width for s in t) and len(set(t[0]))==width,'Bad export shape '+stem)
    for j,(a,b)in enumerate(zip(t,x),1):
        require(a==b,stem+' XLSX/CSV row '+str(j))
    return [dict(zip(t[0],s))for s in t[1:]]
def unique(rows,key,n):
    table={t[key]:t for t in rows}
    require(len(rows)==len(table)==n,'Index '+key)
    return table
def parts(r,cat,m,bom,pnp):
    lib=unique(m['items'],'code',49);refs=unique(m['refs'],'ref',255)
    require(len({u['fp']for u in lib.values()})==35 and len({u['embedded']for u in lib.values()})==37,'Footprint IDs')
    require(set(cat)==set(lib)==set(bom)and set(pnp)==set(refs),'SKU or designator set')
    require(Counter(z['stockStatus']for z in lib.values())==Counter(yes=41,no=7,lot=1),'Stock snapshot classification')
    require({z['code']for z in lib.values()if z['local']}=={'C165948','C2909890','C5362283'},'Local footprints')
    for code,row in cat.items():
        require(re.fullmatch(r'C\d+',code) and row['url'].startswith('https://item.szlcsc.com/'),'Missing listing '+code)
        a,b=lib[code],bom[code]
        names=[x.strip()for x in b['Designator'].split(',')]
        require(set(names)==set(row['refs'])==set(a['refs']) and len(set(names))==len(names)==int(b['Quantity'])==row['qty'],'BOM positions '+code)
        for key,col,attr in [('mpn','Manufacturer Part','mpn'),('brand','Manufacturer','brand'),('fp','Footprint','footprint')]:
            require(a[key]==b[col]==row[attr],code+' '+col)
        for key,attr in [('embedded','embedded'),('sourceDevice','source_device'),('sourceFp','source_footprint'),('local','local_footprint'),('shopDigest','sha256')]:
            require(a[key]==row[attr],code+' '+key)
        require(b['Supplier']=='LCSC' and all(refs[n]['code']==code for n in names),'Supplier '+code)
    require(sum(int(b['Quantity'])for b in bom.values())==255,'BOM count')
    placed=unique(r['components'],'designator',255);physical=Counter()
    for n,v in refs.items():
        code=v['code'];row=pnp[n];item=lib[code]
        require(placed[n]['supplierPart']==code and placed[n]['footprint']==item['embedded'],n+' assigned code')
        require(row['Layer']=='T' and row['Supplier']=='LCSC' and row['Footprint']==item['fp']and row['Device'] in (item['mpn'],item['mpn']+'_'+code),n+' PnP part')
        require(abs(math.remainder(placed[n]['rotation']-v['a'],360))<1e-5 and float(row['Rotation'])==v['a'],n+' PnP angle')
        def point(pre):
            fields=[row[pre+' '+axis] for axis in 'XY'];require(all(s.endswith('mm') for s in fields),n+' units')
            return [float(s[:-2]) for s in fields]
        q=[v['x'],v['y']]
        require(q==point('Mid') and math.dist(q,[placed[n]['x_mm'],placed[n]['y_mm']])<=.001,n+' center')
        require(int(row['Pins'])==len(v['pads'])==len(item['pads'])==v['smd']+v['pth'],n+' pad count')
        require((row['SMD']=='Yes')==(not v['pth']),n+' SMD flag')
        delta=min(math.dist(point('Pad'),(h['x'],h['y']))for h in v['pads'] if h['pin']==v['anchor'])
        require(delta<.003 and abs(delta-v['anchorError'])<=1e-6,n+' PnP anchor')
        for h in v['pads']:
            physical[n,h['pin'],h['net'],h['x'],h['y']]+=1
            require(h['cu']>=.998,n+' copper overlap')
    native=Counter((p['ref'],p['pin'],p['net'],p['x_mm'],p['y_mm'])for p in r['layoutEvidence']['pads'])
    require(physical==native and len({(a,b)for a,b,*_ in physical})==802 and len({(a,b)for a,b,k,*_ in physical if k})==766,'Land map / pins')
    require(sum(x['smd'] for x in refs.values())==763 and sum(x['pth'] for x in refs.values())==42,'Pad families')
    return refs
def engineering(r):
    ck=load('Checks/checks');s=load('Checks/exports');pr=load('Checks/pre_fab');cr=load('Checks/circuit')
    require(r['board']=={'layers':6,'width_mm':150,'height_mm':150} and r['stackup']['inner_signal_track_count']==0,'Stack')
    require((len(r['tracks']),len(r['vias']),len(set(r['nets'])),len(r['pours']))==(1043,388,123,4),'Route counts')
    require(r['drc']['state']=='passed' and ck['drc']['totalCount']==ck['rats']==r['ratlines']==0,'PCB checks')
    require(s['ok'] and s['manifestComplete'] and s['drc']['passed'] and s['drc']['totalCount']==0 and len(s['pages'])==10 and sum(v['componentCount']for v in s['pages'])==255,'Schematic checks')
    require(pr['ok'] and not pr['failures'] and not pr['warnings'] and pr['fiducialsBySide']=={'top':3,'bottom':0},'Pre-fab')
    require(cr['sch_pcb_equal'] and cr['logicalPins']==766 and cr['ipcTests']==cr['nodes']==1200 and all(not cr[k]for k in ['opens','shorts','unassignedPads','loose']),'CAM connectivity')
    require(cr['through']==430 and cr['unplated']==8 and cr['vias']==388 and cr['slots']==8,'Drills')
    detail=load('Checks/reference')
    match('Checks/routed.json',detail['snapshotSHA256']);match('Fab/Orbit60_Gerber.zip',detail['gerberSHA256'])
    require(len(detail['nets'])==123 and len(detail['transfers'])==155 and not detail['gaps'],'Reference review')
    require(len(detail['voids'])==258 and all(x['own'] and x['net']==x['nearest'] and x['max_land_mm']<=.264 for x in detail['voids']),'Unclassified return relief')
    a,b,c=load('Checks/bend')['cases']
    require([x['id'] for x in (a,b,c)]==['baseline','accepted','larger'] and [len(x['flags'])for x in (a,b,c)]==[1,0,0],'Bend candidates')
    require(all(x['ipc']==1200 and x['drc']==x['rats']==0 for x in (a,b,c)),'Trial checks')
    match('Fab/Orbit60_Gerber.zip',b['cam']);match('Checks/routed.json',b['snapshot']);match('Project/Orbit60Lab/pcb/PCB1.epcb2',b['native_board'])
    require(c['result']['gap_mm']<a['result']['gap_mm']<b['result']['gap_mm'] and b['result']['over_void_mm2']<a['result']['over_void_mm2'],'Bend selection')
    accepted=sorted([[t[k] for k in ['x1_mm','y1_mm','x2_mm','y2_mm']] for t in r['tracks'] if t['net']=='SDA2' and t['layer']==1 and 76<t['x1_mm']<77.3 and 61<t['y1_mm']<64.38],key=lambda v:v[1])
    require(len(accepted)==2 and accepted==b['editor_lines'],'Unexpected accepted route')
    print('PASS  Two bend trials, selected copper and 258 same-net relief fragments')
    stencil=load('Footprints/stencil')
    require((stencil['native'],stencil['removed'],stencil['remaining'])==(771,8,763),'Stencil variants')
    match('Footprints/Orbit60Lab-SMT-only.GTP',stencil['optional'])
    with zipfile.ZipFile(ROOT/'Fab/Orbit60_Gerber.zip')as z:
        require(hashlib.sha256(z.read('Gerber_TopPasteMaskLayer.GTP')).hexdigest()==stencil['source'],'Original GTP')
        require(z.testzip()is None,'Gerber CRC')
def linked():
    cad=load('Mechanical/CAD/verification')
    match(ARCHIVE,cad['reopened_project_sha256'])
    for k,v in cad['inputs_sha256'].items():match(k,v)
    for m in cad['models']:match('Mechanical/CAD/'+m['file'],m['hash'])
    require(len(cad['models'])==3,'STEP count')
    a=load('Analysis/checks');c=load('Console/report');sim=load('Simulator/source/verification')
    require(a['status']=='PASS' and c['passed'] and sim['simulatedOnly'],'Software status')
    for k,v in a['sha256'].items():match('Analysis/'+k,v)
    match('Console/index.html',c['console']);match('Firmware/release/orbit-lab.bin',c['firmware'])
    match('Simulator/index.html',sim['htmlSha256'])
def design():
    for n,d in EXPECTED.items():match(n,d)
    archive()
    print('PASS  14 native sources, project archive and CAM anchors')
    r=load('Checks/routed');m=load('Footprints/Land-Map');catalog=unique(load('Docs/catalog'),'code',49)
    b=unique(exports('BOM',10,49),'Supplier Part',49)
    p=unique(exports('PickAndPlace',18,255),'Designator',255)
    refs=parts(r,catalog,m,b,p)
    print('PASS  5,108 XLSX/TSV cells, 49 LCSC items, 255 placements and 805 physical pads')
    result=native_read.compare(ROOT/'Project/Orbit60Lab',r,catalog,refs,unique(m['items'],'code',49))
    require(result==(255,49,37,805),'Raw project')
    print('PASS  PCB + 10 sheets, 37 embedded packages, PAD_NET, 1,043 tracks and 388 vias')
    audit=load('Checks/placement-identities')
    proof=audit['placements']
    require(audit['passed'] and proof['compared_symbol_maps']==255 and proof['pin_nets_match'],'Native schematic pin maps')
    match('Schematic/Orbit60_NET.net',proof['netlist_sha256'])
    require(set(proof['missing_footprint_sources'])=={'J4','U6','U7'},'Footprint origins')
    for ref,item in unique(proof['rows'],'designator',255).items():
        q=refs[ref];c=catalog[q['code']]
        require(item['lcsc']==q['code']and item['mpn']==c['mpn']and item['footprint']==c['embedded'],'Native identity '+ref)
        require(item['pin_nets']=={v['pin']:v['net'] for v in q['pads']},'Pin net '+ref)
    engineering(r);linked()
    print('PASS  Saved design checks, CAM reports, STEP, analysis, simulator, console and firmware identities')
    print('NOTE  7 stock shortages, 1 bulk-only item and 3 locally adjusted footprint patterns need attention.')
    print('NOTE  This is a digital consistency check. It does not verify electrical performance or current stock.')
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--design',action='store_true',help='Run design checks only')
    args=ap.parse_args()
    try:
        if not args.design:print('PASS ',hashes(),'listed files (SHA-256)')
        design()
    except Exception as e:
        sys.exit('FAIL  '+type(e).__name__+': '+str(e))
