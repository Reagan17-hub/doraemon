'use strict';
const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const source=process.env.ORBIT_PAGE;
const html=require('node:url').pathToFileURL(source).href;
const exe=process.env.ORBIT_BROWSER;
const base=process.env.ORBIT_RELEASE;
const read=n=>fs.readFileSync(path.join(__dirname,n));
const bin=fs.readFileSync(path.join(base,'orbit-lab.bin')),elf=fs.readFileSync(path.join(base,'orbit-lab.elf'));
const digest=f=>crypto.createHash('sha256').update(f).digest('hex');
const cmdLog=[],exceptions=[],report={console:digest(fs.readFileSync(source)),firmware:digest(bin)};
const full=read('full.txt').toString('ascii');
const save=(p,n)=>require('./snap.cjs')(p,{path:path.join(__dirname,n+'.png'),fullPage:true});
const WIDTHS=[1600,1440,1270,1161,1160,1040,980,939,899,821,820,768,691,646,645,540,466,465,390,370,320,284];
async function stub({mode}){
    function set(o,k,v){Object.defineProperty(o,k,{value:v,configurable:true})}
    if(mode==='none'){set(navigator,'serial',undefined);return}
    window.qa={shock:"",closed:0,selected:0,writes:[],fragments:0,op:0};
    const q=window.qa;
    const serial=new EventTarget();
    serial.requestPort=async()=>{
        ++q.selected;
        if(q.shock==="denied")throw new DOMException("denied","NotFoundError");
        let rx;
        let running;
        let flush;
        const port={
            async open(opts){
                q.opts=opts;
                port.readable=new ReadableStream({start(c){rx=c}});
                q.detach=()=>rx.close();
                port.writable=new WritableStream({async write(chunk){
                    const command=new TextDecoder().decode(chunk);
                    q.writes.push(command);
                    const text=await window.__bridge(command,q.shock);
                    if(q.shock==="silence")return;
                    const reply=q.shock==="badID"?"OK BAD_BOARD\r\n":q.shock==="badEnd"&&command.startsWith("CSV")?text.replace(/END \d+/,"END 987"):text;
                    const raw=(new TextEncoder()).encode(reply);
                    let n=0;
                    const sizes=[1,5,2,129,8,3,22,269,79,337,2];
                    let i=0;
                    if(command.startsWith("CANCEL")){clearTimeout(running);if(flush)flush();flush=null;++q.op}
                    const seq=++q.op;
                    function push(){
                        if(seq!==q.op)return;
                        const m=sizes[i++%sizes.length];
                        rx.enqueue(raw.slice(n,n+m));
                        ++q.fragments;
                        n+=m;
                    }
                    if(q.shock==="slow"&&command.startsWith("CSV")){
                        flush=()=>{while(n<raw.length)push()};
                        const release=()=>{push();if(seq===q.op&&n<raw.length)running=setTimeout(release,7)};
                        release();
                    }else while(n<raw.length)push();
                }});
            },
            async close(){
                clearTimeout(running);
                q.released=!port.writable.locked&&!port.readable.locked;
                q.closed++;++q.op;
            }
        };
        return port;
    };
    set(navigator,"serial",serial);
}
function geometry(){
    const errors=[];
    function test(x,what){if(!x)errors.push(what)}
    test(document.documentElement.scrollWidth<=innerWidth+1,"viewport");
    for (const q of document.querySelectorAll("dialog[open],.deviceRead,.cursorMeta,.track,.chartTop,.summary,.setting,.dialogActions,.topLine,.step,.notice,.switches,.settingsTabs")){
        test(q.scrollWidth<=q.clientWidth+2,q.className+" "+q.scrollWidth+"/"+q.clientWidth);
    }
    const axis=[...document.querySelectorAll("#axis text")].map(t=>t.getBoundingClientRect());
    axis.forEach((r,i)=>{if(i) test(axis[i-1].right<r.left+1,"xtick "+i)});
    for(const tr of document.querySelectorAll(".track")){
        const extent=tr.getBoundingClientRect(),diagram=tr.querySelector(".trace").getBoundingClientRect();
        test(diagram.bottom<=extent.bottom+.5,"trace vertical overflow");
        for(const tag of tr.querySelectorAll(".statValue,.unit,.extrema")){
            test(tag.getBoundingClientRect().right<=diagram.left+1,"value overlaps plot: "+tag.textContent);
        }
    }
    return errors;
}
(async()=>{
    const {Model,symbols,factory}=require('./browser-model.cjs');
    const uc=await factory();
    const model=new Model(uc,bin,symbols(elf),'pro',62);
    model.aux.ee=Buffer.from(read("memory.bin"));
    for(let i=0;i<1400;++i)model.step(0);
    const request=(command,shock)=>{
        assert.match(command,/^[A-Z0-9 :-]{1,79}\r\n$/);
        command=command.trim();
        cmdLog.push(command);
        let text=model.command(command);
        for(let k=0;k<1700&&command.startsWith("CSV")&&!text.includes("END ")&&!text.includes("ERR ");++k){
            model.step(0);
            if(k%8===0)text+=model.drain();
            if(shock==="slow"&&text.length>2800)break;
        }
        assert.ok(text.endsWith("\r\n"),"incomplete reply "+command);
        if(command==="CSV"){
            if(shock==="slow"){assert.ok(text.length<full.length&&full.startsWith(text)&&!text.includes("END "))}
            else assert.equal(text,full);
        }
        console.log(command,'=>',text.slice(0,50).trim(),text.length);
        return text;
    };
    const browser=await chromium.launch({headless:true,executablePath:exe,args:['--no-first-run','--disable-background-networking']});
    report.browser=browser.version();
    const p=await browser.newPage({viewport:{width:1440,height:940},acceptDownloads:true});
    p.on('pageerror',e=>{exceptions.push(e.message);console.log('BROWSER ERROR',e.message)});
    p.on('console',m=>{if(m.type()==='error'){exceptions.push(m.text());console.error(m.text())}});
    p.on('request',r=>{if(!/^(?:file|blob|data):/.test(r.url()))exceptions.push('network '+r.url())});
    p.setDefaultTimeout(6000);
    await p.addInitScript(stub,{mode:'serial'});
    await p.exposeFunction('__bridge',request);
    const loc=id=>p.locator('#'+id);
    const str=id=>loc(id).textContent();
    const click=id=>loc(id).click();
    const wait=async id=>p.waitForFunction(k=>!document.getElementById(k).disabled,id);
    const state=phase=>p.waitForFunction(v=>document.getElementById("state").dataset.phase===v,phase);
    const shock=name=>p.evaluate(v=>{window.qa.shock=v},name);
    const check=async label=>assert.deepEqual(await p.evaluate(geometry),[],label);
    const resize=async(width,height)=>{await p.setViewportSize({width,height});await p.waitForTimeout(80)};
    const dl=async()=>{
        const got=p.waitForEvent('download');
        await click('save');
        const download=await got;
        return [download.suggestedFilename(),fs.readFileSync(await download.path(),"ascii")];
    };
    try{
        await p.goto(html+"#env");
        assert.equal(await str('t-num'),'23.64');
        assert.equal(await str('p-num'),'1013.2');
        await check('initial');await save(p,'overview');
        for(const w of WIDTHS){await resize(w,830);await check('demo '+w)}
        report.widths=WIDTHS;
        await resize(390,844);await save(p,'mobile');
        await resize(1440,940);
        await click("day"); assert.equal(await str("rowsCount"),"96 / 192 条记录");
        await click("six"); assert.equal(await str("rowsCount"),"24 / 192 条记录");
        await click("prev");assert.equal(await str("idText"),"#495");
        await loc("hit").press("Home");assert.equal(await str("idText"),"#473");
        await loc("hit").press("ArrowRight");assert.equal(await str("idText"),"#474");
        await click("latest");assert.equal(await str("idText"),"#496");
        await click("viewTable");
        assert.equal(await str("tableMeta"),"13–24 / 24 条");
        await click("backPage");assert.equal(await str("tableMeta"),"1–12 / 24 条");
        await p.locator("#tbody tr:first-child button").click();assert.equal(await str("idText"),"#473");
        const [demoFile,demo]=await dl();
        assert.match(demoFile,/demo.+192\.csv$/);assert.equal(demo,read('demo.txt').toString('ascii').replace("END 192\r\n",""));
        await click("all");
        await shock("denied");await click("connect");await state("off");
        assert.equal(cmdLog.length,0);
        await shock("badID");await click("connect");await state("off");
        await p.waitForFunction(()=>window.qa.closed===1);
        assert.ok(await p.evaluate(()=>window.qa.released));
        assert.equal(cmdLog.at(-1),"STATUS");
        await shock("");await click("start");await state("ready");
        assert.deepEqual(await p.evaluate(()=>window.qa.opts),{baudRate:115200,dataBits:8,stopBits:1,parity:"none",flowControl:"none",bufferSize:8192});
        assert.equal(await str("capMeta"),"496 / 496");
        assert.match(await str("clockGrid"),/1006\.5 hPa/);
        assert.equal(await str("source"),"内置示例");
        await click("dismiss");
        await click("read");
        await wait("refresh");
        assert.equal(await str("source"),"板载日志");
        assert.equal(await str("rowsCount"),"496 条记录");
        const [boardFile,board]=await dl();
        assert.match(boardFile,/board.+496\.csv$/);assert.equal(board,full.replace("END 496\r\n",""));
        report.csv_sha256=digest(board);report.csv_count=496;report.csv_uart_bytes=full.length;
        await click("dismiss");await save(p,"linked");
        for(const w of WIDTHS){await resize(w,905);await check("linked "+w)}
        await resize(390,865);await save(p,'connected-mobile');await click("detail");await check("details");
        assert.match(await str("raw"),/PA=100653/);
        await p.locator("#detailDialog button.close").first().click();
        await resize(1440,940);
        await click("sync");await loc('useNow').uncheck();
        await loc('timeValue').fill("2028-02-29T10:09:36");await click('writeTime');
        await p.waitForFunction(()=>!document.querySelector('#timeDialog').open);
        assert.equal(await str("clockDate"),"2028-02-29");
        const command=async(selector,expect)=>{
            const n=cmdLog.length;
            await p.locator(selector).click();
            await wait('ctlRefresh');assert.ok(cmdLog.slice(n).includes(expect),"not sent "+expect);
        };
        await click("control");
        await command("[data-cmd='VIEW PRESS']","VIEW PRESS");
        await loc('unit').selectOption("F");await wait('ctlRefresh');
        await loc('light').selectOption("3");await wait('ctlRefresh');
        assert.match(await str("raw"),/LIGHT=3 .*UNIT=F/);
        await command("#ring","RING OFF");
        await command("#oled","OLED OFF");
        assert.match(await str("reply"),/先打开另一种输出/);
        await command("#ring","RING ON");
        await save(p,"controls");
        await p.locator("[data-tab=timer]").click();await loc("focus").fill("34");await loc("rest").fill("6");
        await command("#duration","TIMER 34 6");await command("#begin","START");
        await command("#pause","PAUSE");await command("[data-cmd='RESET']","RESET");
        await command("#changePeriod","NEXT");
        assert.match(await str("timerText"),/休息.*06:00/);
        await p.locator("[data-tab=sample]").click();
        await command("#zero","ZERO");
        await command("#tap","TAP ON");
        await loc("interval").selectOption("30");await wait("ctlRefresh");
        await command("#logging","LOG OFF");
        assert.match(await str("raw"),/ZERO=ON TAP=ON .*LOG=OFF,30,496/);
        await p.locator("[data-tab=ir]").click();await wait("ctlRefresh");
        await command("[data-cmd='LEARN MODE']","LEARN MODE");
        model.ir([0,255,0x45,0xba]);
        await command("#readIR","IR");
        assert.match(await str("codes"),/00FF45BA/);
        await click("askClear");await command("#clearIR","IR CLEAR");
        assert.match(await str("codes"),/中键未绑定/);
        for(const w of [320,390,790,1280]){
            await resize(w,745);
            for(const t of ["face","timer","sample","ir"]) {
                await p.locator("[data-tab="+t+"]").click();
                await wait("ctlRefresh");
                await check("controls "+t+" "+w);
            }
        }
        await p.locator("#controlDialog .close").first().click();
        await loc("readKind").selectOption("24");
        await click("read");await wait("refresh");assert.equal(await str("rowsCount"),"24 条记录");
        await shock("slow");await loc("readKind").selectOption("496");
        await click("read");await loc("cancel").waitFor({state:"visible"});await click("cancel");await wait("refresh");
        assert.match(await str("noticeText"),/已取消/);assert.equal(await str("rowsCount"),"24 条记录");
        await shock("");await click("refresh");await wait("refresh");
        await shock("badEnd");await click("read");await state("off");
        assert.equal(await str("rowsCount"),"24 条记录");
        await shock("");await click("connect");await state("ready");await p.evaluate(()=>window.qa.detach());await state("off");
        await click("connect");await state("ready");await click("connect");await state("off");
        assert.ok(await p.evaluate(()=>window.qa.released));
        assert.equal(await str("rowsCount"),"24 条记录");
        report.port=await p.evaluate(()=>({selected:window.qa.selected,closed:window.qa.closed,fragments:window.qa.fragments}));
        report.commands=cmdLog;
        assert.deepEqual(exceptions,[]);
        report.passed=true;
        fs.writeFileSync(path.join(__dirname,'checks.json'),JSON.stringify(report,null,2));
        console.log("PASS console E2E",report.port,report.firmware,report.console);
    }catch(e){
        console.log('LAST',cmdLog.slice(-5));console.log('NOTICE',await str('noticeText'),'REPLY',await str('reply'));
        await save(p,'verify-failed');throw e;
    }finally{model.close();await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
