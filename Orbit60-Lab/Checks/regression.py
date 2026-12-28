"""Deliberately damage in-memory copies. No file in the delivery is changed."""
import sys
sys.dont_write_bytecode=True
from copy import deepcopy
from unittest.mock import patch
from verify import load,unique,exports,parts,ROOT,require,engineering
import native_read as nr
import json
def run():
    cat=unique(load('Docs/catalog'),'code',49)
    m=load('Footprints/Land-Map')
    land=unique(m['refs'],'ref',255);lib=unique(m['items'],'code',49)
    r=load('Checks/routed')
    bom=unique(exports('BOM',10,49),'Supplier Part',49)
    pnp=unique(exports('PickAndPlace',18,255),'Designator',255)
    parts(r,cat,m,bom,pnp);engineering(r)
    proj=ROOT/'Project/Orbit60Lab'
    def raw():nr.compare(proj,r,cat,land,lib)
    raw()
    passed=[]
    def reject(name,f,reason):
        try:f()
        except ValueError as exc:
            require(reason in str(exc),name+' rejected for wrong reason: '+str(exc))
            passed.append(name);print('rejected',name,'-',str(exc)[:85]);return
        raise RuntimeError('FALSE PASS: '+name)
    for ref,field,to,why in [('U13','Rotation','0','PnP angle'),('U14','Footprint',pnp['U15']['Footprint'],'PnP part'),('J5','Layer','B','PnP part'),('J1','Pad X','0mm','PnP anchor'),('U7','Pins','11','pad count')]:
        cp=deepcopy(pnp);cp[ref][field]=to
        reject(ref+' '+field,lambda:parts(r,cat,m,bom,cp),why)
    for code,key,val,why in [('C22859','Manufacturer Part','0603WAF1000T5E','Manufacturer Part'),('C364357','Quantity','2','BOM positions')]:
        cp=deepcopy(bom);cp[code][key]=val
        reject(code+' '+key,lambda:parts(r,cat,m,cp,pnp),why)
    cp=deepcopy(r);cp['ratlines']=1
    reject('one ratline',lambda:engineering(cp),'PCB checks')
    parse=nr.parse
    def trial(name,fn,why,page=None):
        def edited(text):
            book=parse(text)
            if 'PCB' in book and not page:fn(book,next(iter(book['PCB'].values())))
            if 'SCH_PAGE' in book and page:
                q=next(iter(book['SCH_PAGE'].values()))
                if q['META']['META']['title']==page:fn(book,q)
            return book
        with patch.object(nr,'parse',edited):reject(name,raw,why)
    def size(doc,p):
        f=doc['FOOTPRINT'][cat['C5362283']['embedded']]
        next(iter(f['PAD'].values()))['defaultPad']['width']+=2
    def lost(doc,p):
        f=doc['FOOTPRINT'][cat['C2909890']['embedded']]
        f['PAD']['EXTRA']=dict(next(iter(f['PAD'].values())),num='5')
    def opened(doc,p):next(k for k in p['PAD_NET'].values() if k['padNet']=='USB_N')['padNet']='USB_P'
    def shifted(doc,p):next(iter(p['LINE'].values()))['startX']+=.1
    def moved(doc,p):next(iter(p['VIA'].values()))['centerY']+=2
    def swap(doc,p):
        dev=doc['DEVICE'][cat['C97521']['device_id']]['META']['META']
        dev['attributes']['Footprint']=cat['C7377']['embedded']
    def unpair(doc,p):
        a=nr.attrs(p);ident=next(k for k,v in a.items()if v.get('Designator')=='U15')
        field=next(v for v in p['ATTR'].values() if v['parentId']==ident and v['key']=='Unique ID')
        field['value']='other'
    trial('U7 pad enlarged',size,'Pad size')
    trial('U6 stray EP',lost,'Unexpected footprint land')
    trial('USB pad net',opened,'Native pad')
    trial('track end',shifted,'Tracks')
    trial('via movement',moved,'Vias')
    trial('U14 inherited width',swap,'C97521 Footprint')
    trial('P10 U15 schematic UID',unpair,'Schematic ID','P10')
    # End-of-record and revision edge cases found in this format.
    text='\n'.join(['{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"x"}|',
             '{"type":"LINE","ticket":2,"id":"a"}||{"net":"old"}|',
             '{"type":"LINE","ticket":3,"id":"a"}|||',
             '{"type":"LINE","ticket":4,"id":"b"}||{"net":"new"}|',
             '{"type":"LINE","ticket":3,"id":"b"}||{"net":"old"}'])
    require(nr.parse(text)['PCB']['x']['LINE']=={'b':{'net':'new'}},'Revision / deletion semantics')
    require(len(passed)==15,'Fault count')
    print('PASS',len(passed),'in-memory negative controls plus revision and tombstone checks')
if __name__=='__main__':run()
