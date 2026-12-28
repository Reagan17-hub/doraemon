"use strict";
const project={"photos":[["assembly","贴装正面","255 个板载器件"],["bare","裸板正面","铜面与焊盘"],["back","背面","四个测试点与方向标记"],["clock","时钟页面","OLED 与时分秒灯点"],["board","裸板斜视","阻焊与环形布线"],["driver","完整装配","控制与显示"],["lab","双路采样","J5 与 OLED 波形"],["power","能源页面","电压、电流与累计电量"],["rim","灯环细节","USB 数据口与旁路电容"],["day","日光视角","支架与正面"],["desk","桌面实验","波形页面与整机"],["standback","后方视角","双弧支腿和安装点"],["cover","时钟模式","整机封面"]],"paths":[["采样 A","J5.2 到 PA2","100 kΩ / 100 kΩ 分压后，由 U15 缓冲。R40、C47 在模数转换前做低通。ADC_A 末段长 11.80 mm，未换层。",["J5","R36","U15","R40","U1"],"ADC_A"],["采样 B","J5.3 到 PA3","与 A 路共用 MCP6002 的另一半，经 R41、C48 送至 PA3。两个输入依次转换，比较边沿时要算上采样间隔。",["J5","R38","U15","R41","U1"],"ADC_B"],["PWM","一根输出，两种波形","PB1 的输出分成原始方波和平滑信号。用外部跳线把 J5 的第 5、6 脚送回 2、3 脚，观察电容充放电。",["U1","R42","J5","U15","U1"],"LAB_PWM"],["功率","从 5 V 输入到负载","J1 经 U2 限流后通过 R29。U13 通过两条独立取样线测量 100 mΩ 分流电阻上的电压差。TP1 观察分流后的 V5P。",["J1","U2","R29","U13","TP1"],"IS_P"],["闪存","16 MiB 现场记录","U14 的时钟通过 R35 串联 33 Ω，时钟与写数据全程走顶层。回读线换层两次，距各自最近地孔均小于 0.91 mm。",["U1","R35","U14"],"MEM_CLK"],["USB","两只 USB-C 分工","J1 供主板，J4 通过 CH340N 和双电源电平转换器连接串口。正电源分开，地相连。D+ 和 D− 均经过 D66。",["J4","D66","U11","U12","U1"],"USB_P"],["灯环","沿顺时针逐颗追踪","PA8 的数据经 U5 电平转换、R10 串阻后送入 12 点位置的 D1。D60 位于链尾，第 2 脚有意留空。",["U1","U5","R10","D1","D60"],"LED00"]],"items":{"C964721":{"pkg":"-","fp":"BAT-SMD_BS-12-B2AA002","note":"商城封装栏为空。工程使用同型号专用 SMT 电池座，正极在右，负极在左。两定位柱中心距 7.50 mm，孔径 1.30 / 1.50 mm。","basis":"美阳图纸 · BS-12-B2AA002","refs":["BT1"]},"C781847":{"pkg":"插件,D=9mm","fp":"BUZ-TH_BD9.0-P5.00-D0.6-FD","note":"直径 9 mm，双脚间距 5 mm。本板孔径 1.00 mm。1 脚接 3.3 V，2 脚由 Q1 拉低。","basis":"悦馨图纸 · 9 mm 圆壳","refs":["BZ1"]},"C15849":{"pkg":"0603","fp":"C0603","note":"英制 0603，本体名义尺寸 1.6 × 0.8 mm。两端无极性。","basis":"MLCC · 0603","refs":["C1","C10","C15","C40"]},"C15850":{"pkg":"0805","fp":"C0805","note":"英制 0805，本体名义尺寸 2.0 × 1.25 mm。两端无极性。C34 用于加速度计，需复核偏压下的有效电容。","basis":"MLCC · 0805","refs":["C2","C17","C34"]},"C19666":{"pkg":"0603","fp":"C0603","note":"英制 0603，本体名义尺寸 1.6 × 0.8 mm。两端无极性。","basis":"MLCC · 0603","refs":["C3","C4","C8","C37","C46","C51"]},"C14663":{"pkg":"0603","fp":"C0603","note":"英制 0603，本体名义尺寸 1.6 × 0.8 mm。两端无极性。其中 C101 至 C160 与同序号的 60 颗灯一一配对。","basis":"MLCC · 0603","refs":["C5","C6","C7","C11","C12","C13","C14","C16","C29","C30","C31","C35","C36","C38","C39","C41","C42","C43","C44","C45","C49","C50","C101","C102","C103","C104","C105","C106","C107","C108","C109","C110","C111","C112","C113","C114","C115","C116","C117","C118","C119","C120","C121","C122","C123","C124","C125","C126","C127","C128","C129","C130","C131","C132","C133","C134","C135","C136","C137","C138","C139","C140","C141","C142","C143","C144","C145","C146","C147","C148","C149","C150","C151","C152","C153","C154","C155","C156","C157","C158","C159","C160"]},"C57112":{"pkg":"0603","fp":"C0603","note":"英制 0603，本体名义尺寸 1.6 × 0.8 mm。两端无极性。","basis":"MLCC · 0603","refs":["C9","C18","C19","C20","C47","C48"]},"C45783":{"pkg":"0805","fp":"C0805","note":"英制 0805，本体名义尺寸 2.0 × 1.25 mm。两端无极性。每个灯环象限配置两颗，复核 5 V 直流偏压下的有效容量。","basis":"MLCC · 0805","refs":["C21","C22","C23","C24","C25","C26","C27","C28"]},"C1525":{"pkg":"0402","fp":"C0402","note":"英制 0402，本体名义尺寸 1.0 × 0.5 mm。两端无极性。C32、C33 靠近 U8，不能与同值 0603 混料。","basis":"MLCC · 0402","refs":["C32","C33"]},"C52941386":{"pkg":"SMD3535-4P","fp":"LED-SMD_4P-L3.5-W3.5-TL_WS2812B","note":"顶视图缺角在 3 脚。1 为 VDD，2 为 DOUT，3 为地，4 为 DIN。每颗灯都按本身的贴装角度核对。","basis":"Worldsemi · MINI-V6 3535","refs":["D1","D2","D3","D4","D5","D6","D7","D8","D9","D10","D11","D12","D13","D14","D15","D16","D17","D18","D19","D20","D21","D22","D23","D24","D25","D26","D27","D28","D29","D30","D31","D32","D33","D34","D35","D36","D37","D38","D39","D40","D41","D42","D43","D44","D45","D46","D47","D48","D49","D50","D51","D52","D53","D54","D55","D56","D57","D58","D59","D60"]},"C2286":{"pkg":"0603","fp":"LED-SMD_L1.6-W0.8-R-RD","note":"1 脚为阳极，2 脚为阴极。按图纸的阴极标志核对。此处指示供电开关故障。","basis":"KENTO · 红色指示灯 0603","refs":["D61"]},"C3712135":{"pkg":"SOT-5X3","fp":"SOD-523_L1.2-W0.8-LS1.6-BI","note":"商城的 SOT-5X3 与原厂 DYA 封装对应。原厂在同一图中标有 SOT (SOD-523)。双向两脚器件。","basis":"TI · DYA0002A","refs":["D62","D63","D64","D67","D68","D69","D70","D71","D72"]},"C81598":{"pkg":"SOD-123","fp":"SOD-123F_L2.7-W1.6-LS3.8-RD","note":"核对 1 脚阴极，带色环端接 3.3 V，2 脚接蜂鸣器低侧。","basis":"先科 · SOD-123","refs":["D65"]},"C7519":{"pkg":"SOT-23-6L","fp":"SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL","note":"六焊盘，脚距 0.95 mm、两列中心距 2.30 mm。1 与 6 接 D−，3 与 4 接 D+，2 接地，5 接 HOST5。","basis":"ST · SOT23-6L","refs":["D66"]},"C456012":{"pkg":"SMD","fp":"TYPE-C-SMD_TYPE-C-6P_1","note":"只用于 5 V 供电。六个贴片触点，四个同编号 7 的接地壳脚。外壳孔距 8.64 × 3.80 mm。坐标表的 Pad 参考落在壳脚。","basis":"首韩 · TYPE-C 6P","refs":["J1"]},"C20619471":{"pkg":"插件,P=2.54mm","fp":"HDR-TH_4P-P2.54_61300411821","note":"单排直立母座。四孔中心距 2.54 mm，首尾 7.62 mm，孔径 1.02 mm。正面从左到右为 GND、3V3、SCL、SDA。","basis":"Würth · 61300411821","refs":["J2"]},"C124379":{"pkg":"插件,P=2.54mm","fp":"HDR-TH_5P-P2.54-V-M","note":"2.54 mm 节距，0.64 mm 方针，孔径 1.10 mm。1 脚为目标电压参考，其余依次为 DIO、GND、CLK、RST。","basis":"Ckmtw · 1 × 5 直针","refs":["J3"]},"C165948":{"pkg":"SMD","fp":"USB-C_SMD-TYPE-C-31-M-12_1","note":"16 个触点。两对 GND、两对 VBUS 在库中各共用一块铜盘。8 个单触点加 4 个双触点铜盘，再加 4 个接地壳槽，共 16 个焊盘对象。","basis":"韩国韩荣 · TYPE-C-31-M-12","refs":["J4"]},"C124380":{"pkg":"插件,P=2.54mm","fp":"HDR-TH_6P-P2.54-V_Z-211-0611-0021-001","note":"B-2100S06P-A110 为 6 位直立排针，针距 2.54 mm，1、6 脚中心相隔 12.70 mm。方针 0.64 mm，电路板用 Ø1.20 mm 金属化孔。","basis":"灿科盟 · 2.54 mm 单排直针","refs":["J5"]},"C20917":{"pkg":"SOT-23","fp":"SOT-23-3_L2.9-W1.3-P1.90-LS2.4-BR","note":"SOT-23 三脚，中心距 1.90 mm。核对 1 脚 G、2 脚 S、3 脚 D。装反会影响蜂鸣器关断。","basis":"AOS · AO3400A","refs":["Q1"]},"C23186":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。四根 CC 线各自使用 5.1 kΩ 下拉。","basis":"厚声 · 0603","refs":["R1","R2","R23","R24"]},"C23206":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。R3 为限流设定，使用 56.0 kΩ。","basis":"厚声 · 0603","refs":["R3"]},"C22975":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。R20 和 R21 为 2.0 kΩ 传感器总线上拉。","basis":"厚声 · 0603","refs":["R4","R20","R21"]},"C25804":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。","basis":"厚声 · 0603","refs":["R5","R6","R7","R13","R16","R17","R18","R25","R26","R27","R28","R32","R33","R34","R43"]},"C23140":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。R8 位于灯环驱动前端，R22 为红外供电滤波电阻，R35 为 PA5 端时钟串阻。","basis":"厚声 · 0603","refs":["R8","R22","R35"]},"C25803":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。","basis":"厚声 · 0603","refs":["R9","R15","R36","R37","R38","R39","R44"]},"C22962":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。","basis":"厚声 · 0603","refs":["R10","R14"]},"C23162":{"pkg":"0603","fp":"R0603","note":"英制 0603，名义尺寸 1.6 × 0.8 mm。两端无极性。核对完整料号中的阻值码。两根 I²C1 信号各用 4.7 kΩ 上拉。","basis":"厚声 · 0603","refs":["R11","R12"]},"C520869":{"pkg":"插件,P=3.4mm","fp":"RES-TH_L5.1-W4.3-P3.40-D0.5","note":"本体约 5.1 × 4.3 mm，脚距 3.4 mm、引脚直径 0.5 mm，成品孔标称 0.762 mm。非极性。","basis":"晶创和立 · GL5528(10-20)","refs":["R19"]},"C364357":{"pkg":"1206","fp":"R1206","note":"0.100 Ω、1%、1/4 W，两端子电流检测电阻。系列图 3.10 × 1.60 mm，原库两盘约 1.208 × 1.701 mm，中心距 2.958 mm。","basis":"YAGEO · RL1206 图 4","refs":["R29"]},"C22859":{"pkg":"0603","fp":"R0603","note":"10 Ω、1%、英制 0603。R30 与 R31 是分流信号滤波电阻，R45 对运放电源滤波。","basis":"厚声 · 0603WAF100JT5E","refs":["R30","R31","R45"]},"C21190":{"pkg":"0603","fp":"R0603","note":"1 kΩ、1%、英制 0603。R40 与 R41 接两路 ADC 输入，R42 为方波输出限流串阻。","basis":"厚声 · 0603WAF1001T5E","refs":["R40","R41","R42"]},"C221874":{"pkg":"插件-4P,6x6mm","fp":"KEY-TH_4P-L6.0-W6.0-P4.50-LS6.5","note":"直插 6 × 6 mm 键，标称按帽总高 4.3 mm。孔距 6.5 × 4.5 mm，实板 4 × Ø1.10 mm。按下接通的两个有效端子取对角脚。","basis":"C&K · PTS645SL43-2LFS","refs":["SW1","SW2","SW3"]},"C720477":{"pkg":"SMD,4x3mm","fp":"SW-SMD_L3.9-W3.0-P4.45","note":"两脚贴片复位键。外形约 3.9 × 3.0 mm，图纸给出 5.50 mm 外跨与 3.40 mm 内跨。","basis":"讯普 · TS-1088-AR02016","refs":["SW4"]},"C8734":{"pkg":"LQFP-48(7x7)","fp":"LQFP-48_L7.0-W7.0-P0.50-LS9.0-BL","note":"四边各 12 脚，节距 0.50 mm。厂图与库盘的对边中心距都为 8.50 mm。用封装 1 脚圆点对齐 MCU 的 1 脚。","basis":"ST · LQFP48 7 × 7","refs":["U1"]},"C55266":{"pkg":"SOT-23-6","fp":"SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BR","note":"SOT-23-6，脚距 0.95 mm。库盘长宽 1.10 × 0.60 mm，排距 2.70 mm；厂图示例 2.60 mm。1 脚输入，6 脚受保护输出。","basis":"TI · DBV0006A","refs":["U2"]},"C51118":{"pkg":"SOT-25-5","fp":"SOT-25-5_L2.9-W1.6-P0.95-LS2.8-BL","note":"0.95 mm 节距五脚，1 脚输入，3 脚使能，4 脚悬空，5 脚 3.3 V 输出。","basis":"Diodes · SOT25","refs":["U3"]},"C722469":{"pkg":"SOIC-16-300mil","fp":"SOIC-16_L10.3-W7.5-P1.27-LS10.3-BL","note":"300 mil 宽体，节距 1.27 mm，双排 16 脚。14 脚接后备电池。按手册将 5 至 12 脚接地。","basis":"ADI / Maxim · 宽体 SOIC-16","refs":["U4"]},"C7484":{"pkg":"SOT-23-5","fp":"SOT-23-5_L3.0-W1.7-P0.95-LS2.8-BR","note":"五脚 0.95 mm 节距，1.10 × 0.60 mm 盘，排距 2.60 mm。OE 低有效，2 脚输入，4 脚输出。","basis":"TI · DBV0005A","refs":["U5"]},"C2909890":{"pkg":"DFN-4-EP(1.5x1.5)","fp":"DFN-4_L1.5-W1.5-P0.8-TL-EP","note":"商城描述 DFN-4-EP。按厂家推荐图只保留 4 个 0.50 × 0.30 mm 角盘，中心距 1.40 × 0.80 mm。EP 未连接，不开中心铜或钢网窗。","basis":"Sensirion · 图 10 与图 11","refs":["U6"]},"C5362283":{"pkg":"LGA-10(2x2)","fp":"LGA-10_L2.0-W2.0-P0.50-TL_BMP581","note":"2 × 2 mm 十端子，0.50 mm 节距。图纸底视图已换算为元件面。正面旋转 90° 后，1 脚在左下侧。","basis":"Bosch · 图 29 至 32","refs":["U7"]},"C15134":{"pkg":"LGA-16(3x3)","fp":"LGA-16_L3.0-W3.0-P0.50-TL","note":"1 脚是 VDD_IO，14 脚是 VDD。0.50 mm 节距，1 脚朝右下方。按板面 X 向右、Y 向上、Z 朝人进行六面校准。","basis":"ST · LGA-16 3 × 3","refs":["U8"]},"C6482":{"pkg":"SOIC-8","fp":"SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL","note":"SOIC-8，宽度 150 mil，脚距 1.27 mm。1 至 3 脚和 WP 接地。8 脚供电，5 与 6 脚接 I²C2。","basis":"Microchip · 8S1","refs":["U9"]},"C141632":{"pkg":"SIP-3-2.54mm","fp":"SENSOR-TG_TSOP38236","note":"SIP-3，节距 2.54 mm，圆孔 1.00 mm。与同系列 38236 共用外形。面对接收窗从左到右为 OUT、GND、VS。","basis":"Vishay · TSOP38238","refs":["U10"]},"C2977777":{"pkg":"SOP-8","fp":"SOP-8_L4.9-W3.9-P1.27-LS6.0-BL","note":"SOP-8，节距 1.27 mm。1 脚 UD+，2 脚 UD−。8 脚 V3 仅去耦。","basis":"WCH · CH340N","refs":["U11"]},"C5186957":{"pkg":"VSSOP-8","fp":"VSSOP-8_L2.3-W2.0-P0.50-LS3.1-BR","note":"VSSOP-8，节距 0.50 mm，1 脚 B2，3 脚为 VCCA，7 脚为 VCCB。按封装 1 脚点定位。","basis":"TI · DCU0008A","refs":["U12"]},"C49851":{"pkg":"VSSOP-10","fp":"MSOP-10_L3.0-W3.0-P0.50-LS5.0-BL","note":"AIDGSR 对应 DGS 十引脚，商城记 VSSOP-10，库名记 MSOP-10。核对 3 × 3 mm 本体、0.50 mm 节距和 5 mm 引脚跨度。1、2 脚地址接地，9 脚 IN−，10 脚 IN+。","basis":"TI · DGS0010A","refs":["U13"]},"C97521":{"pkg":"SOIC-8-208mil","fp":"SOIC-8_L5.3-W5.3-P1.27-LS8.0-BL","note":"W25Q128JVSIQ 宽体 SOIC-8。5.3 mm 本体、1.27 mm 节距，焊盘排距 7.06 mm。1 脚 CS#，8 脚接 3.3 V。","basis":"Winbond · S 型 208 mil","refs":["U14"]},"C7377":{"pkg":"SOIC-8","fp":"SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL","note":"MCP6002T-I/SN 是窄体 SOIC-8，SN 对应 3.90 mm 本体，节距 1.27 mm。商城简称 SOIC-8，库标 150 mil。1 脚 OUTA，4 脚地，8 脚接 VBUF。","basis":"Microchip · C04-2057-SN","refs":["U15"]}},"si":{"R29":0.1,"R30":10.0,"R31":10.0,"R45":10.0,"R36":100000.0,"R37":100000.0,"R38":100000.0,"R39":100000.0,"R44":100000.0,"R40":1000.0,"R41":1000.0,"R42":1000.0,"R43":10000.0,"C43":1.0000000000000001e-07,"C49":1.0000000000000001e-07,"C50":1.0000000000000001e-07,"C47":1e-08,"C48":1e-08,"C51":4.7e-06},"arr":"<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\" focusable=\"false\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.75\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"M4 12h16m-7-7 7 7-7 7\"/></svg>"};

const $=k=>document.getElementById(k),many=s=>[...document.querySelectorAll(s)],esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const dims=(a,b,v)=>Math.max(a,Math.min(b,v));
const menu=document.querySelector('.smallnav');
const openNav=is=>{menu.setAttribute('aria-expanded',String(is));$('nav').classList.toggle('open',is)};
menu.addEventListener('click',()=>openNav(!$('nav').classList.contains('open')));
document.addEventListener('click',e=>{if(!menu.contains(e.target))openNav(false)});
window.addEventListener('keydown',e=>{if(e.key==='Escape')openNav(false)});
function pressed(attr,token){for(const b of many('[data-'+attr+']'))b.setAttribute('aria-pressed',String(b.dataset[attr]===String(token)))}
/* Real 128-pair output from the distributed analytical model. Each trace uses its own acquisition times. */
const model=makeOrbit({si:project.si});let hz=250,ix=5,wave=null,left=0,width=0,span=0;
function u(n){return Number(n).toFixed(2)}
const chart=$('curve'),plot=$('plot');
function updateWave(){
 const duty=Number($('duty').value);
 pressed('hz',hz);$('dval').value=duty+'%';
 wave=model.wave({hz,duty,rate:10000});$('pp').textContent=wave.pp.toFixed(3)+' V';plotWave()
}
function plotWave(){
 const W=Math.floor(plot.clientWidth),H=Math.floor(plot.clientHeight),top=7,bottom=H-25;
 if(!W||!H||!wave)return;
 chart.setAttribute('viewBox','0 0 '+W+' '+H);
 left=W<420?29:35;width=W-left-10;span=wave.samples[127].y;
 const X=x=>left+width*x/span,Y=y=>bottom-(bottom-top)*y/3600;
 const path=(a,v)=>wave.samples.map((p,i)=>(i?'L':'M')+u(X(p[a]))+','+u(Y(p[v]))).join(' ');
 let out='<g fill="#adcdc2" font-family="Consolas,monospace" font-size="11">';
 for(let i=0;i<=6;i++){
  const v=i*600,y=Y(v);
  out+='<path stroke="#395954" stroke-dasharray="'+(i%2?'2 4':'none')+'" d="M'+left+' '+u(y)+'h'+width+'"/>';
  if(i%2===0)out+='<text text-anchor="end" x="'+(left-8)+'" y="'+u(y+4)+'">'+(v/1000).toFixed(1)+'</text>'
 }
 for(let i=0;i<=12;i++){
   const x=X(i*1000);
   out+='<path stroke="#355550" d="M'+u(x)+' '+top+' V'+bottom+'"/>';
   if(!(i%(W<500?4:2)))out+='<text text-anchor="middle" x="'+u(x)+'" y="'+(bottom+19)+'">'+i+(i===12?' ms':'')+'</text>'
 }
 out+='</g>';
 for(const [label,x,v,color]of [['A','x','ma','#ffc177'],['B','y','mb','#8bf1c5']]){
    out+='<path data-series="'+label+'" stroke-linejoin="round" stroke-linecap="round" fill="none" stroke-width="'+(W<400?1.8:2.4)+'" stroke="'+color+'" d="'+path(x,v)+'"/>'
 }
 chart.innerHTML=out+'<g id="idx"></g>';readIndex(ix)
}
function readIndex(i){
 ix=dims(0,127,Math.round(i));const p=wave.samples[ix],W=chart.viewBox.baseVal.width,H=chart.viewBox.baseVal.height;
 $('readA').textContent='A '+(p.ma/1000).toFixed(3)+' V';$('readB').textContent='B '+(p.mb/1000).toFixed(3)+' V';$('readT').textContent=(p.x/1000).toFixed(1)+' ms';
 plot.setAttribute('aria-valuenow',ix);
 plot.setAttribute('aria-valuetext','组 '+ix+'，'+p.x+' 微秒。A '+p.ma+' 毫伏，B '+p.mb+' 毫伏');
 const a=left+p.x*width/span,b=left+p.y*width/span,h=H-25,y=v=>h-v*(h-7)/3600;
 if($('idx'))$('idx').innerHTML='<path stroke="#d7f5e1" stroke-dasharray="4 4" d="M'+u(a)+' 4 V'+h+'"/>'+[[a,p.ma,'#ffc177'],[b,p.mb,'#92f5cc']].map(([x,v,c])=>'<circle cx="'+u(x)+'" cy="'+u(y(v))+'" r="'+(W<400?3.9:5)+'" stroke="'+c+'" stroke-width="2.25" fill="#153c34"/>').join('')
}
const pickSample=e=>{if(width)readIndex((e.clientX-plot.getBoundingClientRect().x-left)*span/(width*100))};
plot.addEventListener('pointerdown',pickSample);plot.addEventListener('pointermove',e=>{if(e.pointerType==='mouse'||e.buttons)pickSample(e)});
plot.addEventListener('keydown',e=>{
 const keys={Home:0,End:127,ArrowRight:ix+1,ArrowLeft:ix-1,ArrowUp:ix+1,ArrowDown:ix-1,PageUp:ix+10,PageDown:ix-10};
 if(Object.hasOwn(keys,e.key)){readIndex(keys[e.key]);e.preventDefault()}
});
for(const b of many('[data-hz]'))b.onclick=()=>{hz=+b.dataset.hz;updateWave()};
$('duty').addEventListener('input',updateWave);
$('downloadWave').addEventListener('click',()=>{
 const a=document.createElement('a'),url=URL.createObjectURL(new Blob([model.csv(wave)],{type:'text/csv;charset=utf-8'}));a.href=url;a.download='ORBIT-synthetic-'+hz+'Hz-'+wave.p.duty+'pct.csv';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000)
});
updateWave();new ResizeObserver(plotWave).observe(plot);
function path(i){
 const [name,title,description,chips,net]=project.paths[i];pressed('track',i);
 $('path').innerHTML='<h3>'+esc(title)+'</h3><p>'+esc(description)+'</p><div class="flow">'+chips.map(r=>'<a title="在板上查看 '+r+'" href="Viewer/index.html#'+r+'">'+r+'</a>').join('<i>→</i>')+'</div><div class="actions"><a class="btn mint" href="Viewer/index.html#path'+i+'">逐段高亮'+project.arr+'</a><a class="plainLink" href="Checks/index.html#'+net+'">查 '+net+' ↗</a></div>'
}
for(const b of many('[data-track]'))b.onclick=()=>path(+b.dataset.track);
path(3);
/* Offline component centres, schematic pages and LCSC IDs share the viewer index. */
const parts=ORBIT.items.filter(v=>v.code),byRef=new Map(parts.map(m=>[m.r,m]));
const normal=s=>String(s??'').normalize('NFKC').trim().toUpperCase().replace(/\s+/g,'');
for(const m of parts)m.key=normal([m.r,m.code,m.part,m.label,m.package,m.val,m.vendor,project.items[m.code].pkg].join('|'));
let filter='all',active='U13',found=[];
const stock=m=>m.availability==='lot'?'大包装':!m.stock?'待补':m.qty===1?'仅 1 颗':'可备 1 板';
const flag=m=>'<span class="tag'+(m.stock&&m.qty>1?'':' warn')+'">'+stock(m)+'</span>';
function showPart(m){
 const f=project.items[m.code],a=m.r;
 const rows=[['立创料号','<a href="'+esc(m.shop)+'" target="_blank" rel="noopener noreferrer">'+m.code+' ↗</a>'],['商城封装',f.pkg==='-'?'未填写，按专用结构图核实':esc(f.pkg)],['工程封装',esc(f.fp)],['型号用量',f.refs.length+' 件 / 板　·　'+m.pins.length+' 盘 / 件']];
 $('record').innerHTML='<div class="rowA"><span>'+a+'</span><p>'+(m.local?'<span class="tag edit">已改铜盘</span>':'<span class="tag">原库铜盘</span>')+flag(m)+'</p></div><h3>'+esc(m.part)+'</h3><p class="what">'+esc(m.label)+' · '+esc(m.vendor)+'</p><dl>'+rows.map(([k,v])=>'<dt>'+k+'</dt><dd>'+v+'</dd>').join('')+'</dl><p class="hint">'+esc(f.note)+'</p><div class="actions"><a class="btn dark" href="Footprints/index.html#'+a+'">逐个看焊盘 '+project.arr+'</a><a class="plainLink" href="Viewer/index.html#'+a+'">板上定位 ↗</a><a class="plainLink" href="Schematic/Orbit60Lab-Schematic.pdf#page='+m.sheet+'" target="_blank" rel="noopener">原理图 P'+m.sheet+' ↗</a></div>';
 pressed('pick',a)
}
function results(reset=false){
 const words=$('q').value.trim().split(/\s+/).map(normal),s=words.join('');
 found=parts.filter(m=>(filter==='all'||filter==='local'&&m.local||filter==='hold'&&!m.stock)&&words.every(q=>m.key.includes(q)));
 const rank=m=>m.r===s?0:m.code===s?1:normal(m.part)===s?2:m.r.startsWith(s)?3:4;
 if(s)found.sort((a,b)=>rank(a)-rank(b));
 $('qty').textContent=found.length+' 件';
 const list=$('results');
 if(!found.length){list.innerHTML='<p>没有匹配项。试试位号 U14 或料号 C97521。</p>';$('record').innerHTML='<h3>没有对应器件</h3><p class="hint">这里仅收录板载的 255 个位号。外接屏幕、电池和桌架配件单列，测试点和光学定位点可在整板模型中查看。</p><a class="plainLink" href="Viewer/index.html#TP1">查看测试点 ↗</a>';return}
 if(reset||!found.some(m=>m.r===active))active=found[0].r;
 list.innerHTML=found.map(m=>'<button data-pick="'+m.r+'"><strong>'+m.r+'</strong><div><b>'+esc(m.part)+'</b><i>'+m.code+' · '+esc(m.label)+'</i></div>'+(m.local?'<span class="tag edit">改盘</span>':m.stock?'':flag(m))+'</button>').join('');
 showPart(byRef.get(active));const row=list.querySelector('[aria-pressed=true]');
 list.scrollTop=reset?0:row.getBoundingClientRect().top-list.getBoundingClientRect().top+list.scrollTop-3
}
$('results').onclick=e=>{const b=e.target.closest('[data-pick]');if(!b)return;active=b.dataset.pick;showPart(byRef.get(active))};
$('q').oninput=()=>results(true);
$('q').onkeydown=e=>{if(e.key==='Escape'){$('q').value='';results(true)}if(e.key==='Enter'&&found.length){showPart(found[0]);$('record').scrollIntoView({block:'nearest'})}if(e.key==='ArrowDown')$('results').querySelector('button')?.focus()};
$('erase').onclick=()=>{$('q').value='';$('q').focus();results(true)};
for(const b of many('[data-filter]'))b.onclick=()=>{filter=b.dataset.filter;$('q').value='';pressed('filter',filter);results(true)};
results();
function fileGroup(g){
 pressed('group',g);many('.fileList').forEach(l=>l.hidden=l.id!=='group'+g);
 const b=document.querySelector('[data-group="'+g+'"]');if(b){const parent=b.parentElement,delta=b.getBoundingClientRect().x-parent.getBoundingClientRect().x;parent.scrollLeft+=delta-(parent.clientWidth-b.offsetWidth)/2}
}
for(const b of many('[data-group]'))b.onclick=()=>fileGroup(b.dataset.group);
const dialog=$('light');let index=0;
function showPhoto(i){
 index=(i+project.photos.length)%project.photos.length;
 const [key,name,sub]=project.photos[index];
 $('picture').src='Assets/'+key+'.webp';$('picture').alt=name+' · '+sub;$('gTitle').textContent=name+' · '+sub;
 $('count').textContent=String(index+1).padStart(2,'0')+' / '+project.photos.length;$('original').href='Gallery/'+key+'.png';pressed('thumb',index);
 const btn=$('strips').children[index];$('strips').scrollLeft=btn.offsetLeft-($('strips').clientWidth-btn.offsetWidth)/2
}
function gallery(key){
 if(!$('strips').children.length)$('strips').innerHTML=project.photos.map(([k,n],i)=>'<button data-thumb="'+i+'" aria-label="'+esc(n)+'"><img src="Assets/'+k+'.webp" alt="'+esc(n)+'"></button>').join('');
 if(!dialog.open)dialog.showModal();showPhoto(project.photos.findIndex(q=>q[0]===key))
}
for(const b of many('[data-photo]'))b.onclick=()=>gallery(b.dataset.photo);
$('strips').onclick=e=>{const b=e.target.closest('button');if(b)showPhoto(+b.dataset.thumb)};
$('prev').onclick=()=>showPhoto(index-1);$('next').onclick=()=>showPhoto(index+1);$('close').onclick=()=>dialog.close();
dialog.onkeydown=e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){showPhoto(index+(e.key==='ArrowLeft'?-1:1));e.preventDefault()}};
dialog.onclick=e=>{if(e.target===dialog)dialog.close()};
let startX=null;
$('picture').addEventListener('touchstart',e=>{startX=e.touches.length===1?e.touches[0].clientX:null},{passive:true});
$('picture').addEventListener('touchend',e=>{if(startX===null)return;const dx=e.changedTouches[0].clientX-startX;if(Math.abs(dx)>45)showPhoto(index+(dx<0?1:-1));startX=null},{passive:true});
addEventListener('keydown',e=>{if(!dialog.open&&e.key==='/'&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.target.matches('input,textarea')){e.preventDefault();$('q').focus();$('q').select()}});
function applyHash(){
 const name=location.hash.slice(1).toUpperCase();
 if(byRef.has(name)){filter='all';pressed('filter',filter);active=name;$('q').value=name;results();$('parts').scrollIntoView()}
 if(/^FILES-[0-5]$/.test(name)){fileGroup(Number(name.at(-1)));$('files').scrollIntoView()}
}
addEventListener('hashchange',applyHash);applyHash();
