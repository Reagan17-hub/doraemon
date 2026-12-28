"""Offline Rev.C DC reconstruction from Gerber, drills and routed board evidence.
Run from Power with: python -B recalculate.py --out recalc
Requires the packages in requirements.txt. No project or manufacturing file is written.
"""
from sheets import *
from loads import scenarios,validate
from copper import sha
from validation import checks,reciprocal
from surface import Grid,contour
import json,csv,sys,platform,argparse
import importlib.metadata as meta
from pathlib import Path
from collections import OrderedDict
import shapely as sh
RAILS=('V5_SW','V5P','V3V3','GND')
FINAL='dense'
W=600

def pack(x,digits=6):
    if isinstance(x,dict):return {k:pack(v,digits)for k,v in x.items()}
    if isinstance(x,(list,tuple)):return [pack(v,digits)for v in x]
    if isinstance(x,np.integer):return int(x)
    if isinstance(x,(np.floating,float)):return round(float(x),digits)
    return x
def savejson(path,data):
    path.write_bytes((json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8'))
def table(out,file,head,rows):
    with (out/(file+'.csv')).open('x',encoding='utf-8-sig',newline='')as f:
        w=csv.writer(f)
        cols=head.split();w.writerow(cols)
        for row in rows:
            require(len(row)==len(cols),file+' CSV shape')
            w.writerow([f'{x:.12g}'if isinstance(x,(float,np.floating))else x for x in row])
def fixed_board(root):
    board=Board(root,True)
    validate(board)
    return board
def draw_outline(poly):
    # Rounded mm paths for top view only; finite elements use full precision.
    path=[]
    for ring in sh.get_rings(sh.simplify(poly,.01,preserve_topology=True)):
        xy=sh.get_coordinates(ring)
        path.append('M'+' '.join(f'{x:.3f},{y:.3f}' for x,y in xy[:-1])+'Z')
    return ''.join(path)
class VectorBins:
    """Integrate the finite-element surface-current vectors over small spatial bins.
    Each element contributes its area-weighted vector to the bin of its centroid."""
    def __init__(self,mesh,t,side=17):
        f=mesh.tri;p=mesh.xy
        pos=(p[f[:,0]]+p[f[:,1]]+p[f[:,2]])/3
        ix=np.floor(pos*side/150).astype(np.int32)
        self.bin=ix[:,0]+side*ix[:,1]
        self.a=p[f[:,1]]-p[f[:,0]]
        self.b=p[f[:,2]]-p[f[:,0]]
        twice=self.a[:,0]*self.b[:,1]-self.a[:,1]*self.b[:,0]
        self.area=np.bincount(self.bin,weights=.5*twice,minlength=side*side)
        self.f=mesh.map[f];self.side=side
        self.factor=.5*t/RHO*(-1 if mesh.a.net=='GND' else 1)
    def currents(self,u):
        v=u[self.f]
        d=v[:,1]-v[:,0];e=v[:,2]-v[:,0]
        x=self.factor*(d*self.b[:,1]-e*self.a[:,1])
        y=self.factor*(e*self.a[:,0]-d*self.b[:,0])
        gx=np.bincount(self.bin,weights=x,minlength=len(self.area))
        gy=np.bincount(self.bin,weights=y,minlength=len(self.area))
        s=self.side
        return [[int(i),round(float(gx[i]/self.area[i]),5),round(float(gy[i]/self.area[i]),5)]
            for i in np.flatnonzero(self.area>.65*(150/s)**2)]
def mesh_metrics(out,board,cases):
    validation=checks()
    matrix=[];geometry=[];sensitivity=[];numbers={};perturb={}
    fields=dict(width=W,vector_size=17,layers={},overlays={})
    scan={}
    catalog={}
    balance=[]
    for n in RAILS:
        for level in LEVELS:
            print('FEM',n,level,flush=True)
            system=Network(board,n,cases[0],level)
            stats=system.parameters()
            system.connect()
            for j,case in enumerate(cases):
                row,u=system.run(case,check_gradient=(j==0 or level==FINAL))
                balance.append(row)
                matrix.append((n,level,case['case'],stats['nodes'],stats['triangles'],stats['dofs'],
                       row['max_terminal'],row['drop_uv'],row['total_nw'],row['kcl_ma'],row['balance_ma'],row['energy_error_nw']))
                if level==FINAL:
                    key=case['case'];numbers.setdefault(key,{})[n]=row
                    row['barrel_uv']={k:[float(u[system.slot[l,k]])for l in system.stack]for k in system.holes}
            if level=='fine':
                # Compare geometry and mounting sensitivity on the same fine mesh.
                for wall,mount in [(18,6),(12,6),(25,6),(18,1)]:
                    if (wall,mount)!=(18,6):system.connect(wall,mount)
                    r,v=system.run(cases[0])
                    perturb.setdefault((.3,wall,mount),{})[n]=r
                del system,u
                for contact in [.2,.4]:
                    system=Network(board,n,cases[0],level,contact=contact)
                    system.connect()
                    r,v=system.run(cases[0])
                    perturb.setdefault((contact,18,6),{})[n]=r
                    del system,v
                continue
            if level!=FINAL:
                del system,u
                gc.collect()
                continue
            for item in system.log:
                geometry.append([n,*item.values()])
            for k in system.selected:
                pt=board.points[k]
                cluster=board.links[1,k]
                catalog[k]=dict(x=pt.xy[0],y=pt.xy[1],net=n,terminal_layer=6 if pt.drill else 1,
                                top=cluster.label,holes=[v for v,t in cluster.points.items()if t.drill])
            for k in system.holes:
                pt=board.points[k]
                cluster=board.links[1,k]
                catalog.setdefault(k,{}).update(x=pt.xy[0],y=pt.xy[1],net=n,drill_mm=pt.drill[-1],
                    slot_mm=math.hypot(pt.drill[2]-pt.drill[0],pt.drill[3]-pt.drill[1]),
                    top=cluster.label,pins=[p for p in cluster.points if not p.startswith('V')],stack=list(system.stack))
            for a in board.areas[n]:
                if a.layer==1 and (a.label in system.mesh or any(k in system.selected for k in a.points)):
                    fields['overlays'][a.label]={'net':n,'path':draw_outline(a.outline)}
            if n in ('V5P','GND'):
                z,error=reciprocal(system)
                scan[n]=z
                validation['reciprocity_'+n+'_max_mohm']=error
            for l,(mesh,g)in system.plane.items():
                grid=Grid(mesh,W)
                vectors=VectorBins(mesh,board.layers[l]['thick_um'])
                layer=fields['layers'][l]=dict(net=n,valid_pixels=grid.n,
                    interpolation_error_mm=grid.linear_error,clip=contour(mesh.contour),cases={})
                identical={}
                for sc in cases:
                    # A load case with exactly identical known currents shares a field.
                    signature=tuple(sc['loads'][n].items())
                    if signature in identical:
                        layer['cases'][sc['case']]=identical[signature]
                    else:
                        u,_=system.solution(sc['loads'][n])
                        local=u[g]
                        layer['cases'][sc['case']]=dict(grid=grid.pack(local),arrows=vectors.currents(local))
                        identical[signature]=sc['case']
                del mesh,g,grid,vectors
            del system,u
            gc.collect()
    table(out,'mesh','net cluster nodes elements unknowns contacts raw_mm2 mesh_mm2 relative_area_pct',geometry)
    table(out,'convergence','net level case nodes elements dofs loaded_max_pin loaded_max_uV loss_nW kcl_mA balance_mA energy_error_nW',matrix)
    changes=[]
    for n in RAILS:
        for sc in cases:
            a,b=[r for r in matrix if r[0]==n and r[2]==sc['case']][-2:]
            changes.append(dict(net=n,case=sc['case'],terminal=b[6],delta_uv=b[7]-a[7],relative_pct=100*abs(a[7]/b[7]-1),loss_pct=100*abs(a[8]/b[8]-1)))
    validation.update(max_kcl_ma=max(x['kcl_ma']for x in balance),
        max_closure_ma=max(x['balance_ma']for x in balance),
        max_energy_residual_nw=max(x['energy_error_nw']for x in balance),
        max_gradient_residual_nw=max(x['gradient_error_nw']or 0 for x in balance),
        max_change_uv=max(abs(c['delta_uv'])for c in changes),
        max_change_pct=max(c['relative_pct']for c in changes),
        max_loss_change_pct=max(c['loss_pct']for c in changes),
        last_two_meshes=changes)
    require(validation['max_change_pct']<1 and validation['max_loss_change_pct']<1,'mesh convergence review')
    return numbers,fields,catalog,validation,scan,matrix,perturb

def metrics(rails):
    sw,plus,v3,g=[rails[k]['terminal_uv'] for k in RAILS]
    loops=[plus[f'D{i}.1']+g[f'D{i}.3']for i in range(1,61)]
    # Upstream sense taps are high impedance. Positive sign means the
    # differential trace geometry adds to the voltage at R29's contacts.
    pos=sw['R29.1']-sw['R30.1']
    neg=plus['R31.1']-plus['R29.2']
    return dict(upstream_uv=sw['R29.1'],u3_input_uv=plus['U3.1'],u3_loop_uv=plus['U3.1']+g['U3.2'],
        u14_drop_uv=v3['U14.8'],u14_loop_uv=v3['U14.8']+g['U14.4']-g['U3.2'],
        oled_loop_uv=v3['J2.2']+g['J2.1']-g['U3.2'],
        ina_bus_uv=plus['U13.8']+g['U13.7'],sense_high_uv=pos,sense_low_uv=neg,
        sense_extra_uv=pos+neg,shunt_equivalent_ma=(pos+neg)/100,
        max_led='D'+str(loops.index(max(loops))+1),max_led_loop_uv=max(loops),led_loops_uv=loops,
        total_nw=sum(a['total_nw']for a in rails.values()),
        v336_ma=rails['V5P']['via_ma']['V336'][0],v337_ma=rails['V5P']['via_ma']['V337'][0])
def scan_leds(out,scan,results,validation):
    # Shift a 3/3/2-channel peak group by one LED, clockwise, keeping total
    # DC power demand fixed. Superposition is exact under the linear assumptions.
    plus=results['idle']['V5P']['terminal_uv']
    earth=results['idle']['GND']['terminal_uv']
    Z=scan['V5P']+scan['GND']
    base=np.array([plus[f'D{i}.1']+earth[f'D{i}.3']for i in range(1,61)])
    loops=[]
    rows=[]
    for start in range(60):
        i=np.zeros(60);idx=[(start+j)%60 for j in range(3)]
        i[idx]=[60.,60.,40.]
        uv=base+Z@i
        row=dict(start=start+1,middle=idx[1]+1,last=idx[2]+1,worst=int(np.argmax(uv))+1,
            max_uv=float(max(uv)),min_uv=float(min(uv)),values=uv.tolist())
        if start in (29,56):
            full=metrics(results['south'if start==29 else 'north'])['led_loops_uv']
            err=float(np.max(abs(uv-full)))
            validation['superposition_'+str(start+1)+'_uv']=err
            require(err<1e-6,'LED sweep agreement')
        loops.append(row)
        rows.append([start+1,idx[1]+1,idx[2]+1,row['worst'],row['max_uv'],*uv])
    table(out,'ring-scan','first second third worst max_loop_uV '+' '.join(f'D{i}_uV'for i in range(1,61)),rows)
    return loops
def paths(sc,n,net,pad,first,last):
    # Signed potential differences along selected markers. These are telescoping
    # voltage observations; the 2-D current is not confined to a single wire.
    state=n[net];p=state['terminal_uv'];via=state['barrel_uv'];src=SUPPLY[net][0]
    layer=4 if net=='V5P' else 3
    stations=[(src,0.),('L1 '+first,via[first][0]),(f'L{layer} '+first,via[first][1]),
              (f'L{layer} '+last,via[last][1])]
    if last==pad:stations.append(('L6 '+last,via[last][-1]))
    else:stations.extend([('L1 '+last,via[last][0]),(pad,p[pad])])
    return dict(case=sc,net=net,load=pad,entry=first,exit=last,stations=stations)
def views(out,board,cases,numbers,fields,catalog,validation,scan,matrix,perturb):
    probes=[];loadrows=[];holeRows=[];energy=[];taprows=[];pathrows=[]
    obj={'board':board.summary(),'checks':validation,'points':catalog,'cases':{},
        'levels':LEVELS,'rho_nOhm_m':RHO,'alpha_per_K':ALPHA,'convergence':matrix,
        'platform':dict(python=platform.python_version(),packages={k:meta.version(k)for k in
           ('numpy','scipy','gerbonara','shapely','triangle','qdldl')})}
    obj['sweep']=scan_leds(out,scan,numbers,validation)
    for params,values in perturb.items():
        m=metrics(values)
        probes.append([*params,m['upstream_uv'],m['u3_input_uv'],m['u14_drop_uv'],m['max_led_loop_uv'],
           m['sense_high_uv'],m['sense_low_uv'],m['sense_extra_uv'],m['ina_bus_uv'],m['v336_ma'],m['v337_ma'],m['total_nw']])
    obj['sensitivity']=probes
    table(out,'sensitivity','contact_radius_factor barrel_um through_pin_layer U2_R29_uV R29_U3_uV U3_U14_uV worst_LED_loop_uV high_tap_uV low_tap_uV shunt_extra_uV U13_bus_diff_uV V336_mA V337_mA total_loss_nW',probes)
    for sc in cases:
        key=sc['case']
        values=numbers[key]
        m=metrics(values)
        require(abs(m['v336_ma']+m['v337_ma']-sc['v5_ma'])<1e-5,'parallel supply current')
        require(abs(values['V3V3']['via_ma']['V208'][0]-sc['v3_ma'])<1e-5,'regulator output current')
        require(abs(values['V5P']['via_ma']['V206'][0]+sc['v3_ma']+1)<1e-5,'regulator input current')
        for row in sc['detail']:loadrows.append([key,*row])
        p=[]
        for target in ['U3.1',m['max_led']+'.1','U13.8']:
            taps=catalog[target]['holes']
            require(len(taps)==1,'branch change')
            for first in ['V336','V337']:p.append(paths(key,values,'V5P',target,first,taps[0]))
        for target in ['U14.8','J2.2']:
            taps=catalog[target]['holes']
            require(len(taps)==1,'branch change')
            p.append(paths(key,values,'V3V3',target,'V208',taps[0]))
        for trace in p:
            initial=0
            for j,(station,volts) in enumerate(trace['stations']):
                pathrows.append([key,trace['net'],trace['load'],trace['entry'],trace['exit'],j,station,volts,volts-initial])
                initial=volts
            require(abs(initial-values[trace['net']]['terminal_uv'][trace['load']])<1e-6,'path endpoint')
        for n,r in values.items():
            for k,v in r['terminal_uv'].items():
                a=catalog[k]
                current=-r['supplies'][k]if k in r['supplies']else sc['loads'][n].get(k,0)
                taprows.append([key,n,k,a['terminal_layer'],a['x'],a['y'],a['top'],' '.join(a['holes']),current,v])
            for k,amps in r['via_ma'].items():
                a=catalog[k]
                for i,ma in enumerate(amps):
                    x,y=a['x'],a['y']
                    l0,l1=a['stack'][i:i+2]
                    z=board.layers[l1]['depth_um']-board.layers[l0]['depth_um']
                    u0,u1=r['barrel_uv'][k][i:i+2]
                    res=RHO*z/(18*(math.pi*(1000*a['drill_mm']-18)+2000*a['slot_mm']))
                    require(abs(abs(ma*res)-abs(u1-u0))<1e-8,'barrel equation')
                    holeRows.append([key,n,k,x,y,a['drill_mm'],a['slot_mm'],l0,l1,z,res,u0,u1,ma,ma*ma*res,
                                     a['top'],' '.join(a['pins'])])
            for layer,mw in r['layer_nw'].items():
                energy.append([key,n,layer,mw,mw/r['total_nw']*100,r['total_ma']])
        obj['cases'][key]=dict(config={k:v for k,v in sc.items()if k!='detail'},rails=values,summary=m,paths=p)
    table(out,'loads','case label net supply_terminal return_terminal demand_mA group',loadrows)
    table(out,'terminals','case net pin layer x_mm y_mm top_cluster connected_holes signed_demand_mA drop_or_rise_uV',taprows)
    table(out,'barrels','case net hole x_mm y_mm drill_mm slot_length_mm upper lower height_um R_mOhm upper_uV lower_uV current_down_mA loss_nW top_cluster top_pins',holeRows)
    table(out,'loss','case net location loss_nW net_loss_percent rail_current_mA',energy)
    table(out,'paths','case net load entry exit order marker potential_uV step_uV',pathrows)
    obj['checks']['display_grid']=dict(side=W,max_error_mm=max(d['interpolation_error_mm']for d in fields['layers'].values()),valid_pixels={k:d['valid_pixels']for k,d in fields['layers'].items()})
    savejson(out/'results.json',obj)
    savejson(out/'validation.json',validation)
    return obj

def embed(template,out,obj,fields):
    # Copy the user-facing code from the delivered offline page; change data only.
    def payload(x):
        return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    html=template.read_text('utf8')
    reduced=pack(obj,6)
    reduced['checks']=obj['checks']
    for marker,body in [('analysis',reduced),('fields',fields)]:
        token='<script type="application/json" id="'+marker+'">'
        left,sep,tail=html.partition(token)
        require(sep and '</script>' in tail,'missing local page template')
        html=left+sep+payload(body)+'</script>'+tail.split('</script>',1)[1]
    (out/'index.html').write_bytes(html.encode('utf8'))

def main():
    here=Path(__file__).resolve().parent
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=here.parent,help='Rev.C package root, containing Checks, Docs, Fab, Firmware, Schematic')
    p.add_argument('--out',type=Path,default=Path('recalc'),help='New output directory; existing directories are not overwritten')
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    board=fixed_board(args.root)
    cases=scenarios()
    res=mesh_metrics(args.out,board,cases)
    obj=views(args.out,board,cases,*res)
    if (here/'index.html').is_file():embed(here/'index.html',args.out,obj,res[1])
    print('PASS: four nets, seven cases, 60 LED groups, mesh and electrical checks.')
    print('Output:',args.out.resolve())
if __name__=='__main__':main()
