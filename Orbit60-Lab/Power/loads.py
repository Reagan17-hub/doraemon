"""Rev.C DC stress scenarios. mA allocated to physical terminals; reserve currents
are explicit location hypotheses and do not imply the draw of a specific IC."""
from collections import defaultdict
from copper import require

SUPPLY={'V5P':('R29.2',),'V3V3':('U3.5',),'GND':('J1.A12','J1.B12'),'V5_SW':('U2.6',)}
TAPS={'V5P':('R31.1','U13.8'),'V3V3':(),'GND':('U3.2','U13.7'),'V5_SW':('R30.1',)}
# (group, label, positive pin, equivalent return pin, mA, reserve)
rows=[]
def add(group,label,a,g,ma,reserve=False):
    rows.append((group,label,a,g,ma,reserve))
for pin,g,ma in [(9,8,3),(24,23,14),(36,35,14),(48,47,14)]:
    add('mcu','MCU 分摊','U1.'+str(pin),'U1.'+str(g),ma)
add('rtc','时钟','U4.2','U4.13',1)
add('display','外接屏','J2.2','J2.1',40)
add('misc','I²C1 SDA','R11.2','U1.47',.70)
add('misc','I²C1 SCL','R12.2','U1.47',.70)
for j in range(3):add('misc','按键 '+str(j+1),f'R{16+j}.2',f'SW{1+j}.3',.33)
add('misc','光敏分压','R19.1','R13.2',.30)
add('misc','按键与分压预留','U1.36','U1.35',3.31,True)
add('sensors','温湿度','U6.3','U6.4',.50)
add('sensors','气压 VDD','U7.10','U7.8',.20)
add('sensors','气压 VDDIO','U7.1','U7.3',.06)
add('sensors','加速度 VDD','U8.14','U8.12',.40)
add('sensors','加速度 VDDIO','U8.1','U8.5',.10)
add('sensors','EEPROM','U9.8','U9.4',3)
add('sensors','红外供电支路','R22.1','U10.2',1)
add('sensors','I²C2 SDA','R20.2','U1.23',1.67)
add('sensors','I²C2 SCL','R21.2','U1.23',1.67)
add('sensors','串口上拉 TX','R25.2','U1.47',.33)
add('sensors','串口上拉 RX','R26.2','U12.2',.33)
add('sensors','串口 A 侧','U12.3','U12.2',.34)
for a,g,ma in [('U6.3','U6.4',1.4),('U9.8','U9.4',4),('U8.14','U8.12',1),('U7.10','U7.8',1),('U12.3','U12.2',3)]:
    add('sensors','传感与串口动态预留',a,g,ma,True)
add('lab','SPI NOR','U14.8','U14.4',25)
add('lab','电流计','U13.6','U13.7',.5)
add('lab','运放供电支路','R45.1','U15.4',.5)
add('lab','SPI 动态预留','U1.24','U1.23',5,True)
add('lab','PWM 动态预留','U1.48','U1.47',5,True)
add('sound','蜂鸣器及开关','BZ1.1','Q1.2',40)
# A stable clock-face pattern with a valid RTC, full brightness. Indices in the
# firmware are 0-based. Return positions and channels in D1..D60 order.
def clock(h=10,m=8,s=34):
    values=[[0,0,0]for _ in range(60)]
    for idx,clr in [(0,[0,0,3]),(30,[0,0,3]),((h%12)*5+m//12,[38,14,0]),
                    (m,[0,25,36]),(s,[34,0,0]),(s-1,[9,0,0])]:
        values[idx]=[max(a,b)for a,b in zip(values[idx],clr)]
    return {j+1:[x for x in rgb if x]for j,rgb in enumerate(values)if sum(rgb)}

def scenario(case,channels=None,buzzer=False,avg=False,reserve=True):
    channels=channels or {}
    count=sum(map(len,channels.values()));total=sum(map(sum,channels.values()))
    require(count<=(6 if buzzer else 8) and all(1<=i<=60 and len(a)<=3 and
           (len(a)!=3 or len(set(a))>1) and all(0<x<=40 for x in a)for i,a in channels.items()),'activity limit')
    demand={n:defaultdict(float)for n in SUPPLY}
    info=[]
    def addload(net,plus,minus,current,label,kind):
        demand[net][plus]+=current
        demand['GND'][minus]+=current
        info.append((label,net,plus,minus,current,kind))
    for group,label,a,g,ma,extra in rows:
        if group=='sound' and not buzzer:ma=0
        if extra and not reserve:ma=0
        addload('V3V3',a,g,ma,label,'reserve' if extra else group)
    v3=sum(demand['V3V3'].values())
    require(abs(v3-(148+40*int(buzzer)-23.71*int(not reserve)))<1e-7,'3.3 V allocation')
    addload('V5P','U5.5','U5.3',3,'逻辑缓冲','logic')
    addload('V5P','U3.1','U3.2',1,'稳压器自耗','regulator')
    # The regulator passes the load through. The loads already have ground
    # return pins on their own rows. Do not add their ground currents twice.
    demand['V5P']['U3.1']+=v3
    info.append(('3.3 V 下游合计','V5P','U3.1','@V3V3',v3,'pass-through'))
    for j in range(1,61):
        vals=channels.get(j,[])
        i=1+20*(sum(vals)/255 if avg else len(vals))
        addload('V5P',f'D{j}.1',f'D{j}.3',i,f'D{j}','pixels')
    i5=sum(demand['V5P'].values())
    demand['V5_SW']['R29.1']=i5
    require(abs(sum(demand['GND'].values())-i5)<1e-9 and i5<372.00001,'budget')
    return dict(case=case,loads={k:dict(v)for k,v in demand.items()},detail=info,
        v3_ma=v3,v5_ma=i5,buzzer=buzzer,channels=channels,count=count,total=total,
        avg=avg,reserve=reserve)
def scenarios():
    middle={30:[38,21,9],31:[35,23,12],32:[24,18]}
    close={57:[38,21,9],58:[35,23,12],59:[24,18]}
    chime={30:[38,21,9],31:[35,23,12]}
    return [scenario('clock',clock()),scenario('mean',clock(),avg=True),
            scenario('south',middle),scenario('north',close),
            scenario('chime',chime,buzzer=True),scenario('idle'),
            scenario('trim',clock(),reserve=False)]
def validate(board):
    budget=(board.root/'Docs/budget.md').read_text('utf8')
    for phrase in ['148 / 188 mA','152 / 192 mA','220 mA','180 mA','372 mA','25 mA','20 mA','36 mA']:
        require(phrase in budget,'recheck budget '+phrase)
    for j in range(1,61):
        require(board.points[f'D{j}.4'].net==f'LED{j-1:02d}' and
                board.points[f'D{j}.2'].net==(f'LED{j:02d}' if j<60 else ''),'LED order')
    for sc in scenarios():
        for n,loads in sc['loads'].items():
            for k in [*loads,*SUPPLY[n],*TAPS[n]]:
                require(board.points[k].net==n,'load net '+k)
    expected={'R29.2':{'V336','V337'},'U3.1':{'V206'},'U3.5':{'V208'},
              'U13.8':{'V338'},'J2.2':{'J2.2'},'U14.8':{'V360'},'BZ1.1':{'V251','BZ1.1'}}
    for key,holes in expected.items():
        require({v for v,point in board.links[1,key].points.items()if point.drill}==holes,'recheck terminal path '+key)
    require(board.links[1,'R29.2'] is board.links[1,'R31.1'],'negative sense tap')
    c=clock()
    limits=''.join((board.root/'Firmware/include/orbit.h').read_text('utf8').split())
    require(all(w in limits for w in ['LED_COUNT=60','LED_BANKS=4','RGB_BANK_LIMIT=150','RGB_CHANNEL_LIMIT=40','ACTIVE_LIMIT=8']),'LED firmware limits')
    source=''.join((board.root/'Firmware/src/ring.c').read_text('utf8').split())
    for phrase in ('(Rgb){0,0,3}','(Rgb){38,14,0}','(Rgb){0,25,36}','(Rgb){34,0,0}','(Rgb){9,0,0}','(h%12u)*5u+m/12u'):
        require(phrase in source,'clock pattern changed')
    require(sum(map(len,c.values()))==8 and sum(map(sum,c.values()))==162,'clock')
