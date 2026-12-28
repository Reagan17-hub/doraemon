"""Read-only inspection by default. Use --write only when rebuilding in a copy.
Run from the unpacked project with Fab, Checks, Stand and Mechanical alongside Fixture.
"""
import argparse, json, sys
from pathlib import Path
from contacts import read,digest,board
from cradle import ROOT,NAME,LEGEND
from check_solid import get_cradle,read_board,fit,plug_clearance
from margins import posts,electrical,paper

def clean(item):
    if isinstance(item,dict):return {k:clean(v)for k,v in item.items()}
    if isinstance(item,(list,tuple)):return [clean(t)for t in item]
    if isinstance(item,float):return round(float(item),7)
    return item

def inspect(pack):
    files=['Fab/Orbit60_Gerber.zip','Checks/routed.json',
        'Mechanical/CAD/Orbit60Lab-PCBA.step','Mechanical/CAD/Component-Fit.csv',
        'Mechanical/CAD/verification.json','Stand/verification.json']
    inputs={k:digest(pack/k)for k in files}
    generated={NAME+ext:digest(ROOT/(NAME+ext))for ext in ('.step','.stl')}
    print('Reading Gerber, Excellon, routed layout and flying-probe export.')
    d=board(pack)
    assert LEGEND==[(r[-1],s['net'].removeprefix('V')if r=='TP4' else s['net'])for r,s in d['spots'].items()]
    stand=read(pack/'Stand/verification.json')['clearance']
    measured=stand['rear_probe_pads']
    for ref,p in measured.items():
        q=d['spots'][ref]
        assert q['net']==p['net'] and abs(q['xy'][0]+p['x'])<.001 and abs(q['xy'][1]-p['y'])<.001
    assert len(measured)==4
    print('Checking the STL, STEP and the 255 named PCBA parts. Allow time for the STEP reader.')
    part,m=get_cradle()
    top,material,shapes,s=read_board(pack,d)
    boxes,contact=fit(part,top,material,shapes)
    assert len(boxes)==255
    clearance=posts(d,boxes)
    probes=electrical(d,boxes,top)
    windows=paper(d)
    usb=plug_clearance(part,top,boxes)
    print('Read 438 holes. Contact face and swept probe/plug clearances checked.')
    return clean(dict(project='ORBIT / 60 LAB Rev.C',title='Passive first article cradle',
        units='mm',status='Digital fit only. No physical print, assembly or electrical measurement.',
        inputs_sha256=inputs,exports_sha256=generated,source_sha256={
            'source/'+f.name:digest(f)for f in sorted((ROOT/'source').glob('*.py'))},
        model=m,board=s,nominal_fit=contact,allowances=clearance,probes=probes,
        paper=windows,plug_paths=usb,
        upright_stand_reference=dict(use_separately=True,
             rear_probe_to_stand=stand['rear_probe_to_stand_mm'],
             local_reserve={r:stand['probe_'+r+'_to_stand_mm']for r in measured})))

def main():
    if not __debug__:raise RuntimeError('Do not run this check with -O or -OO')
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--pack',type=Path,default=ROOT.parent)
    ap.add_argument('--write',action='store_true')
    opts=ap.parse_args()
    result=inspect(opts.pack.resolve())
    path=ROOT/'verification.json'
    if opts.write:
        path.write_bytes((json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode('utf8'))
        print('Saved verification.json in Fixture.')
    else:
        supplied=read(path)
        different=[k for k in result if supplied.get(k)!=result[k]]
        if different:
            raise ValueError('Compared with verification.json, changed fields: '+', '.join(different))
        print('All checks and recorded dimensions agree.')
if __name__=='__main__':main()
