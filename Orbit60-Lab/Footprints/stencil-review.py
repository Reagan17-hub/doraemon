"""ORBIT / 60 LAB Rev.C. Recalculate released paste apertures from the two GTP files.
Python 3.9+, standard library. Recognises only the native syntax in this release.
Run in Footprints/ with python -B stencil-review.py (read-only), or pass --csv FILE.
"""
from pathlib import Path
import argparse
import csv
import hashlib
import io
import json
from math import dist, pi
import re
from zipfile import ZipFile
from collections import Counter

def apertures(s):
    assert '%FSLAX45Y45*%' in s and '%MOMM*%' in s
    tools = {}
    points = None
    current = None
    for raw in s.splitlines():
        v = raw.strip()
        if not v or v.startswith('G04 ') or v in (
                '%FSLAX45Y45*%', '%MOMM*%', '%AMRect*21,1,$1,$2,0,0,$3*%', 'G75*', 'M02*'):
            continue
        tool = re.fullmatch(r'%ADD(\d+)(Rect|R|O),([0-9.X-]+)\*%', v)
        if tool:
            index, shape, spec = tool.groups()
            dx, dy, *rot = map(float, spec.split('X'))
            if shape == 'O':
                # A rectangle between two half circles.
                d, length = sorted((dx, dy))
                area = d * (length - d) + pi * d * d / 4
                perimeter = 2 * (length - d) + pi * d
                kind = 'Obround'
            else:
                area = dx * dy
                perimeter = 2 * (dx + dy)
                kind = 'Rect'
            tools[index] = (kind, area, perimeter)
            continue
        switch = re.fullmatch(r'G54D(\d+)\*', v)
        if switch:
            current = tools[switch[1]]
            continue
        if v == 'G36*':
            assert points is None
            points = []
            continue
        if v == 'G37*':
            assert len(points) >= 4 and points[0] == points[-1]
            sides = list(zip(points, points[1:]))
            a = sum(x * v - y * u for (x, y), (u, v) in sides)/2
            assert abs(a) > 1e-5
            cx = sum((x + u)*(x * v - y * u) for (x, y), (u, v) in sides)/(6*a)
            cy = sum((y + v)*(x * v - y * u) for (x, y), (u, v) in sides)/(6*a)
            yield (cx, cy), ('Region', abs(a), sum(dist(z, q) for z, q in sides))
            points = None
            continue
        move = re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D0([123])\*', v)
        if not move:
            raise ValueError('Unsupported Gerber instruction ' + v)
        xy = (int(move[1])/100000, int(move[2])/100000)
        if move[3] == '3':
            assert points is None and current is not None
            yield xy, current
        else:
            assert points is not None and (move[3] == '2') == (not points)
            points.append(xy)
    assert points is None

def check(folder):
    js = json.loads((folder/'Land-Map.json').read_text('utf8'))
    stencil = json.loads((folder/'stencil.json').read_text('utf8'))
    pads = [(r['ref'], i, p['pin'], (p['x'], p['y']), r['code'], 'annular' in p)
            for r in js['refs'] for i, p in enumerate(r['pads'])]
    with ZipFile(folder.parent/'Fab/Orbit60_Gerber.zip') as z:
        gtp = z.read('Gerber_TopPasteMaskLayer.GTP')
    opt = (folder/'Orbit60Lab-SMT-only.GTP').read_bytes()
    assert hashlib.sha256(gtp).hexdigest() == stencil['source']
    assert hashlib.sha256(opt).hexdigest() == stencil['optional']
    all_windows = list(apertures(gtp.decode('utf-8-sig')))
    filtered = set(apertures(opt.decode('utf-8-sig')))
    assert len(all_windows) == 771 and len(filtered) == 763 and filtered < set(all_windows)
    matched = set()
    rows = []
    for xy, ap in all_windows:
        ref, idx, pin, center, code, plated = min(pads, key=lambda q: dist(xy, q[3]))
        assert (ref, idx) not in matched and dist(xy, center) < 0.15, (ref, pin, xy, center)
        matched.add((ref, idx))
        included = (xy, ap) in filtered
        assert included != plated
        if plated:
            assert ref in ('J1', 'J4')
        kind, area, peri = ap
        row = dict(Ref=ref, Pin=pin, LCSC=code, Type='Shell' if plated else 'SMT',
                   SMT_only='yes' if included else 'no', X_mm=f'{xy[0]:.5f}', Y_mm=f'{xy[1]:.5f}',
                   Aperture=kind, Area_mm2=f'{area:.8f}', Perimeter_mm=f'{peri:.7f}',
                   T_at_AR066_um=f'{area*1000/(0.66*peri):.2f}')
        for t in (80, 100, 120, 150):
            row[f'AR_{t}um'] = f'{area*1000/(peri*t):.6f}'
        rows.append(row)
    rows.sort(key=lambda a:(float(a['AR_100um']), a['Ref'],a['Pin']))
    print(f'Drawings verified: {len(rows)} original windows including {len(rows)-len(filtered)} shell slots, {len(filtered)} SMT windows')
    for um in (80,100,120,150):
        key = f'AR_{um}um'
        bad = Counter(r['Ref'] for r in rows if float(r[key]) < .66)
        print(f'{um} um | smallest {rows[0][key]} | {sum(bad.values())} below 0.66 | {dict(bad)}')
    db = io.StringIO()
    table = csv.DictWriter(db, fieldnames=list(rows[0]), lineterminator='\r\n')
    table.writeheader()
    table.writerows(rows)
    return db.getvalue().encode('utf-8-sig')

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv', type=Path)
    parser.add_argument('--folder', type=Path, default=Path(__file__).resolve().parent)
    opt=parser.parse_args()
    csv_bytes=check(opt.folder)
    if opt.csv:
        with opt.csv.open('xb') as fp:
            fp.write(csv_bytes)
    else:
        rec=opt.folder/'Stencil-Review.csv'
        if rec.is_file():
            assert csv_bytes == rec.read_bytes(), 'Results differ from released review'
            print('CSV reproduced byte for byte.')
