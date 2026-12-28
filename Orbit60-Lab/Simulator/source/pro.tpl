<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#e1e2db">
<title>ORBIT / 60 LAB · 六层实验板 · 离线交互预览</title>
<style>
/*CSS*/
</style>
</head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0" class="sprites" aria-hidden="true">
  <symbol id="i-clock" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 6.5V12l3.8 2.3"/></symbol>
  <symbol id="i-timer" viewBox="0 0 24 24"><circle cx="12" cy="14" r="7.7"/><path d="M9 2.5h6M12 2.5V6m5.5 2.5 2-2m-7.5 4v4l2.7-2.7"/></symbol>
  <symbol id="i-moon" viewBox="0 0 24 24"><path d="M20.9 14.4A9.1 9.1 0 0 1 9.6 3.1a9.15 9.15 0 1 0 11.3 11.3Z"/></symbol>
  <symbol id="i-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4.4"/><path d="M12 2v2.4m0 15.2V22m10-10h-2.4M4.4 12H2M4.9 4.9l1.7 1.7m10.8 10.8 1.7 1.7m0-14.2-1.7 1.7M6.6 17.4l-1.7 1.7"/></symbol>
  <symbol id="i-undo" viewBox="0 0 24 24"><path d="M4.6 9.1a8.1 8.1 0 1 1 .3 6.4M4 4.2v5.5h5.5"/></symbol>
  <symbol id="i-help" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.3 9a2.8 2.8 0 1 1 4.6 2.5c-1.5 1.1-1.9 1.2-1.9 2.5m0 3v.1"/></symbol>
  <symbol id="i-sound" viewBox="0 0 24 24"><path d="M3 9h4l5-4.5v15L7 15H3Zm13-.6a5.5 5.5 0 0 1 0 7.2M19 5.5a9.6 9.6 0 0 1 0 13"/></symbol>
  <symbol id="i-muted" viewBox="0 0 24 24"><path d="M3 9h4l5-4.5v15L7 15H3Zm13.5.5 5 5m0-5-5 5"/></symbol>
  <symbol id="i-x" viewBox="0 0 24 24"><path d="m6 6 12 12M18 6 6 18"/></symbol>
  <symbol id="i-edit" viewBox="0 0 24 24"><path d="M4 6h8m4 0h4M4 12h3m4 0h9M4 18h10m4 0h2"/><circle cx="14" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="16" cy="18" r="2"/></symbol>
  <symbol id="i-resettime" viewBox="0 0 24 24"><path d="M20 4v5h-5M4 20v-5h5M4.3 9a8.2 8.2 0 0 1 15-1.3m.4 7.3a8.2 8.2 0 0 1-15 1.3"/></symbol>
  <symbol id="i-zoom" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.9"/><path d="M7.5 10.5h6m-3 3v-6M15.4 15.4 21 21"/></symbol>
  <symbol id="i-speed" viewBox="0 0 24 24"><path d="M3 6 12 12 3 18ZM12 6l9 6-9 6Z"/></symbol>
  <symbol id="i-minus" viewBox="0 0 24 24"><path d="M5 12h14"/></symbol>
  <symbol id="i-plus" viewBox="0 0 24 24"><path d="M5 12h14m-7-7v14"/></symbol>
  <symbol id="i-air" viewBox="0 0 24 24"><path d="M3 8h11a3 3 0 1 0-3-3M3 12h16a2.6 2.6 0 1 0-2.6-2.6M5 16h8a2.8 2.8 0 1 1-2.8 2.8"/></symbol>
  <symbol id="i-level" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.1"/><path d="M12 1v5m0 12v5M1 12h5m12 0h5"/><circle cx="12.5" cy="11" r="2.1"/></symbol>
  <symbol id="i-log" viewBox="0 0 24 24"><path d="M5 3h13a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H5zM3 7h4m-4 5h4m-4 5h4M10 8h6m-6 4h5"/></symbol>
  <symbol id="i-display" viewBox="0 0 24 24"><rect x="2.5" y="4" width="19" height="14" rx="2.5"/><path d="M9 21h6M12 18v3"/></symbol>
  <symbol id="i-terminal" viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="2.5"/><path d="m6 9 3 3-3 3m6 0h5"/></symbol>
  <symbol id="i-ir" viewBox="0 0 24 24"><rect x="7.5" y="10.3" width="9" height="11.2" rx="2.3"/><path d="M5.5 5a9 9 0 0 1 13 0M8.8 7.6a4.6 4.6 0 0 1 6.4 0M12 14h.01M12 17.6h.01"/></symbol>
  <symbol id="i-skin" viewBox="0 0 24 24"><path d="M12 2 2 7l10 5 10-5-10-5Zm-9 10 9 4.5 9-4.5M3 17l9 4.5 9-4.5"/></symbol>
  <symbol id="i-chip" viewBox="0 0 24 24"><rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 2v3m6-3v3m4 4h3m-3 6h3M9 19v3m6-3v3M2 9h3m-3 6h3M9 9h6v6H9z"/></symbol>
  <symbol id="i-download" viewBox="0 0 24 24"><path d="M12 2v13m-5-5 5 5 5-5M4 15v5h16v-5"/></symbol>
  <symbol id="i-send" viewBox="0 0 24 24"><path d="M3 3l18 9-18 9 3-9-3-9ZM6 12h14"/></symbol>
  <symbol id="i-next" viewBox="0 0 24 24"><path d="M5 12h14m-6-6 6 6-6 6"/></symbol>
  <symbol id="i-check" viewBox="0 0 24 24"><path d="m4 12 5 5L20 6"/></symbol>
  <symbol id="i-tap" viewBox="0 0 24 24"><path d="M5 6a7 7 0 0 0 0 8M2 3a11 11 0 0 0 0 14M9 12V6a1.5 1.5 0 0 1 3 0v5a1.5 1.5 0 0 1 3 0l3 1a3 3 0 0 1 2 3l-1 6H11l-5-6a1.6 1.6 0 0 1 2-2l1 1z"/></symbol>
  <symbol id="i-history" viewBox="0 0 24 24"><path d="M3 10a9 9 0 1 1 2 8M3 4v6h6m3-3v5l3 2"/></symbol>
  <symbol id="i-temperature" viewBox="0 0 24 24"><path d="M10 13.6V4a2 2 0 1 1 4 0v9.6a4.5 4.5 0 1 1-4 0ZM12 10v8"/></symbol>
  <symbol id="i-water" viewBox="0 0 24 24"><path d="M12 2c-1 3-7 8.6-7 12a7 7 0 0 0 14 0c0-3.4-6-9-7-12ZM8.6 14a3.5 3.5 0 0 0 3 3.2"/></symbol>
  <symbol id="i-baro" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M6.2 11h1M9 7l.5 1m5.5-1-.5 1M18 11h-1m-5 2 4-4m-7 8h6"/></symbol>
  <symbol id="i-play" viewBox="0 0 24 24"><path d="M7 4l12 8-12 8V4Z"/></symbol>
</svg>
<div class="app">
  <header class="mast">
    <h1 aria-label="ORBIT / 60 LAB 多功能实验板">
      <a id="home" href="../index.html" aria-label="返回总导航" title="返回总导航">
      <svg class="logo" viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <circle cx="18" cy="18" r="15.3" stroke="currentColor" stroke-width="1.8"/>
        <path d="M25 18H11m6-6-6 6 6 6" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <span>ORBIT</span><span class="slash">/</span><span class="sixty">60</span><span class="probrand">LAB</span>
      </a>
    </h1>
    <div class="tools">
      <span class="badge"><span></span>离线预览</span>
      <button id="faces" class="iconbtn" title="切换外观" aria-label="切换外观" aria-haspopup="dialog"><svg class="icon" aria-hidden="true"><use href="#i-skin"/></svg></button>
      <button id="audio" class="iconbtn" title="开启提示音" aria-label="开启提示音" aria-pressed="false">
        <svg class="icon"><use href="#i-muted"/></svg>
      </button>
      <button id="reset" class="iconbtn" title="重置演示" aria-label="重置演示"><svg class="icon"><use href="#i-undo"/></svg></button>
      <button id="help" class="helpbtn" aria-label="操作说明" aria-haspopup="dialog"><svg class="icon"><use href="#i-help"/></svg><span>操作说明</span></button>
    </div>
  </header>
  <section class="stage" aria-label="环形时钟产品预览">
    <div class="space">
      <div class="device" id="device">
        <div class="cable" aria-hidden="true"><div class="strain"></div><div class="plug"></div></div>
        <canvas id="face" aria-hidden="true"></canvas>
        <img id="pcbFace" hidden alt="PCB 正交渲染图" draggable="false">
        <canvas id="lights" aria-hidden="true"></canvas>
        <button id="inspect" title="放大 OLED 屏幕" aria-label="放大 OLED 屏幕" aria-haspopup="dialog">
          <canvas id="oled" width="128" height="64" aria-hidden="true"></canvas>
        </button>
        <div class="hardware">
          <button data-key="minus" title="MINUS" aria-label="MINUS"><span class="cap"><svg class="icon"><use href="#i-minus"/></svg></span></button>
          <button data-key="mode" title="MODE" aria-label="MODE"><span class="cap"><span></span></span></button>
          <button data-key="plus" title="PLUS" aria-label="PLUS"><span class="cap"><svg class="icon"><use href="#i-plus"/></svg></span></button>
        </div>
        <div id="pcbControls" hidden>
          <button id="pcbClimate" data-chip="U6 · 温湿度" aria-label="U6 SHT40 温湿度"></button>
          <button id="pcbPressure" data-chip="U7 · 气压" aria-label="U7 BMP581 气压"></button>
          <button id="pcbMemory" data-chip="U9 · 日志" aria-label="U9 AT24C256C 日志"></button>
          <button id="pcbMeter" data-chip="U13 · 能源" aria-label="U13 INA226 功率与净能耗"></button>
          <button id="pcbFlash" data-chip="U14 · 现场记录" aria-label="U14 W25Q128JVSIQ 现场记录"></button>
          <button id="pcbProbe" data-chip="J5 · 双路采样" aria-label="J5 测量与回环端口"></button>
          <button id="pcbBuffer" data-chip="U15 · 双路缓冲" aria-label="U15 MCP6002 双路采样"></button>
          <button id="pcbClock" data-chip="U4 · 时钟" aria-label="U4 DS3231 时钟"></button>
          <button id="pcbLight" data-chip="R19 · 环境光" aria-label="R19 环境光与亮度"></button>
          <button id="pcbReset" title="SW4 · 模拟复位选项" aria-label="SW4 模拟复位选项" aria-haspopup="dialog"></button>
          <button id="pcbSerial" title="J4 · 打开串口控制台" aria-label="J4 串口控制台" aria-haspopup="dialog"></button>
          <button id="pcbIr" title="U10 · 打开红外遥控" aria-label="U10 红外遥控" aria-haspopup="dialog"></button>
        </div>
        <span class="locator" id="locator" hidden aria-hidden="true"></span>
      </div>
    </div>
    <div class="stage-foot">
      <div class="legend" id="clockLegend" aria-label="点按定位当前指针">
        <button data-hand="hour"><i class="pip hour"></i>时针</button>
        <button data-hand="minute"><i class="pip minute"></i>分针</button>
        <button data-hand="second"><i class="pip second"></i>秒针</button>
      </div>
      <div class="legend" id="timerLegend" hidden><i class="pip minute"></i><span>剩余进度</span></div>
      <div class="stageActions">
        <button id="inspectText" class="textbtn" aria-label="放大 OLED 屏幕" aria-haspopup="dialog"><svg class="icon" aria-hidden="true"><use href="#i-zoom"/></svg><span>屏幕</span></button>
        <button id="serialOpen" class="textbtn" aria-label="串口控制台" aria-haspopup="dialog"><svg class="icon" aria-hidden="true"><use href="#i-terminal"/></svg><span>串口</span></button>
        <button id="irOpen" class="textbtn" aria-label="红外遥控" aria-haspopup="dialog"><svg class="icon" aria-hidden="true"><use href="#i-ir"/></svg><span>红外</span></button>
      </div>
    </div>
  </section>
  <main class="panel">
    <div class="stack">
      <nav class="nav" aria-label="切换设备页面">
        <button id="clockTab" aria-pressed="true" data-page="0"><svg class="icon" aria-hidden="true"><use href="#i-clock"/></svg><span>时钟</span></button>
        <button id="timerTab" aria-pressed="false" data-page="1"><svg class="icon" aria-hidden="true"><use href="#i-timer"/></svg><span>计时</span><i id="running" hidden></i></button>
        <button id="airTab" aria-pressed="false" data-page="2"><svg class="icon" aria-hidden="true"><use href="#i-air"/></svg><span>环境</span></button>
        <button id="levelTab" aria-pressed="false" data-page="3"><svg class="icon" aria-hidden="true"><use href="#i-level"/></svg><span>水平</span></button>
        <button id="logTab" aria-pressed="false" data-page="4"><svg class="icon" aria-hidden="true"><use href="#i-log"/></svg><span>日志</span></button>
        <button id="displayTab" aria-pressed="false" data-page="5"><svg class="icon" aria-hidden="true"><use href="#i-display"/></svg><span>显示</span></button>
        <button id="powerTab" aria-pressed="false" data-page="6"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M13 2 4 14h7l-1 8 10-12h-7Z"/></svg><span>能源</span></button>
        <button id="scopeTab" aria-pressed="false" data-page="7"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M2 14h4V6h6v12h6v-8h4"/></svg><span>波形</span></button>
        <button id="storeTab" aria-pressed="false" data-page="8"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 6c0-4 16-4 16 0s-16 4-16 0Zm0 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0"/></svg><span>现场</span></button>
      </nav>
      <section class="meter" id="meter" aria-label="当前显示">
        <div class="row overline">
          <div id="context">本机时间</div>
          <button id="edit" class="textbtn"><svg class="icon"><use href="#i-edit"/></svg><span>校准时间</span></button>
        </div>
        <div class="reading" id="reading" role="timer">
          <div class="figures" aria-hidden="true">
            <span id="a">00</span><span class="dots"></span><span id="b">00</span>
          </div>
          <div id="suffix" aria-hidden="true"><span id="sec">00</span><span id="state" hidden>就绪</span></div>
        </div>
        <div class="row subline">
          <span id="sub" class="muted">本机时间</span>
          <div class="utility">
            <button id="sync" class="textbtn" hidden><svg class="icon"><use href="#i-resettime"/></svg>同步本机</button>
            <button id="twilight" class="textbtn"><svg class="icon"><use href="#i-moon"/></svg><span>预览夜间</span></button>
          </div>
          <span id="runningDetail" hidden></span>
        </div>
      </section>
      <section id="brightness" class="module" aria-label="灯环亮度">
        <div class="row moduleTop">
          <h2>灯环亮度</h2>
          <div class="seg" aria-label="亮度设置" role="group">
            <button id="auto" aria-pressed="true">自动</button><button id="manual" aria-pressed="false">手动</button>
          </div>
        </div>
        <div class="slide">
          <svg class="icon smallsun"><use href="#i-sun"/></svg>
          <input type="range" id="intensity" min="0" max="100" value="76" aria-label="模拟环境光">
          <svg class="icon"><use href="#i-sun"/></svg>
        </div>
        <div class="row moduleBottom muted">
          <span id="ambientLabel">模拟环境光</span>
          <span class="level"><span id="levelText">4 档</span><span class="bars" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span></span>
        </div>
      </section>
      <section id="speed" class="module" hidden aria-label="倒计时预览速度">
        <div class="row moduleTop">
          <h2>计时速度</h2>
          <div class="seg" role="group" aria-label="选择预览速度">
            <button data-speed="1" aria-pressed="true">正常</button>
            <button data-speed="60" aria-pressed="false">60×</button>
            <button data-speed="300" aria-pressed="false">300×</button>
          </div>
        </div>
        <div class="track"><span id="progress"></span></div>
        <div class="row moduleBottom muted"><span id="speedNote">快进只影响倒计时</span><button id="demo" class="textbtn"><svg class="icon"><use href="#i-speed"/></svg>快速体验</button></div>
      </section>
      <section id="setting" class="module" hidden aria-label="参数调整">
        <div class="row moduleTop"><h2 id="field">小时</h2><span id="fieldRange" class="muted"></span></div>
        <div class="slide"><span id="lo"></span><input type="range" id="adjust" aria-label="调整数值"><span id="hi"></span></div>
        <div class="moduleBottom muted" id="editNote">按住加减键可连续调整</div>
      </section>

      <section id="airCard" class="feature" aria-label="环境监测" hidden>
        <div class="row overline"><h2 id="airHeading">空气温度</h2>
          <button id="unitButton" class="textbtn" title="切换摄氏与华氏温标"><svg class="icon" aria-hidden="true"><use href="#i-temperature"/></svg><span>切至 °F</span></button></div>
        <div class="bigValue"><span id="airMain">—</span><span id="airUnit"></span></div>
        <div class="row subline"><span id="airSource" class="muted"></span><button class="textbtn" data-inputs><svg class="icon" aria-hidden="true"><use href="#i-edit"/></svg>模拟输入</button></div>
        <div class="trio" aria-label="切换环境指标">
          <button data-air="0"><span><svg class="icon" aria-hidden="true"><use href="#i-temperature"/></svg>温度</span><strong id="metric0">—</strong></button>
          <button data-air="1"><span><svg class="icon" aria-hidden="true"><use href="#i-water"/></svg>湿度</span><strong id="metric1">—</strong></button>
          <button data-air="2"><span><svg class="icon" aria-hidden="true"><use href="#i-baro"/></svg>气压</span><strong id="metric2">—</strong></button>
        </div>
        <div class="inputWell"><div class="row fine muted"><span id="airLow"></span><span>拖动模拟数值</span><span id="airHigh"></span></div>
          <input type="range" id="airRange" aria-label="调整模拟环境值"></div>
      </section>
      <section id="levelCard" class="feature" aria-label="水平仪" hidden>
        <div class="row overline"><h2>水平仪</h2><button class="textbtn" data-inputs><svg class="icon" aria-hidden="true"><use href="#i-edit"/></svg>模拟姿态</button></div>
        <div class="levelMirror">
          <div id="bubble" role="group" aria-label="拖动模拟姿态。也可使用模拟姿态中的滑块。" title="拖动模拟横滚和俯仰">
            <span class="axis axisX"></span><span class="axis axisY"></span><i id="drop"></i>
          </div>
          <div class="angles">
            <div><span>横滚</span><strong id="rollVal">—</strong></div>
            <div><span>俯仰</span><strong id="pitchVal">—</strong></div>
          </div>
        </div>
        <div class="row subline"><span id="poseStatus"></span><button class="textbtn" id="centerPose">恢复直立</button></div>
        <div class="row miniBlock"><span class="muted" id="axisReadout"></span><button id="zeroButton" class="textbtn">设为零点</button></div>
        <div class="row optionRow">
          <button id="toggleKnock" class="textbtn" aria-pressed="false"><i class="switch"></i>轻敲翻页</button>
          <button id="knock" class="textbtn"><svg class="icon" aria-hidden="true"><use href="#i-tap"/></svg>模拟双击</button>
        </div>
      </section>
      <section id="logCard" class="feature" aria-label="环境日志" hidden>
        <div class="row overline"><h2>环境日志</h2><button id="showLog" class="textbtn"><svg class="icon" aria-hidden="true"><use href="#i-history"/></svg>查看记录</button></div>
        <div class="bigValue"><span id="logCount">—</span><span id="logCapacity"></span></div>
        <div class="row subline"><span class="muted" id="logSource"></span><button id="logToggle" class="textbtn">暂停记录</button></div>
        <div class="logTrack" aria-hidden="true"><span id="capacity"></span></div>
        <div class="row labels"><strong>记录间隔</strong><span class="muted" id="nextLog"></span></div>
        <div class="seg intervals" role="group" aria-label="日志采样间隔">
          <button data-interval="1">1 分</button><button data-interval="5">5 分</button><button data-interval="15">15 分</button><button data-interval="30">30 分</button><button data-interval="60">60 分</button>
        </div>
        <div class="row skipline"><span class="muted">同步推进时钟与倒计时</span>
          <button id="skipLog" class="textbtn"><svg class="icon" aria-hidden="true"><use href="#i-speed"/></svg><span>推进一轮</span></button></div>
      </section>
      <section id="displayCard" class="feature" aria-label="灯环和屏幕" hidden>
        <div class="row overline"><h2>输出控制</h2><button class="textbtn" id="showAll">全部开启</button></div>
        <div class="outputOptions">
          <button id="ringPower" aria-pressed="true"><span class="miniRing"></span><span>RGB 灯环</span><i class="switch"></i></button>
          <button id="oledPower" aria-pressed="true"><span class="miniScreen"></span><span>OLED 屏幕</span><i class="switch"></i></button>
        </div>
        <p class="muted fine">至少保留一项输出。关闭最后一项时，另一项会自动开启。</p>
        <div class="row miniBlock"><span class="muted" id="displayLevel"></span><button class="textbtn" id="setLight"><svg class="icon" aria-hidden="true"><use href="#i-sun"/></svg>调整亮度</button></div>
      </section>
      <section id="powerCard" class="feature labPane" aria-label="电源与净能耗" hidden>
        <div class="row overline"><h2>负载功率</h2><button class="textbtn" id="powerReset">净能耗归零</button></div>
        <div class="powerMain"><strong id="mwNow">—</strong><span>mW</span><div><b id="uwhNow">0 µWh</b><small id="powerState">INA226 · 等待采样</small></div></div>
        <div class="axisRow"><span>V5P <b id="v5Reading">—</b></span><span>R29 <b id="a5Reading">—</b></span></div>
        <div class="powerPlot"><svg viewBox="0 0 432 68" preserveAspectRatio="none" role="img" aria-label="最近 12 秒功率">
          <defs><linearGradient id="loadFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="currentColor" stop-opacity=".22"/><stop offset="100%" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>
          <path d="M0 49H432" stroke="currentColor" stroke-opacity=".35" stroke-dasharray="3 4"/>
          <path id="powerArea" fill="url(#loadFill)"/><path id="powerPath" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/>
        </svg><div class="row"><span>−12 s</span><span>模拟功率 · 0 mW 虚线</span><span>现在</span></div></div>
        <div class="seg sampleTray" role="group" aria-label="切换模拟电流">
          <button data-load="46000">轻载</button><button data-load="121500">常规</button>
          <button data-load="372000">峰值预算</button><button data-load="-25000">反向</button>
        </div>
        <div class="row labFoot"><span id="loadHint">本次启动累计</span><button class="textbtn" id="powerMore">调整输入与故障 <svg class="icon"><use href="#i-next"/></svg></button></div>
      </section>
      <section id="scopeCard" class="feature labPane" aria-label="双路波形" hidden>
        <div class="row overline"><h2>双路采样</h2><button class="textbtn" id="scopeSetup">信号设置 <svg class="icon"><use href="#i-edit"/></svg></button></div>
        <div class="seg sampleTray" role="group" aria-label="一键回环实验">
          <button data-demo="0">方波回环</button><button data-demo="1">低通滤波</button><button data-demo="2">窄脉冲</button>
        </div>
        <div class="osc" id="osc">
          <div class="row oscInfo"><span class="chanA">A <b id="oscA">—</b></span><span class="chanB">B <b id="oscB">—</b></span><span id="scopeTime">J5</span></div>
          <div class="oscPlot" id="wavePlot" role="slider" aria-label="波形光标" aria-valuemin="0" aria-valuemax="127" aria-valuenow="0" tabindex="0">
            <span class="oscMax">5 V</span><span class="oscZero">0 V</span>
            <svg viewBox="0 0 508 128" preserveAspectRatio="none" aria-hidden="true">
              <path id="lineA" stroke="#ffbd71"/><path id="lineB" stroke="#66e0dd"/>
              <path id="probe" stroke="#b6ded1" stroke-dasharray="4 4"/>
              <circle id="pointA" r="4" fill="#ffbd71"/><circle id="pointB" r="4" fill="#66e0dd"/>
            </svg>
            <div id="oscBlank"><b id="oscTitle">选择上方实验，开始采样</b><small id="oscLead">虚拟跳线 · J5 的 5 接 2，6 接 3</small></div>
          </div>
          <div class="row oscMeta"><span id="waveRate">2000 组/秒</span><span id="pulseReadout">PWM 关闭</span></div>
        </div>
        <div class="row labOps">
          <button id="capture" class="labPrimary">采样一次</button>
          <button id="stopPwm" class="labStop">关闭输出</button>
          <button id="saveWave" class="textbtn">导出 CSV</button>
        </div>
        <div class="row labFoot"><span id="waveHint">每次捕获 128 组 · A 先采，B 晚约 7 µs</span></div>
      </section>
      <section id="storeCard" class="feature labPane" aria-label="现场记录" hidden>
        <div class="row overline"><h2>现场记录</h2><button class="textbtn" id="storeToggle">开启记录</button></div>
        <div class="powerMain"><strong id="nvCount">0</strong><span>条</span><div><b id="nvProgress">扫描中</b><small id="flashState">W25Q128 · 16 MiB</small></div></div>
        <div class="historyPlot"><svg viewBox="0 0 432 62" preserveAspectRatio="none" aria-label="最近 24 条记录的功率" role="img" id="flashPlot"></svg><span id="flashEmpty">暂无记录</span>
          <div class="row"><span id="flashRange">最近 24 条功率</span><span id="lastPower"></span></div>
        </div>
        <div class="row labSelect"><label for="storePeriod">记录间隔</label><select id="storePeriod" aria-label="选择记录间隔">
          <option value="1">1 秒</option><option value="5">5 秒</option><option value="15">15 秒</option><option value="60">1 分钟</option><option value="300">5 分钟</option><option value="900">15 分钟</option><option value="1800">30 分钟</option><option value="3600">1 小时</option></select>
          <button id="sampleStore" class="textbtn" title="切到 1 秒记录，模拟变化的负载并推进约 12 秒">12 秒实验</button>
        </div>
        <div class="row labOps">
          <button class="labPrimary" id="saveStore">导出全部</button><button id="recentStore">最近 120 条</button><button id="storeInspect" class="textbtn">查看记录</button>
        </div>
        <div class="row labFoot"><span id="nvHint">仅保留在当前页面</span><button id="cancelFile" class="textbtn" hidden>取消导出</button></div>
      </section>
      <section class="remote" aria-label="设备按键">
        <div class="buttons">
          <button data-key="minus" aria-keyshortcuts="- ArrowLeft"><span><svg class="icon"><use href="#i-minus"/></svg></span><span id="minusAction">降低亮度</span></button>
          <button data-key="mode" aria-keyshortcuts="m"><span>MODE</span><span id="modeAction">切换模式</span></button>
          <button data-key="plus" aria-keyshortcuts="+ ArrowRight"><span><svg class="icon"><use href="#i-plus"/></svg></span><span id="plusAction">提高亮度</span></button>
        </div>
        <p class="hint" id="hint">长按 MODE 0.8 秒校时</p>
      </section>
    </div>
    <footer>模拟输入<span>·</span>未接实物<span>·</span>仅当前页面</footer>
  </main>
</div>
<div class="toast" id="notice" role="status" aria-live="polite" hidden></div>
<dialog id="guide" aria-labelledby="guideTitle">
  <header><h2 id="guideTitle">操作说明</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <p>直接按设备上的三颗键，也可使用页面按钮或键盘。点屏幕看放大像素，点表盘下方的“串口”和“红外”体验外部控制。顶部图层按钮可切换设备外观。</p>
    <p id="boardHelp" hidden>在内置 PCB 图上，点 U6 温湿度、U7 气压、U9 日志、U4 时钟或 R19 光敏电阻可直达对应页面。U13 打开能源页，U14 查看现场记录，J5 或 U15 进入波形页。点右侧 J4 打开串口，点右下方 U10 打开红外遥控。点 SW4 会先显示重启选项。</p>
    <div class="keys"><kbd>−</kbd><span>或 ←</span><kbd>M</kbd><span>MODE</span><kbd>+</kbd><span>或 →</span></div>
    <h3>九个页面</h3>
    <p>短按 MODE 松手翻页，长按 0.8 秒执行当前页功能。编辑时，短按前进或保存，长按或按 Esc 取消。长按 − / + 可连续调整。30 秒无操作会退出编辑。</p>
    <dl class="manual">
      <dt>时钟</dt><dd>长按 MODE 先调时再调分，保存时秒归零。− / + 循环选择自动和 1–5 档。点时针、分针或秒针图例定位指针。</dd>
      <dt>计时</dt><dd>按 + 开始、暂停或继续，按 − 复位。就绪时按 − 切换专注和休息，长按 MODE 修改时长。离开本页会继续计时，到点后下一段等待手动开始。快进只改变倒计时速度。</dd>
      <dt>环境</dt><dd>− / + 在温度、相对湿度、气压之间切换。长按 MODE 切换摄氏与华氏。拖动滑块改变读数。“模拟输入”还能测试量程边界，以及温湿度校验失败和气压超限。灯环示值在刻度两端封顶。</dd>
      <dt>水平</dt><dd>拖动圆盘改变姿态，稳定后按 + 置零，按 − 恢复绝对值。长按 MODE 开启或关闭双击翻页。编辑时忽略轻敲。</dd>
      <dt>日志</dt><dd>− / + 改变间隔，长按 MODE 暂停或恢复。温湿度可用时每隔一段时间写一条，最多保留 496 条。“推进”用当前输入推进模拟时间，倒计时也会推进。点“查看记录”可切换温度、湿度和气压曲线。记录为空时，可生成 12 条随时间变化的示例。</dd>
      <dt>显示</dt><dd>− 切换灯环，+ 切换 OLED，长按 MODE 全部开启。关闭最后一项时自动启用另一项。</dd>
      <dt>能源</dt><dd>预设、滑块和故障选择会更改模拟寄存器。长按 MODE 清零本次净能耗。负功率会减少累计值。</dd>
      <dt>波形</dt><dd>选择“方波回环”“低通滤波”或“窄脉冲”一键采样。点按图线查看时刻与两路电压。− 换组率，+ 采样，长按 MODE 停止测试输出。</dd>
      <dt>现场</dt><dd>U14 独立记录电源与传感器快照。− / + 换秒数，长按 MODE 切换记录。12 秒实验会开启每秒记录，推进模拟时钟，然后持续记录。重启前等配置保存完成。</dd>
    </dl>
    <h3>提醒与夜间</h3>
    <p>页面初始静音，点击扬声器可开启白天到点的两声提示。模拟时钟 22:00 至次日 06:59，或开机后时间未知时，设备限至最低亮度并静音。正常提醒期间灯环的活动颜色通道上限从 8 降至 6。</p>
    <h3>预览范围</h3>
    <p>页面离线运行同源固件的可移植模块。初始时钟取自本机。本页的传感器、外设、串口和红外均由软件模拟，调整不会修改本机时间或接触实物。日志初始为空，关闭或刷新页面后本次数据清空。</p>
    <p>模拟器生成温湿度和气压数据帧，交由固件解码。重力、环境光和稳定按键由页面输入，省略机械触点和物理总线时序。快进时合并中间采样，浏览器后台运行可能跳帧。图像、亮度与提示音只供体验，时序、精度和功耗仍需实板验证。</p>
    <div class="scenario"><button class="textbtn" data-inputs>设置模拟输入</button><button class="textbtn" id="helpReset">模拟重新上电</button></div>
  </div>
</dialog>
<dialog id="inputs" aria-labelledby="inputsTitle">
  <header><h2 id="inputsTitle">模拟输入</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <p>可调整示例值或模拟断开。电脑和手机的传感器不会被读取。</p>
    <div class="inputRows">
      <label class="sensorLine"><span class="row">温度<output id="tempLabel"></output></span><input data-input="temp" aria-label="模拟温度" type="range" min="-400" max="1250" step="1"></label>
      <label class="sensorLine"><span class="row">相对湿度<output id="humLabel"></output></span><input data-input="hum" aria-label="模拟相对湿度" type="range" min="0" max="1000" step="1"></label>
      <label class="sensorLine"><span class="row">气压<output id="pressLabel"></output></span><input data-input="press" aria-label="模拟气压" type="range" min="3000" max="12500" step="1"></label>
      <label class="sensorLine"><span class="row">横滚<output id="rollLabel"></output></span><input data-input="roll" aria-label="模拟横滚" type="range" min="-450" max="450" step="1"></label>
      <label class="sensorLine"><span class="row">俯仰<output id="pitchLabel"></output></span><input data-input="pitch" aria-label="模拟俯仰" type="range" min="-450" max="450" step="1"></label>
    </div>
    <div class="deviceList">
      <button class="deviceToggle" data-sensor="sht" aria-pressed="true"><span>SHT40 · 温湿度</span><i class="switch"></i></button>
      <button class="deviceToggle" data-sensor="bmp" aria-pressed="true"><span>BMP581 · 气压</span><i class="switch"></i></button>
      <button class="deviceToggle" data-sensor="lis" aria-pressed="true"><span>LIS3DH · 重力</span><i class="switch"></i></button>
    </div>
    <details id="packets">
      <summary>查看模拟数据帧与故障测试</summary>
      <p>每次拖动都会生成新数据，供固件立即解码。下列为模拟的 I²C2 读取字节。地址用七位表示。</p>
      <div class="payload">
        <div class="row"><strong>U6 · SHT40</strong><span>0x44</span></div>
        <code id="packetSht"></code>
        <label class="clearBox"><input type="checkbox" id="crcError"> 模拟温度 CRC 错误</label>
        <p id="verdictSht"></p>
      </div>
      <div class="payload">
        <div class="row"><strong>U7 · BMP581</strong><span>0x46</span></div>
        <code id="packetBmp"></code>
        <label class="clearBox"><input type="checkbox" id="rangeError"> 模拟气压超量程</label>
        <p id="verdictBmp"></p>
      </div>
      <p>气压值按小端 Q18.6 读取。灯环的温度刻度为 −10 至 50 °C，气压刻度为 950 至 1050 hPa。超过刻度但在解码范围内时，OLED 和日志仍保留模拟读数。</p>
    </details>
    <details id="wirePanel">
      <summary>回放传感器启动顺序</summary>
      <p>这里用独立的固件实例，每毫秒调用一次传感器服务，回放前 128 ms。仅模拟 I²C2 设备回包，不包含实测波形和总线耗时。此处的异常测试不会改变时钟或日志。</p>
      <label for="wireCase">U7 气压计响应</label>
      <select id="wireCase">
        <option value="0">常规响应</option>
        <option value="1">数据就绪延迟</option>
        <option value="2">始终未就绪</option>
        <option value="3">芯片标识不匹配</option>
        <option value="4">中断输出状态异常</option>
      </select>
      <p id="wireResult" role="status"></p>
      <div class="wireStates"><span id="wireSht"></span><span id="wireBmp"></span><span id="wireLis"></span></div>
      <div id="wireLog" tabindex="0">
        <table aria-label="模拟 I²C2 设备读写记录">
          <thead><tr><th>ms</th><th>地址</th><th>操作与字节</th></tr></thead>
          <tbody id="wireData"></tbody>
        </table>
      </div>
      <p>W 表示主控发送，R 表示模拟设备返回。红色行标出通信失败或未通过固件检查的响应。</p>
    </details>
    <div class="row bottomline"><button id="defaultInputs" class="textbtn">恢复示例值</button><button class="solid close">完成</button></div>
  </div>
</dialog>
<dialog id="scopeDialog" aria-labelledby="scopeTitle" class="drawer labDrawer">
  <header><h2 id="scopeTitle">信号设置</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon"><use href="#i-x"/></svg></button></header>
  <div class="inside">
    <p>本页只操作虚拟 J5。选择回环，模拟 5 脚方波接 A，6 脚低通接 B。两种信号均由同一 PB1 产生。</p>
    <form id="setupScope">
      <div class="labFormRow"><label for="signalKind">接线</label><select id="signalKind"><option value="1">J5 回环</option><option value="0">双路直流输入</option></select></div>
      <div id="pwmSettings">
        <label class="labFormRow">PWM 频率 · Hz<input id="freq" type="number" min="1" max="20000" step="1" value="125" required></label>
        <label class="sensorLine"><span class="row">占空比<output id="pctLabel"></output></span><input type="range" id="percent" min="0" max="100" value="50"></label>
        <p>模拟 200 kΩ 输入负载和两级 RC 的周期稳态，忽略启动瞬态。关闭端口或切页不会自动关闭 PWM。</p>
      </div>
      <div id="dcSettings" hidden>
        <label class="sensorLine"><span class="row">A 电压<output id="dcALabel"></output></span><input type="range" id="dcA" min="0" max="5000" step="10"></label>
        <label class="sensorLine"><span class="row">B 电压<output id="dcBLabel"></output></span><input type="range" id="dcB" min="0" max="5000" step="10"></label>
        <p>直流模式会先关闭 PWM。实板输入仅限共地 0–5 V。</p>
      </div>
      <div class="labFormRow"><label for="sampleRate">采样组率</label><select id="sampleRate">
        <option value="100">100 组/秒</option><option value="500">500 组/秒</option>
        <option value="2000">2000 组/秒</option><option value="10000">10000 组/秒</option>
      </select></div>
      <div class="labFormRow"><label for="dmaCase">DMA 状态</label><select id="dmaCase">
        <option value="0">正常</option><option value="1">传输错误</option><option value="2">超时</option>
      </select></div>
      <p id="scopeCheck"></p>
      <div class="row labOps"><button class="labPrimary" type="submit" id="applyWave">应用并采样</button><button type="button" id="setupOff">关闭输出</button></div>
    </form>
  </div>
</dialog>
<dialog id="powerDialog" aria-labelledby="powerTitle" class="drawer labDrawer">
  <header><h2 id="powerTitle">调整模拟负载</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon"><use href="#i-x"/></svg></button></header>
  <div class="inside">
    <p>电压和电流来自手动输入。固件轮询 INA226 模拟寄存器，按 R29 为 100 mΩ 计算功率与净能耗。</p>
    <label class="sensorLine"><span class="row">负载侧总线<output id="virtualVLabel"></output></span><input type="range" min="4500" max="5250" step="5" id="virtualV"></label>
    <label class="sensorLine"><span class="row">分流电流<output id="virtualILabel"></output></span><input type="range" min="-100000" max="400000" step="500" id="virtualI"></label>
    <div class="labFormRow"><label for="powerCase">INA226 状态</label><select id="powerCase">
      <option value="0">正常</option><option value="1">失联</option><option value="2">正向饱和</option>
    </select></div>
    <div class="row powerDiag"><b id="modelLoad">—</b><span id="modelEnergy">—</span></div>
    <p>仅累计有效样本，故障期间暂停积分，恢复识别可能需要约 1 秒。负电流只用于符号测试，实板请勿反向供电。372 mA 是电流预算，实板峰值仍需测量。</p>
    <div class="row labOps"><button class="labPrimary close">返回能源页</button><button id="loadDefault">恢复常规负载</button></div>
  </div>
</dialog>
<dialog id="archiveDialog" aria-labelledby="archiveTitle" class="drawer labDrawer">
  <header><h2 id="archiveTitle">最近 24 条现场记录</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon"><use href="#i-x"/></svg></button></header>
  <div class="inside">
    <p>下表读取 U14 的有效记录，按最新在前排列。完整的电压、电流、温湿度、加速度等 20 列请导出 CSV。</p>
    <table class="archiveTable"><thead><tr><th>序号</th><th>功率 mW</th><th>净能耗 µWh</th><th>A 路 mV</th></tr></thead><tbody id="archiveRows"></tbody></table>
    <p id="archiveNote"></p>
    <p>12 秒实验会启用每秒记录并推进模拟时间。切页后继续记录，点击现场页的“暂停记录”可停止。模拟重新上电能保留已提交记录，刷新或关闭网页会清空本次数据。</p>
  </div>
</dialog>
<dialog id="serial" aria-labelledby="serialTitle" class="drawer">
  <header><h2 id="serialTitle">串口控制台</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <div class="row drawerMeta"><span>USART1 · 115200 · 8N1</span><span class="tag">本地模拟</span></div>
    <div class="term">
      <pre role="log" id="console" tabindex="0" aria-label="串口输出"></pre>
      <form id="command"><label for="line">›</label><input id="line" type="text" autocomplete="off" autocorrect="off" spellcheck="false" autocapitalize="characters" placeholder="输入命令，回车发送" aria-label="输入串口命令" maxlength="100"><button aria-label="发送"><svg class="icon" aria-hidden="true"><use href="#i-send"/></svg></button></form>
    </div>
    <div class="chips" id="presets"><button data-cmd="LAB">LAB</button><button data-cmd="WAVE">WAVE</button><button data-cmd="HISTORY 5">HISTORY 5</button><button data-cmd="PWM OFF">PWM OFF</button><button data-cmd="CANCEL">CANCEL</button><button data-cmd="HELP">HELP</button><button data-cmd="STATUS">STATUS</button><button data-cmd="PAGE AIR">PAGE AIR</button><button data-cmd="PAGE LEVEL">PAGE LEVEL</button><button data-cmd="CSV 5">CSV 5</button><button data-cmd="IR">IR</button></div>
    <div class="row bottomline"><button id="clearConsole" class="textbtn">清空窗口</button><button class="textbtn" id="openRemote">红外学习 <svg class="icon" aria-hidden="true"><use href="#i-next"/></svg></button></div>
    <p>命令交给本页固件处理，不访问本机串口。窗口只保留最后 120000 个字符，整片记录请在现场页导出。实板 J4 为 CH340N 串口，仍需通过 J1 给主板供电。</p>
  </div>
</dialog>
<dialog id="infrared" aria-labelledby="infraredTitle" class="drawer">
  <header><h2 id="infraredTitle">红外遥控</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <div class="row drawerMeta"><span>NEC · PA1</span><span class="tag">本地模拟</span></div>
    <p>先选择要学习的功能，再于 10 秒内点遥控器的任意示例键。学习完成后再点该键，即可执行对应操作。</p>
    <div class="learnList"><button data-learn="MODE"><span>切换页面</span><span id="irBind0">—</span></button><button data-learn="MINUS"><span>减键</span><span id="irBind1">—</span></button><button data-learn="PLUS"><span>加键</span><span id="irBind2">—</span></button><button data-learn="HOLD"><span>长按 MODE</span><span id="irBind3">—</span></button></div>
    <div id="learnMsg" role="status"></div>
    <div class="controller" aria-label="模拟遥控器">
      <div class="remoteLed"></div><span>ORBIT · IR</span>
      <div class="remotePad"><button data-ir="0">A</button><button data-ir="1">B</button><button data-ir="2">C</button><button data-ir="3">D</button></div>
    </div>
    <div class="row bottomline"><button id="clearIr" class="textbtn">清空映射</button><button id="returnSerial" class="textbtn">串口控制台 <svg class="icon" aria-hidden="true"><use href="#i-next"/></svg></button></div>
  </div>
</dialog>
<dialog id="history" aria-labelledby="historyTitle" class="history">
  <header><h2 id="historyTitle">环境记录</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <div class="row drawerMeta"><span id="historyCount"></span><button id="downloadCsv" class="textbtn"><svg class="icon" aria-hidden="true"><use href="#i-download"/></svg>下载 CSV</button></div>
    <p class="muted" id="historyBlurb">仅含本次会话写入的模拟数据。最新记录在前，断开的传感器留空。</p>
    <section id="tryLog" hidden aria-label="模拟环境变化">
      <h3>体验一段环境变化</h3>
      <p id="tryDescription"></p>
      <button id="tryRun" class="solid"><svg class="icon" aria-hidden="true"><use href="#i-play"/></svg>生成 12 条示例</button>
    </section>
    <section id="trend" hidden aria-label="环境记录趋势">
      <div class="seg" role="group" aria-label="选择历史指标">
        <button data-trace="0">温度</button>
        <button data-trace="1">湿度</button>
        <button data-trace="2">气压</button>
      </div>
      <div class="traceSummary"><strong id="traceValue"></strong><span id="traceStamp"></span></div>
      <div id="tracePlot">
        <div class="traceAxis"><span id="traceMax"></span><span id="traceMin"></span></div>
        <div id="traceSurface">
          <svg viewBox="0 0 560 130" preserveAspectRatio="none" aria-hidden="true">
            <path class="baseline" d="M0 5H560 M0 65H560 M0 125H560"/>
            <path id="tracePath"/>
          </svg>
          <i id="traceCursor"><i id="traceDot"></i></i>
          <span id="traceEmpty" hidden>该指标暂无数据</span>
          <input type="range" id="traceIndex" min="0" max="0" step="1" aria-label="按记录顺序查看读数">
        </div>
      </div>
      <div class="traceFoot"><span id="traceLegend"></span><button id="traceToRow" class="textbtn">定位记录 <svg class="icon" aria-hidden="true"><use href="#i-next"/></svg></button></div>
    </section>
    <div id="journalList" tabindex="0"></div><p id="historyNotice" role="status"></p>
  </div>
</dialog>
<dialog id="appearance" aria-labelledby="appearanceTitle">
  <header><h2 id="appearanceTitle">设备外观</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <div class="choices">
      <button id="coverChoice" aria-pressed="true"><svg class="icon" aria-hidden="true"><use href="#i-skin"/></svg>保护面板</button>
      <button id="pcbChoice" aria-pressed="false"><svg class="icon" aria-hidden="true"><use href="#i-chip"/></svg>PCB 正面</button>
    </div>
    <p id="faceDescription"></p>
    <details id="faceOptions"><summary>载入本地 PCB 底图</summary>
      <p>使用 J1 电源口朝上、直径 150 mm、灯环熄灭的正交俯视图。图片仅在本次页面内使用。</p>
      <input type="file" id="faceUpload" accept="image/png,image/jpeg,image/webp">
      <div class="alignment"><label>圆心 X · px<input type="number" min="1" step="any" id="alignX"></label><label>圆心 Y · px<input type="number" min="1" step="any" id="alignY"></label><label>板直径 · px<input type="number" min="1" step="any" id="alignD"></label></div>
      <label class="clearBox"><input type="checkbox" id="keepMargin"> 保留板外接头与透明边距</label>
      <div class="row bottomline"><button id="faceClear" class="textbtn">恢复内置外观</button><button id="faceAlign" class="solid">应用对齐</button></div>
    </details>
    <p id="faceError" role="status"></p>
  </div>
</dialog>
<dialog id="screenDialog" aria-labelledby="screenDialogTitle">
  <header><h2 id="screenDialogTitle">OLED 屏幕</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <div class="oledzoom"><canvas id="zoom" width="128" height="64" aria-label="OLED 像素预览"></canvas><span id="oledOff" hidden>屏幕已关闭</span></div>
    <div class="row zoom-info"><span>128 × 64 像素</span><span id="pixelInfo"></span></div>
    <p>高对比度预览。可用键盘或下方按键继续操作。</p>
    <div class="miniKeys"><button data-key="minus">−</button><button data-key="mode">MODE</button><button data-key="plus">+</button></div>
  </div>
</dialog>
<dialog id="resetDialog" aria-labelledby="resetDialogTitle" class="confirm">
  <header><h2 id="resetDialogTitle">模拟重新上电</h2><button class="iconbtn close" aria-label="关闭"><svg class="icon" aria-hidden="true"><use href="#i-x"/></svg></button></header>
  <div class="inside">

    <p>重新启动会中止倒计时。<span id="restartState"></span></p>
    <div class="resetChoices"><button id="confirmReset" class="solid">本机时间启动</button><button id="lost">RTC 失联启动</button><button id="unset">时间未设启动</button></div>
    <p>异常启动时先从 12:00 运行，校时前限亮静音。RTC 失联时校时只在本次模拟开机有效。</p>
    <label class="clearBox"><input type="checkbox" id="blankMemory"> 同时清空本次模拟存储</label>
  </div>
</dialog>
<p class="loadError" id="loadError" hidden></p>
<noscript>本页需要启用 JavaScript 和 WebAssembly，请在现代浏览器中打开。</noscript>
<script type="application/json" id="boardConfig">/*BOARD*/</script>
<script type="application/octet-stream" id="firmware">/*PROWASM*/</script>
<script>
'use strict';
try {
(() => {
/*JS*/
})();
} catch (err) {
  const warning = document.getElementById('loadError');
  warning.textContent = '演示未能启动。请使用支持 WebAssembly 的现代浏览器直接打开完整 HTML 文件。';
  warning.hidden = false;
  console.error(err);
}
</script>
</body>
</html>
