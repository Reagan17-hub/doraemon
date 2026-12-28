const {chromium}=require('playwright-core'),fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url'),assert=require('node:assert/strict');
const source=process.env.ORBIT_PAGE,url=pathToFileURL(source).href;
const exe=process.env.ORBIT_BROWSER;
const head=fs.readFileSync(path.join(__dirname,'full.txt'),'ascii').split("\r\n")[0];
const good="0,2028-02-29,12:00:00,OK,25.00,50.00,101320,-10,966,259,0";
const badlogs=[
 "truncated",head+"\n\n"+good,head+"\n"+good+"\nEND 0",head+"\n"+good+"\n"+good,
 head+"\n"+good.replace("2028","2027"),head+"\n"+good.replace("02-29","13-01"),
 head+"\n"+good.replace("12:00","24:00"),head+"\n"+good.replace("OK","UNSET"),
 head+"\n"+good.replace("-10",""),head+"\n"+good.replace("-10","=A1"),
 head+"\n"+good.replace("101320","29999"),head+"\n"+good.replace("101320","125001"),
 head+"\n"+good.replace("25.00","125.01"),head+"\n"+good.replace("50.00","-1.01"),
 head+"\n"+good.replace("259,0","259,4096"),head+"\n"+good.replace("966","2049"),
 head+"\n"+good.replace(/^0/,"4294967296"),head+"\n"+good.replace("25.00","Infinity"),
 head+"\n"+good.replace("-10","<img>"),head+"\n"+good.replace("-10","-10.1"),
 head+"\n"+good+",",head+"\n"+good.replace("OK","GREAT"),
 head+"\n"+good.replace("101320","30000;"),head+"\n"+good.replace("02-29","02-30"),
 head+"\n"+good.replace("12:00:00",""),head+"\n"+good.replace("12:00:00","11:60:00"),
 head+"\n"+good.replace(/^0/,"15")+"\n"+good,
 head+"\n"+Array.from({length:497},(_,n)=>good.replace(/^0/,n)).join("\n"),
 "Z".repeat(132000)
];
const edge=[head,"4294967294,2028-02-29,23:59:58,OK,-40.00,0.00,30000,-2048,2048,0,4095",
    "4294967295,2028-02-29,23:59:59,OK,125.00,100.00,125000,1,-1,0,0",
    "0,,,UNSET,0.00,100.00,,,,,", "1,,11:21:43,LOST,78.01,94.00,29999,0,1,2,".replace("29999","125000")];
(async()=>{
    const b=await chromium.launch({headless:true,executablePath:exe,args:['--disable-background-networking','--no-first-run']});
    const p=await b.newPage({viewport:{width:1200,height:850}});
    p.setDefaultTimeout(4000);
    const errors=[];
    p.on("request",r=>{if(!/^(?:file|data|blob):/.test(r.url()))errors.push(r.url())});
    p.on("pageerror",e=>errors.push(e.message));
    p.on("console",m=>{if(m.type()==="error")errors.push(m.text())});
    const by=id=>p.locator("#"+id),get=id=>by(id).textContent(),click=id=>by(id).click();
    const upload=async (text,name="test.csv")=>{
        await by("file").setInputFiles({name,mimeType:"text/csv",buffer:Buffer.from(text)});
        await p.waitForFunction(()=>!document.querySelector("#open").disabled);
    };
    const geometry=()=>{
        const e=[];
        if(document.documentElement.scrollWidth>innerWidth+1)e.push('scrollW');
        for(const chart of document.querySelectorAll('.track')){
            const bounds=chart.querySelector('.trace').getBoundingClientRect();
            if(chart.querySelector('.trace').innerHTML.match(/Infinity|NaN|undefined/))e.push('NaN');
            for(const t of chart.querySelectorAll(".statValue,.unit,.extrema")){
                if(t.getBoundingClientRect().right>bounds.left+1)e.push("overlap "+t.innerText);
            }
        }
        return e;
    };
    try{
        await p.addInitScript(()=>{Object.defineProperty(navigator,'serial',{value:undefined})});
        await p.goto(url+"#env");
        await click("connect");assert.ok(await by('helpDialog').isVisible());
        await p.keyboard.press("Escape");
        for(const input of badlogs){
            await upload(input);
            assert.equal(await by('notice').getAttribute('data-tone'),'error',input.slice(-80));
            assert.equal(await get("rowsCount"),"192 条记录");
        }
        await upload("\ufeff"+edge.join("\r\n")+"\r\nEND 4\r\n","示例 # & <img onerror=x>.csv");
        assert.equal((await get("fileName")),"示例 # & <img onerror=x>.csv");
        assert.equal(await get("rowsCount"),"4 条记录");
        assert.ok(await by("six").isDisabled()&&await by("day").isDisabled());
        assert.ok(await by("fallback").isVisible());
        assert.equal(await get("p-num"),"1250.0");
        const widths=[284,320,346,366,390,466,821,839,950,1310,1760];
        for(const width of widths){
            await p.setViewportSize({width,height:895});
            await p.waitForTimeout(90);
            await by("hit").press("Home");assert.equal(await get("p-num"),"300.0");
            assert.deepEqual(await p.evaluate(geometry),[],"width "+width);
            await by("hit").press("ArrowRight");assert.equal(await get("t-num"),"125.00");
            assert.deepEqual(await p.evaluate(geometry),[],"width "+width);
        }
        await click("next");assert.equal(await get("p-num"),"—");
        await click("viewTable");assert.equal(await p.locator("#tbody tr").count(),4);
        await upload(head+"\n"+good.replace("101320","")+"\n");
        assert.equal(await get("p-num"),"—");assert.equal(await get("rowsCount"),"1 条记录");
        assert.ok(await by("next").isDisabled()&&await by("prev").isDisabled());
        assert.deepEqual(await p.evaluate(geometry),[]);
        await upload(head+"\nEND 0");
        assert.ok(await by("empty").isVisible());assert.ok(await by("save").isDisabled());
        await upload(head+"\n"+good+"\n"+good.replace(/^0/,"1"));
        assert.ok(await by("fallback").isVisible());
        await click("demo");
        await by("hit").press("End");
        const moved=await p.evaluate(data=>{
            let d=new DataTransfer();
            d.items.add(new File([data],"drop.csv",{type:"text/csv"}));
            for(const type of ["dragenter","dragover","drop"])window.dispatchEvent(new DragEvent(type,{dataTransfer:d}));
            return document.querySelector("#cover").hidden;
        },head+"\n"+good+"\nEND 1");
        assert.ok(moved);
        await p.waitForFunction(()=>document.querySelector("#fileName").textContent==="drop.csv");
        assert.equal(await get("adc"),"0");
        await upload(fs.readFileSync(path.join(__dirname,"full.txt"),"ascii"));
        await click("viewTable");await p.waitForTimeout(120);
        await require('./snap.cjs')(p,{path:path.join(__dirname,"table.png"),fullPage:true});
        await click("viewPlot");await p.waitForTimeout(70);
        const hit=await by("hit").boundingBox();
        await p.mouse.move(hit.x+1,hit.y+15);await p.waitForTimeout(80);
        assert.match(await get("idText"),/^#[1-2]$/);
        await p.mouse.move(hit.x+hit.width-1,hit.y+15);await p.waitForTimeout(80);
        assert.match(await get("idText"),/^#49[56]$/);
        assert.deepEqual(errors,[]);
        console.log('PASS log checks',badlogs.length,'invalid inputs rejected,',widths.length,'adversarial widths, rollover, invalid RTC, missing, no Web Serial, drop, cursor');
        fs.writeFileSync(path.join(__dirname,"import-report.json"),JSON.stringify({invalid:badlogs.length,widths,accepted:true,external_requests:0}));
    }catch(e){
        await require('./snap.cjs')(p,{path:path.join(__dirname,"bad-logs.png"),fullPage:true});
        console.error(await get("noticeText"));throw e;
    }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});