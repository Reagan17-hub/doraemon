"""ORBIT / 60 LAB Rev.C. Check independent manufacturing exports before calculation.
Python 3.10+, standard library only. No network access. Does not modify source files.
"""
import argparse, hashlib, json, re
from pathlib import Path

HERE = Path(__file__).resolve().parent
STRICT = {
    'PROBE_A':'J5.2 D69.1 R36.1', 'PROBE_B':'J5.3 D70.1 R38.1',
    'DIV_A':'R36.2 R37.1 U15.3', 'DIV_B':'R38.2 R39.1 U15.5',
    'BUF_A':'U15.1 U15.2 R40.1', 'BUF_B':'U15.6 U15.7 R41.1',
    'ADC_A':'R40.2 C47.1 U1.12', 'ADC_B':'R41.2 C48.1 U1.13',
    'VBUF':'U15.8 R45.2 C49.1 C51.1', 'LAB_PWM':'U1.19 R44.1 R42.1 R43.1',
    'SQUARE':'R42.2 J5.5 D71.1','SMOOTH':'R43.2 J5.6 C50.1 D72.1',
    'V5_SW':'U2.6 C2.1 R29.1 R30.1',
    'IS_P':'R30.2 U13.10 C43.1','IS_N':'R31.2 U13.9 C43.2',
}
SHARED = {
    'V5P':'R29.2 R31.1 U13.8', 'V3V3':'R45.1 U13.6 U1.9',
    'VBUS':'J1.A9 J1.B9 U2.1 U2.3',
    'GND':'J5.1 J5.4 U13.1 U13.2 U13.7 U15.4 R44.2 R37.2 R39.2 C47.2 C48.2 C49.2 C50.2 C51.2 D69.2 D70.2 D71.2 D72.2 U1.8 U2.2 C2.2',
    'SCL2':'U1.21 U13.5', 'SDA2':'U1.22 U13.4',
}
# Check specific part identities as well as the catalog join.
MODELS = {
    'J5': 'C124380', 'U1': 'C8734', 'U2':'C55266', 'U13':'C49851', 'U15':'C7377',
    'D69 D70 D71 D72':'C3712135', 'R29':'C364357', 'R30 R31 R45':'C22859',
    'R36 R37 R38 R39 R44':'C25803','R40 R41 R42':'C21190','R43':'C25804',
    'C43 C49 C50':'C14663','C47 C48':'C57112','C51':'C19666',
}
PARTS = {r:c for refs, c in MODELS.items() for r in refs.split()}
def need(ok, reason):
    if not ok:
        raise ValueError(reason)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def extract(net, routed, catalog):
    source=net.read_text('utf-8-sig')
    nodes={}
    pins={}
    for n, entries in re.findall(r"^\(\n([^\n]+)\n(.*?)\n\)$", source, re.M|re.S):
        n=n.strip()
        need(n and n not in nodes, 'duplicate net '+n)
        nodes[n]=[]
        for row in entries.splitlines():
            pin=row.split()[0].replace('-','.')
            need(pin not in pins, 'duplicate pin '+pin)
            nodes[n].append(pin)
            pins[pin]=n
    for n, refs in {**STRICT, **SHARED}.items():
        both=set(refs.split())
        actual=set(nodes.get(n,[]))
        need(both==actual if n in STRICT else both<=actual,
             f'{n}: missing={both-actual}, unexpected={actual-both}')
    need((len(nodes),len(pins))==(123,766), 'netlist shape')
    pads=json.loads(routed.read_text('utf-8-sig'))['layoutEvidence']['pads']
    matched=set()
    for pt in pads:
        k=pt['ref']+'.'+pt['pin']
        need(pins.get(k,'')==pt['net'], f'pad {k}')
        if pt['net']:
            matched.add(k)
    need(len(pads)==805 and matched==pins.keys(), 'pad coverage')
    cat={}
    for row in json.loads(catalog.read_text('utf-8-sig')):
        need(len(row['refs'])==row['qty'], 'quantity '+row['code'])
        for k in row['refs']:
            need(k not in cat, 'repeat '+k)
            cat[k]=row
    design={}
    for block in re.findall(r"^\[\n(.*?)\n\*\n\]$",source,re.M|re.S):
        def v(field):
            hit=re.search('^'+re.escape(field)+r'\n([^\n]*)$',block,re.M)
            return hit.group(1) if hit else ''
        ref=v('DESIGNATOR')
        need(ref not in design and ref in cat, 'catalog ref '+ref)
        prod=cat[ref]
        for tag, key in [('Supplier Part','code'), ('Manufacturer Part','mpn'),
                         ('FOOTPRINT','footprint'), ('Supplier Footprint','net_package'), ('Value','net_value')]:
            need(v(tag)==prod[key], f'{ref} {tag} mismatch')
        design[ref]=prod['code']
        if ref in PARTS:
            need(v('Supplier Part')==PARTS[ref], 'model '+ref)
            if ref[0] in 'RC':
                need(v('Tolerance')==prod['params']['精度'], 'tolerance '+ref)
                need(v('Value')==prod['params']['阻值' if ref.startswith('R') else '容值'],'value '+ref)
            if ref=='R29':
                need(v('Temperature Coefficient')=='±600ppm/℃' and v('Power(Watts)')=='250mW','R29 drift')
    need(len(design)==len(cat)==255 and len(set(design.values()))==49,'catalog total')
    need(set(design)=={p['ref'] for p in pads},'missing ref in layout')
    checked={}
    si={}
    for ref in PARTS:
        p=cat[ref]
        checked[ref]=dict(code=p['code'],mpn=p['mpn'],footprint=p['footprint'],
                          catalogPackage=p['package'],netPackage=p['net_package'],value=p['net_value'])
        if ref[0] in 'RC':
            units={'mΩ':1e-3,'kΩ':1e3,'Ω':1,'nF':1e-9,'uF':1e-6}
            value,unit=re.fullmatch(r'([\d.]+)([^\d.]+)',p['net_value']).groups()
            si[ref]=float(value)*units[unit]
            checked[ref]['tolerance']=p['params']['精度']
            need(checked[ref]['tolerance']==('±1%' if ref[0]=='R' else '±10%'),'tolerance model')
    return dict(sha256=dict(net=sha(net),routed=sha(routed),catalog=sha(catalog)),
                counts=dict(signals=len(nodes),uniquePins=len(pins),physicalPads=len(pads),
                            connectedPads=sum(bool(p['net']) for p in pads),refs=len(design),
                            codes=len(set(design.values())),exclusive=len(STRICT),shared=len(SHARED)),
                exclusive={k:sorted(nodes[k])for k in STRICT},shared={k:v.split()for k,v in SHARED.items()},
                parts=checked,si=si)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('net',type=Path)
    a.add_argument('routed',type=Path)
    a.add_argument('catalog',type=Path)
    a.add_argument('--out',type=Path,help='Write a fresh snapshot to a new file.')
    p=a.parse_args()
    data=extract(p.net,p.routed,p.catalog)
    if p.out:
        with p.out.open('x',encoding='utf-8',newline='\n')as f:
            print(json.dumps(data,ensure_ascii=False,indent=2),file=f)
    else:
        original=json.loads((HERE/'network.json').read_text('utf8'))
        need(data==original,'snapshot mismatch')
    print('PASS',data['counts'])
