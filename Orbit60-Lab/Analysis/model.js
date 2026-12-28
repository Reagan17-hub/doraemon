/* ORBIT / 60 LAB • Rev.C • deterministic educational model. V, Ω, µs, mA, mW.
   Each solve is stateless. network.si comes from topology.py, in SI units.
   Browser and Node use exactly the same functions. No DOM, serial, network or timers. */
function makeOrbit(network){
  "use strict";
  const N=Object.freeze({...network.si});
  const {floor,ceil,round,exp,expm1,min,max,abs,PI,trunc}=Math;
  const clip=(x,a,b)=>max(a,min(b,x));
  const phase=(t,T)=>{const u=t-T*floor(t/T);return u>=T-1e-9||u<1e-9?0:u;};
  const divider=(a,b)=>b/(a+b);
  const parallel=(a,b)=>a*b/(a+b);
  const load=(r,M)=> M>0?parallel(r,M*1e6):r;
  const defaults=Object.freeze({
    hz:250,duty:40,rate:10000,phase:0.7,core:48,probe:0,high:3.3,ref:3.3,
    mismatch:0,rdev:0,cdev:0,source:3.3,rs:10000,offset:0,
    vin:5,switchR:135,ma:372,trim:0,tc:0,temp:25,gain:0,vos:0,bos:0,
    span:100,delay:15
  });
  function adc(v,ref){return clip(round(4095*v/ref),0,4095);}
  function volts(code){return floor((code*6600+2047)/4095);}
  function timer(p){
    const clock=p.core*1e6,div=ceil(clock/(65535*p.hz));
    const n=floor((clock+floor(div*p.hz/2))/(div*p.hz));
    const cc=floor((n*p.duty+50)/100),T=n*div/p.core,ton=cc*div/p.core;
    const hz=1e6/T,beat=abs(hz-round(hz/p.rate)*p.rate);
    const skew=84/(p.core===48?12:4);
    return {n,div,cc,hz,T,ton,actual:100*cc/n,beat,skew,step:1e6/p.rate,t0:p.phase*T/100,live:cc>0&&cc<n};
  }
  // Unit-height pulse train through one real pole. Integral of output over [0,t)
  // follows from tau*dV/dt + V = excitation. Works across the period boundary.
  function filter(T,ton,tau){
    const top=-expm1(-ton/tau)/(-expm1(-T/tau)),bottom=top*exp(-(T-ton)/tau);
    function at(t){const x=phase(t,T);return x<ton?
      bottom-(1-bottom)*expm1(-x/tau):top*exp(-(x-ton)/tau);}
    function integral(t){
      const k=floor(t/T),x=t-k*T;
      return k*ton+min(x,ton)-tau*(at(t)-bottom);
    }
    return {top,bottom,at,integral,tau};
  }
  function passive(p){
    const e=p.mismatch*.01,r=1+p.rdev*.01,c=1+p.cdev*.01;
    // Test opposite error signs on the two channels. rdev excludes dividers.
    const au=N.R36*(1+e),al=N.R37*(1-e),bu=N.R38*(1-e),bl=N.R39*(1+e);
    const aZ=load(au+al,p.probe),bZ=load(bu+bl,p.probe),ka=divider(au,al),kb=divider(bu,bl);
    const oa=N.R42*r,ob=N.R43*r;
    const aPeak=p.high*divider(oa,aZ),bPeak=p.high*divider(ob,bZ);
    const aTau=N.R40*r*N.C47*c*1e6,bTau=N.R41*r*N.C48*c*1e6,fTau=parallel(ob,bZ)*N.C50*c*1e6;
    const iRise=1000*(p.high/(N.R44*r)+p.high/(oa+aZ)+p.high/ob);
    const vTau=N.R45*r*(N.C49+N.C51)*c*1e6;
    return {aZ,bZ,ka,kb,oa,ob,aPeak,bPeak,aTau,bTau,fTau,iRise,vTau};
  }
  function wave(input={}){
    const p={...defaults,...input},t=timer(p),h=passive(p);
    const a=filter(t.T,t.ton,h.aTau),b=filter(t.T,t.ton,h.bTau),f=filter(t.T,t.ton,h.fTau);
    const ac=x=>h.aPeak*h.ka*a.at(x+t.t0);
    const bc=x=>h.bPeak*h.kb*(h.fTau*f.at(x+t.t0)-h.bTau*b.at(x+t.t0))/(h.fTau-h.bTau);
    const out=x=>phase(x+t.t0,t.T)<t.ton?h.aPeak:0;
    const filt=x=>h.bPeak*f.at(x+t.t0);
    const samples=Array.from({length:128},(_,i)=>{
      const x=i*t.step,y=x+t.skew;
      const av=ac(x),bv=bc(y),ra=adc(av,p.ref),rb=adc(bv,p.ref);
      return {i,x,y,av,bv,ra,rb,ma:volts(ra),mb:volts(rb),out:out(x),filt:filt(y),
              bSync:bc(x),late:1000*(bv-bc(x))/h.kb,stale:volts(rb)-volts(adc(bc(x),p.ref))};
    });
    const maxLate=max(...samples.map(s=>abs(s.late)));
    // Largest deviation from settled high/low would occur at switching. Report
    // instead the peak-to-peak of the loaded FILT header, before U15 and ADC.
    return {p,t,h,filt,out,ac,bc,samples,maxLate,bMin:h.bPeak*f.bottom,bMax:h.bPeak*f.top,
      bAvg:h.bPeak*t.ton/t.T,pp:h.bPeak*(f.top-f.bottom),a90:h.aTau*Math.log(9),
      f90:h.fTau*Math.log(9),poles:[h.aTau,h.bTau,h.fTau].map(v=>1e6/(2*PI*v))};
  }
  function dc(input={}){
    const p={...defaults,...input},h=passive(p);
    return [['A',h.ka,h.aZ],['B',h.kb,h.bZ]].map(([id,k,z])=>{
      const v=p.source*divider(p.rs,z),pin=u=>clip(k*u+p.offset/1000,0,p.ref);
      const raw=u=>adc(pin(u),p.ref);
      const code=raw(v),mv=volts(code),r0=raw(.5),r1=raw(4.5);
      return {id,k,z,v,pin:pin(v),code,mv,r0,r1,cal:calibrate(code,r0,r1),
        loading:(v-p.source)*1000,chain:mv-v*1000,total:mv-p.source*1000,
        lsb:p.ref*1000/(4095*k),rail:k*v+p.offset/1000<=0,extrap:v<.5||v>4.5};
    });
  }
  function calibrate(raw,r0,r1){
    if(![raw,r0,r1].every(n=>Number.isInteger(n)&&n>=0&&n<=4095)||r1<=r0)return NaN;
    return 500+(raw-r0)*4000/(r1-r0);
  }
  function meter(input={}){
    const p={...defaults,...input},r=N.R29*(1+p.trim/100)*(1+p.tc*1e-6*(p.temp-25));
    const tau=(N.R30+N.R31)*(1+p.rdev/100)*N.C43*(1+p.cdev/100)*1e6;
    // A square load with high level p.ma and a 0.25*p.ma pedestal every 100 ms.
    // p.ma means TOTAL current during the pulse, not additional current.
    const period=100000,ton=p.span*1000,base=.25*p.ma,delta=p.ma-base;
    const train=filter(period,ton,tau);
    const v=i=>p.vin-i*(p.switchR/1000+r)/1000;
    const loss=i=>i*i*r/1000;
    const power=i=>v(i)*i;
    const real=(power(p.ma)*p.span+power(base)*(100-p.span))/100;
    const windows=[];
    function charge(t){
      const k=floor(t/period),x=t-k*period;
      return k*ton+min(x,ton);
    }
    for(let j=0;j<4;++j){
      const start=j*2200-p.delay*1000;
      const ia=base+delta*(train.integral(start+1100)-train.integral(start))/1100;
      const ib=base+delta*(charge(start+2200)-charge(start+1100))/1100;
      windows.push({j,ia,v:v(ib)});
    }
    const ia=windows.reduce((a,b)=>a+b.ia/4,0),ub=windows.reduce((a,b)=>a+b.v/4,0);
    const gain=1+p.gain/100,raw=round((ia*r*1000*gain+p.vos)/2.5),bus=round((ub*1000*gain+p.bos)/1.25);
    const sat=raw<=-32768||raw>=32767||bus>28800||bus<0;
    const mv=floor((5*bus+2)/4),product=mv*raw;
    const mw=sat?NaN:trunc((product+(product<0?-20000:20000))/40000);
    return {r,tau,windows,ia,ub,raw,bus,sat,mv,mw,measured:raw*.025,v5p:v(p.ma),
      v5sw:p.vin-p.ma*p.switchR/1e6,drop:r*p.ma,loss:loss(p.ma),base,real,peak:power(p.ma),
      err:mw-real,energy:mw*1000,realEnergy:real*1000,mean:base+delta*p.span/100};
  }
  const csvHead='sample,t_us,a_raw,b_raw,a_mv,b_mv';
  function csv(w,detail=false){
    const extra=',b_t_us,out_a_V,filt_b_V,adc_a_V,adc_b_V,adc_b_if_sync_V,skew_referred_mV,skew_display_mV';
    const rows=w.samples.map(s=>{
      const x=[s.i,s.x,s.ra,s.rb,s.ma,s.mb];
      if(detail)x.push(...[s.y,s.out,s.filt,s.av,s.bv,s.bSync,s.late,s.stale].map(v=>+v.toFixed(9)));
      return x.join(',');
    });
    return [csvHead+(detail?extra:''),...rows,''].join('\r\n');
  }
  return {defaults,wave,dc,calibrate,meter,csv,passive,filter};
}
if(typeof module!=='undefined'&&module.exports)module.exports=makeOrbit;
