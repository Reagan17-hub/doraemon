"""Recalculate Rev.C analysis. Run offline with Python 3.10+, numpy, scipy and Node.js.
Source snapshots are only read. --out must point to a new directory.
"""
from pathlib import Path
import argparse,csv,json,hashlib,itertools,math,subprocess,sys
import numpy as np
from scipy.linalg import expm
from topology import extract,need,sha
ROOT=Path(__file__).resolve().parent
read=lambda f:json.loads(f.read_text('utf-8'))
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--out',type=Path,default=Path('recalc'))
p.add_argument('--net',type=Path,default=ROOT.parent/'Schematic'/'Orbit60_NET.net')
p.add_argument('--board',type=Path,default=ROOT.parent/'Checks'/'routed.json')
p.add_argument('--catalog',type=Path,default=ROOT.parent/'Docs'/'catalog.json')
p.add_argument('--firmware',type=Path,default=ROOT.parent/'Firmware')
args=p.parse_args()
network=extract(args.net,args.board,args.catalog)
need(network==read(ROOT/'network.json'),'netlist snapshot mismatch')
n=network['si']
fw=args.firmware
expect={
  'board.c':['RCC_CFGR=(10u<<18)|(4u<<8)|(1u<<14);','ADC_SMPR2=7u|(6u<<6)|(6u<<9);',
             'ADC_SQR3=2u|(3u<<5);','(clock+65535u*hz-1u)/(65535u*hz)',
             '(clock+div*hz/2u)/(div*hz)','(period*duty+50u)/100u;','1000000u/rate-1u;'],
  'lab.c':['{0,0x43,0x23}','s->trigger_at+100u','raw*6600u+2047u)/4095u','(5u*r+2u)/4u',
           'dt<=500','area/7200','(v+(v<0?-20000:20000))/40000','rate==100||rate==500||rate==2000||rate==10000']
}
firmware={}
for name,lines in expect.items():
    file=fw/'src'/name
    firmware[name]=sha(file)
    body=''.join(file.read_text('utf8').split())
    for spec in lines:
        need(spec in body,'firmware review required: '+spec)
firmware['orbit-lab.bin']=sha(fw/'release'/'orbit-lab.bin')
def savecsv(file,heads,rows):
    with (args.out/file).open('x',encoding='ascii',newline='')as f:
        w=csv.writer(f)
        w.writerow(heads.split())
        for row in rows:
            w.writerow([f'{x:.12g}' if isinstance(x,(float,np.floating)) else x for x in row])
def js(samples):
    # Directly run the identical pure functions embedded in index.html.
    driver="""const M=require('./model.js')(require('./network.json'));
    const input=JSON.parse(require('fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(input.map((p,i)=>{
      const w=M.wave(p);
      return {w,dc:M.dc(p),meter:M.meter(p),csv:i?null:M.csv(w),extra:i?null:M.csv(w,true)};
    })));"""
    r=subprocess.run(['node','-e',driver],cwd=ROOT,input=json.dumps(samples),
                     text=True,encoding='utf8',capture_output=True,check=True)
    return json.loads(r.stdout)
def close(x,y,key,eps=1e-8):
    need(abs(x-y)<eps,f'{key}: got {x} expected {y}')
def iround(x):return math.floor(x+.5)
def timing(a):
    f=a['core']*10**6
    div=math.ceil(f/(a['hz']*65535))
    counts=(f+(div*a['hz'])//2)//(div*a['hz'])
    comp=(counts*a['duty']+50)//100
    period=counts*div/a['core']
    return period,comp*div/a['core'],84/(12 if a['core']==48 else 4)
def circuit(a):
    t,on,skew=timing(a)
    e=a['mismatch']/100
    fa=(1+a['rdev']/100)
    fc=(1+a['cdev']/100)
    ra,rb=n['R36']*(1+e)+n['R37']*(1-e), n['R38']*(1-e)+n['R39']*(1+e)
    ka,kb=n['R37']*(1-e)/ra,n['R39']*(1+e)/rb
    probe=0 if a['probe']==0 else 1/(a['probe']*1e6)
    ga,gb=1/ra+probe,1/rb+probe
    ga0,gb0=1/(fa*n['R42']),1/(fa*n['R43'])
    # Nodal state [ADC_A, SMOOTH, ADC_B]. dV/dt=A V + b * V(PB1).
    # Time basis is seconds; high/low transitions are matrix exponentials.
    ta,tb=fa*fc*n['R40']*n['C47'],fa*fc*n['R41']*n['C48']
    cf=n['C50']*fc
    A=np.array([[-1/ta,0,0],[0,-(gb+gb0)/cf,0],[0,kb/tb,-1/tb]])
    b=np.array([ka*ga0/(ga+ga0)/ta,gb0/cf,0])*a['high']
    hi=np.linalg.solve(-A,b)
    def E(u):return expm(A*(u*1e-6))
    H,L=E(on),E(t-on)
    v0=np.linalg.solve(np.eye(3)-L@H,L@(np.eye(3)-H)@hi)
    v1=hi+H@(v0-hi)
    def state(u):
        x=(u+t*a['phase']/100)%t
        return hi+E(x)@(v0-hi) if x<on else E(x-on)@v1
    return state,skew,[(ka,ga),(kb,gb)]
def analog(w,dc):
    a=w['p']
    state,skew,channels=circuit(a)
    close(skew,w['t']['skew'],'ADC skew')
    error=[]
    for row in w['samples']:
        x=row['i']*1e6/a['rate']
        v,u=state(x),state(x+skew)
        close(x,row['x'],'TIM4 A')
        close(x+skew,row['y'],'TIM4 B')
        for k,d in [('av',v[0]),('bv',u[2]),('bSync',v[2]),('filt',u[1])]:
            error.append(abs(row[k]-d))
            close(row[k],d,'matrix '+k,5e-10)
        for code,d in [('a',v[0]),('b',u[2])]:
            raw=iround(4095*d/a['ref'])
            close(row['r'+code],raw,'sample code')
            close(row['m'+code],(raw*6600+2047)//4095,'firmware mV')
    for d,(k,g) in zip(dc,channels):
        j=a['source']/(1+a['rs']*g)
        close(d['v'],j,'DC nodal')
        close(d['pin'],max(0,j*k+a['offset']/1000),'follower')
        close(d['code'],iround(d['pin']*4095/a['ref']),'DC raw')
        close(d['cal'],500+4000*(d['code']-d['r0'])/(d['r1']-d['r0']),'two point')
    return max(error)
def pulse(p,q):
    # Integrate the source by splitting time at each actual transition.
    # Propagate shunt capacitor state through a warm-up cycle, then each window.
    tau=(n['R30']+n['R31'])*n['C43']*1e6*(1+p['rdev']/100)*(1+p['cdev']/100)
    hi=p['ma']
    rs=n['R29']*(1+p['trim']/100)*(1+p['tc']*1e-6*(p['temp']-25))
    def bus(i):return p['vin']-(rs+p['switchR']*.001)*i*.001
    def level(u):return hi*(1 if (u-1000*p['delay'])%100000<1000*p['span'] else .25)
    edges=[1000*(p['delay']+t+100*k)for k in range(-3,2)for t in (0,p['span'])]
    def solve(a,b,prev):
        cuts=[a]+sorted(set(t for t in edges if a<t<b))+[b]
        charge=volt=0
        for i,j in zip(cuts,cuts[1:]):
            value,dt=level((i+j)/2),j-i
            nxt=value+(prev-value)*math.exp(-dt/tau)
            charge+=dt*value+tau*(prev-nxt)
            volt+=bus(value)*dt
            prev=nxt
        return prev,charge/(b-a),volt/(b-a)
    prev=solve(-100000,0,0)[0]
    ramps=[]
    for j in range(8):
        prev,cur,v=solve(j*1100,(j+1)*1100,prev)
        ramps.append(v if j%2 else cur)
    for j,r in enumerate(q['windows']):
        close(r['ia'],ramps[2*j],'I window',2e-8)
        close(r['v'],ramps[2*j+1],'V window')
    gain=1+p['gain']/100
    u=sum(ramps[1::2])/4
    i=sum(ramps[::2])/4
    busCode=iround((1000*u*gain+p['bos'])/1.25)
    iCode=iround((i*rs*1000*gain+p['vos'])/2.5)
    close(q['bus'],busCode,'bus register')
    close(q['raw'],iCode,'shunt register')
    mv=(busCode*5+2)//4
    close(q['mw'],math.trunc((mv*iCode+(20000 if iCode>=0 else -20000))/40000),'signed power')
    close(q['real'],sum(dt*current*bus(current) for dt,current in [(p['span']/100,hi),(1-p['span']/100,hi/4)]),'pulse mean')
    close(q['energy'],q['mw']*1000,'energy uWh')
    close(q['loss'],hi*hi*rs/1000,'R29 dissipation')
def supplementary():
    # Separate sensitivity study. The ADC switch and S/H use ST table 47
    # upper values. The initial S/H value is hypothetical, not guaranteed.
    cap=[]
    for adc,rsign,csign,old in itertools.product([12,4],[-1,0,1],[-1,0,1],[0,2.5]):
        rs=n['R40']*(1+.01*rsign)
        c=n['C47']*(1+.1*csign)
        rq,cq=1e3,8e-12
        now=2.5-old
        d=np.array([[-(1/rs+1/rq)/c,1/rq/c],[1/rq/cq,-1/rq/cq]])
        scale=71.5/adc
        initial=np.array([0.,old-now])
        wire,sample=expm(d*scale*1e-6)@initial
        err=sample*1000
        cap.append([adc,rsign,csign,old,now,scale,wire*1000,err,err*2,err*4095/3300])
    savecsv('ADC-switch.csv','adc_MHz R40_pct C47_pct initial_hold_V settled_pin_V acquire_us pin_delta_mV sample_delta_mV input_referred_mV delta_LSB',cap)
    freq=[]
    for probe,rdev,cdev in itertools.product([0,1,10],[-1,0,1],[-10,0,10]):
        rp=0 if probe==0 else 1/(1e6*probe)
        rin=1/(1/(n['R36']+n['R37'])+rp)
        r,c=1+rdev/100,1+cdev/100
        a=n['R40']*n['C47']*r*c
        f=n['C50']*c/(1/(n['R43']*r)+1/rin)
        for hz in [1,50,100,125,167.113,250,500,1000,2000,5000,9750,10000,15915.494,20000]:
            w=2j*math.pi*hz
            A=1/(1+a*w)
            B=A/(1+f*w)
            db=lambda u:20*math.log10(abs(u))
            ang=lambda u:math.degrees(math.atan2(u.imag,u.real))
            freq.append([probe,rdev,cdev,hz,a*1e6,f*1e6,db(A),ang(A),db(B),ang(B),
                         abs(A)*rin/(rin+n['R42']*r)*.5,abs(B)*rin/(rin+n['R43']*r)*.5])
    savecsv('AC-response.csv','probe_Mohm_zero_none RC_R_pct RC_C_pct freq_Hz tauA_us tauF_us A_rel_dB A_deg B_rel_dB B_deg pinA_per_PB1 pinB_per_PB1',freq)
    return dict(switch_sensitivity_rows=len(cap),frequency_response_rows=len(freq))
def run():
    cases=[{},dict(hz=9750),dict(hz=10000,phase=23),dict(hz=2200,duty=50,core=8,phase=1),
           dict(span=5,delay=35),dict(span=5,delay=0),
           dict(trim=1,tc=600,temp=65,gain=.1,vos=10,bos=7.5),
           dict(hz=20000,core=8,duty=1,ma=0,vos=-10,span=.1),
           dict(hz=1,duty=100),dict(hz=1,duty=0),dict(hz=20000,duty=99),
           dict(hz=1,duty=1,phase=99.9,source=0,rs=0,offset=-4.5),
           dict(hz=81,duty=33,phase=85.9,span=4.9,delay=96.3)]
    for j,(core,rate,dev,load)in enumerate(itertools.product([8,48],[100,500,2000,10000],[-1,1],[0,1,10])):
        cases.append(dict(core=core,rate=rate,mismatch=dev,probe=load,phase=(j*113%1000)/10,
         duty=j*11%99+1,hz=(j*787)%19999+1,rdev=dev,cdev=10*dev,high=3.3+.3*dev,ref=3.3-.3*dev,
         source=5,rs=100000 if load==1 else 0,offset=4.5*dev,vin=5+.25*dev,switchR=110+25*dev,
         ma=372,trim=dev,tc=600*dev,temp=65,gain=.1*dev,vos=10*dev,bos=7.5*dev,
         span=(j*23%217+1)/10,delay=(j*127%1000)/10))
    rows=js(cases)
    waveRows=[];powerRows=[];errs=[]
    for j,row in enumerate(rows):
        w,q=row['w'],row['meter']
        a=w['p'];h=w['h'];t=w['t']
        errs.append(analog(w,row['dc']))
        pulse(a,q)
        waveRows.append([j,a['core'],a['rate'],a['hz'],a['duty'],a['phase'],a['high'],a['ref'],a['probe'],
            a['mismatch'],a['rdev'],a['cdev'],t['hz'],t['actual'],int(t['live']),t['beat']if t['live']else '',
            h['aTau'],h['bTau'],h['fTau'],t['skew'],w['pp'],w['maxLate'],errs[-1]])
        powerRows.append([j,a['vin'],a['switchR'],a['ma'],a['span'],a['delay'],a['trim'],a['temp'],a['tc'],
            a['gain'],a['vos'],a['bos'],a['rdev'],a['cdev'],q['tau'],q['drop'],q['loss'],q['v5p'],q['mean'],
            q['measured'],q['raw'],q['bus'],q['real'],q['mw'],q['err']])
    dcRows=[]
    # Independently vary both divider legs, reference, op amp offset and a 5-LSB
    # ADC sensitivity allowance. Reuse the same sign of ADC perturbation for all
    # points only for raw illustration. Calibration performance is not inferred.
    for vs,rs in [(0,0),(.5,0),(2.5,0),(3.3,10000),(4.5,0),(5,0),(5,100000)]:
        for arm1,arm2,ref,vos,adcErr in itertools.product([-1,1],[-1,1],[3.267,3.333],[-4.5,4.5],[-5,5]):
            h=n['R36']*(1+.01*arm1);l=n['R37']*(1+.01*arm2)
            v=vs*(h+l)/(rs+h+l)
            pin=max(v*l/(h+l)+.001*vos,0)
            code=max(0,min(4095,iround(4095*pin/ref)+adcErr))
            display=(code*6600+2047)//4095
            dcRows.append([vs,rs,arm1,arm2,ref,vos,adcErr,v,pin,code,display,display-v*1000,display-vs*1000])
    args.out.mkdir(parents=True,exist_ok=False)
    savecsv('WaveSweep.csv','case core_MHz group_Hz request_Hz request_pct phase_pct PB1_V ref_V probe_Mohm_zero_none mismatch_pct RC_R_pct RC_C_pct timer_Hz timer_pct toggles folded_Hz tauA_us tauB_us tauF_us skew_us filt_Vpp max_skew_mV matrix_delta_V',waveRows)
    savecsv('PowerSweep.csv','case J1_V U2_mohm peak_mA high_ms delay_ms R29_pct R29_degC R29_ppmK gain_pct shunt_offset_uV bus_offset_mV RC_R_pct RC_C_pct tau_us peak_drop_mV loss_mW peak_V5P_V avg_mA display_mA shunt_code bus_code model_mW firmware_mW error_mW',powerRows)
    savecsv('DC-screen.csv','Vs_V Rs_ohm R36_pct R37_pct ref_V vos_mV ADC_LSB J5_V pin_V code display_mV chain_error_mV source_error_mV',dcRows)
    for k,f in [('csv','ORBIT-synthetic-wave.csv'),('extra','ORBIT-synthetic-detail.csv')]:
        (args.out/f).write_bytes(rows[0][k].encode('ascii'))
    record=dict(**supplementary(),status='PASS',method='simulated only; no hardware measurements',
        topology=network['counts'],firmware_sha256=firmware,constants_checked=sum(map(len,expect.values())),
        wave_cases=len(rows),adc_pairs=len(rows)*128,matrix_max_delta_V=max(errs),
        signed_power_cases=len(rows),converted_windows=len(rows)*8,dc_sensitivity_cases=len(dcRows),
        model_sha256=sha(ROOT/'model.js'),network_sha256=sha(ROOT/'network.json'))
    (args.out/'numerical.json').write_bytes((json.dumps(record,indent=2)+'\n').encode('utf-8'))
    print('PASS',len(rows),'scenarios, max voltage difference',max(errs),'V')
if __name__=='__main__':run()
