"""Offline reproducibility and rejection checks. No board, network or serial I/O."""
from __future__ import annotations

import base64
from hashlib import sha256 as digest
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from urllib.parse import urlsplit,unquote

sys.dont_write_bytecode = True

from board import HOME, ROOT, PAGES, sha256
from diagnose import collect, files, publish
from evidence import BOARD, NETS, HEADERS, read_capture
from guide import assets
from waveform import analyse

SAMPLES = HOME / "samples"
REFERENCE = (SAMPLES/"reference.txt").read_text("utf8").splitlines()
PRO = next(s for s in REFERENCE if s.startswith("OK PRO "))
LAB = next(s for s in reversed(REFERENCE) if s.startswith("OK LAB "))
IR = next(s for s in REFERENCE if s.startswith("OK IR "))
WAVE = (SAMPLES/"synthetic-wave.csv").read_text("utf8").splitlines()
LOG = (SAMPLES/"synthetic-history.csv").read_text("utf8").splitlines()
ENV = (SAMPLES/"synthetic-environment.csv").read_text("utf8").splitlines()


def changed(s, **kwargs):
    for key,value in kwargs.items():
        s,n = re.subn(rf" {key}=[^ ]+",f" {key}={value}",s)
        if n != 1:
            raise AssertionError(key)
    return s


def codes(result):
    return {m["code"] for m in result["findings"]}


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets, self.ids = [], set()

    def handle_starttag(self, tag, attrs):
        fields=dict(attrs)
        if "id" in fields:
            if fields["id"] in self.ids:
                raise AssertionError("duplicate HTML id")
            self.ids.add(fields["id"])
        if "href" in fields:
            self.targets.append(fields["href"])
        if "src" in fields:
            raise AssertionError("external asset dependency")


class Review(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix="orbit-review-")
        self.addCleanup(temp.cleanup)
        self.dir=Path(temp.name)
        self.raw=self.dir/"raw.log"

    def parse(self,rows,*,csv=False,loop=None):
        p=self.dir/("trace.csv" if csv else "trace.log")
        body="\n".join(rows)+"\n"
        p.write_bytes(body.encode("utf8"))
        return read_capture(p,loop)

    def test_01_map_and_nine_pages(self):
        self.assertEqual((len(BOARD["refs"]),len(BOARD["items"]),len(NETS)), (255,49,123))
        self.assertEqual(sum(len(p["pins"]) for p in BOARD["refs"].values()),805)
        self.assertEqual(BOARD["refs"]["U13"]["code"],"C49851")
        self.assertEqual(BOARD["refs"]["U14"]["code"],"C97521")
        self.assertEqual(BOARD["refs"]["U15"]["code"],"C7377")
        self.assertEqual(len(PAGES),9)
        r=collect([SAMPLES/"reference.txt"],[125,50])
        self.assertIsNone(r["hardware_verdict"])
        self.assertTrue(r["non_certifying"])
        self.assertEqual(r["provenance"],"simulation")
        self.assertEqual(set(r["files"][0]["pages"]),set(PAGES))
        self.assertEqual(r["counts"]["status_pages"],9)
        self.assertEqual(r["counts"]["usable_rows"],143)
        self.assertEqual(r["findings_by_level"],dict(attention=0,review=0,note=1))
        self.assertIn("wave.closer_to_direct",codes(r["files"][0]))
        wave=r["files"][0]["blocks"][0]["wave"]
        self.assertLess(wave["direct_mae_mv"],5)
        self.assertGreater(wave["swapped_mae_mv"],500)

    def test_02_faults_and_physical_sites(self):
        r=read_capture(SAMPLES/"faults.txt",(125,50))
        self.assertTrue({"meter.lost","meter.sat","scope.fail","i2c2.cluster",
                         "wave.swapped","rtc.LOST","config.pending","uart.SCOPE"} <= codes(r))
        wave=r["blocks"][0]["wave"]
        self.assertLess(wave["swapped_mae_mv"],20)
        self.assertEqual(r["blocks"][1]["missing"]["meter"],5)
        self.assertEqual(r["blocks"][1]["longest_missing"]["meter"],5)
        self.assertEqual(r["blocks"][1]["power_mw"]["available"],2)
        self.assertEqual(r["blocks"][1]["power_mw"]["mean"],-125)
        findings={m["code"]:m for m in r["findings"]}
        self.assertIn("U13.10",findings["meter.sat"]["pins"]["IS_P"])
        self.assertIn("R29.2",findings["meter.sat"]["pins"]["V5P"])
        changes=[(x['field'],x['previous'],x['current']) for x in r['transitions']]
        self.assertIn(('LAB.INA','SAT','OK'),changes)
        self.assertIn(('LAB.SCOPE','FAIL','READY'),changes)
        self.assertIn(('LAB.PWM','125,50','OFF'),changes)
        self.assertIn("J5.5",findings["wave.swapped"]["pins"]["SQUARE"])

    def test_03_alias_suppression(self):
        r=read_capture(SAMPLES/"alias.txt",(9750,50))
        w=r["blocks"][0]["wave"]
        self.assertEqual(w["interpretation"],"alias")
        self.assertAlmostEqual(w["fold_hz"],249.8477,places=3)
        self.assertNotIn("direct_mae_mv",w)
        for preset,expect in [((1000,50),"alias"),((2000,50),"alias"),
                              ((1,50),"sparse"),((125,1),"sparse"),((10,100),"constant"),
                              ((125,0),"constant"),(None,"not_declared"),((125,50),"deviation")]:
            with self.subTest(preset=preset):
                self.assertEqual(analyse([(1000,1000)]*128,500,preset)["interpretation"],expect)
        w=read_capture(SAMPLES/"reference.txt")["blocks"][0]["wave"]
        self.assertEqual(w["interpretation"],"not_declared")
        blocked=self.parse([changed(PRO,PLL="FAIL"),*WAVE,"END 128"],loop=(125,50))
        self.assertEqual(blocked["blocks"][0]["wave"]["interpretation"],"clock_uncertain")

    def test_04_pro_contract(self):
        r=self.parse([changed(PRO,RTC="LOST",PANEL="LOST",ADC="-",DMA="FAIL",PA="-",MEM="LOST",DIRTY="1"),
                      changed(PRO,SKIP="2",CAP="494",DEG10="-"),
                      changed(PRO,RTC="SOFT",DATE="-"),
                      changed(PRO,RTC="UNSET",DATE="-",TIME="-",LEVEL="1"),
                      changed(PRO,MEM="HOLD",CAP="1",SKIP="495",LOG="OFF,1,1"),
                      changed(PRO,MEM="ERROR"),changed(PRO,MEM="SCAN")])
        self.assertTrue({"i2c1.lost","i2c2.cluster","light.missing","display.timing","eeprom.skip",
                         "pose.angle","rtc.SOFT","rtc.UNSET","eeprom.HOLD","eeprom.ERROR","eeprom.SCAN"}<=codes(r))
        self.assertNotIn("config.pending",codes(r))
        self.assertFalse(any(k.startswith("format.") for k in codes(r)))
        for fields in [dict(PAGE="WRONG"),dict(TEMP_C="125.01"),dict(RH_PCT="-"),
                       dict(MG="0,0"),dict(MEM="BAD"),dict(TIME="25:00:00"),
                       dict(TIMER="FOCUS,READY,5,10"),dict(ADC="65535"),dict(LIGHT="0")]:
            with self.subTest(fields=fields):
                s=self.parse([changed(PRO,**fields)])
                self.assertNotIn("PRO",s["latest"])
                self.assertIn("format.PRO",codes(s))
        for changes,key in [(dict(RING="OFF",OLED="OFF"),"display"),(dict(TIME="22:30:10",LEVEL="5"),"level"),
                            (dict(CAP="450",SKIP="2"),"memory"),(dict(TIMER="FOCUS,READY,500,5,2"),"timer")]:
            self.assertIn("format."+key,codes(self.parse([changed(PRO,**changes)])))

    def test_05_lab_contract_and_storage(self):
        variants = [(dict(NOR="READY",ID="FFFFFF"),"nor.id"),
                    (dict(COUNT="258049"),"nor.capacity"), (dict(CAP="2048"),"nor.capacity"),
                    (dict(NOR="FOREIGN",BAD="150"),"nor.FOREIGN"), (dict(NOR="ERROR"),"nor.ERROR"),
                    (dict(NOR="LOST",ID="000000"),"nor.id"), (dict(NOR="SCAN",ID="000000"),"nor.SCAN"),
                    (dict(BAD="4096"),"nor.isolated"),(dict(DROP="220"),"nor.drop"),
                    (dict(INA="SAT"),"format.ina_tuple"),(dict(UA="23",MW="0"),"meter.scale"),
                    (dict(UA="400000",MW="1992"),"meter.budget"),(dict(MV="4200",MW="510"),"meter.bus"),
                    (dict(OVF="1",UWH="2147483647"),"meter.capped"),(dict(OVF="1"),"format.cap"),
                    (dict(A_MV="-"),"format.pair"),(dict(A_MV="-",B_MV="-"),"probe.missing"),
                    (dict(B_MV="6001"),"probe.outside"), (dict(PWM="1000,0"),"pwm.requested"),
                    (dict(SCOPE="EMPTY",N="128"),"format.scope")]
        for pair,expected in variants:
            with self.subTest(pair=pair):
                s=self.parse([changed(LAB,**pair)])
                self.assertIn(expected,codes(s))
        for pair in [dict(MV="NaN"),dict(UA="1e2"),dict(ID="ABC"),dict(N="129"),
                     dict(RATE="125"),dict(BAD="4097"),dict(PWM="0,0"),dict(STORE="OFF,0")]:
            with self.subTest(pair=pair):
                s=self.parse([changed(LAB,**pair)])
                self.assertIn("format.LAB",codes(s))
        self.assertNotIn("nor.id",codes(self.parse([changed(LAB,NOR="SCAN",ID="000000")])))
        self.assertNotIn("pwm.requested",codes(self.parse([changed(LAB,PWM="500,50"),LAB])))

    def test_06_wave_integrity(self):
        for rows in [WAVE, WAVE+["END 127"], WAVE[:-1]+["END 127"], WAVE+["ERR NOR"],
                     WAVE[:100]+["OK CANCEL"],WAVE[:40]+[WAVE[1]]+WAVE[41:]+["END 128"]]:
            r=self.parse(rows)
            self.assertEqual(r["blocks"],[])
            self.assertIn("block.rejected.WAVE",codes(r))
        for col,new in [(0,"-1"),(1,"230"),(2,"5000"),(3,"-1"),(4,"1234"),(5,"1e3")]:
            f=WAVE[7].split(",")
            f[col]=new
            r=self.parse(WAVE[:7]+[",".join(f)]+WAVE[8:],csv=True)
            self.assertIn("block.rejected.WAVE",codes(r))
        self.assertEqual(self.parse(WAVE,csv=True)["blocks"][0]["framing"],"csv_without_end")
        self.assertEqual(self.parse([*WAVE,"END 128"])["blocks"][0]["framing"],"verified_end")
        self.assertIn("format.orphan",codes(self.parse([PRO,WAVE[1]])))

    def test_07_log_integrity(self):
        def log(ids):
            return [LOG[0]]+[str(n)+","+LOG[1].split(",",1)[1] for n in ids]
        seq=log([4294967294,4294967295,0,1])
        b=self.parse(seq,csv=True)["blocks"][0]
        self.assertEqual((b["sequence_wraps"],b["sequence_gaps"]),(1,0))
        self.assertEqual(self.parse(log([2,2]),csv=True)["blocks"],[])
        self.assertEqual(self.parse(log([5,2]),csv=True)["blocks"],[])
        self.assertEqual(self.parse(log([2,4])+["END 2"])["blocks"],[])
        self.assertIn("log.gaps.HISTORY",codes(self.parse(log([1,3]),csv=True)))
        for col,new in [(3,"UNSET"),(4,"-1"),(6,"100.01"),(7,"1"),(9,""),(12,""),
                        (13,"501"),(14,"501"),(17,""),(19,"3")]:
            f=LOG[1].split(",")
            f[col]=new
            self.assertEqual(self.parse([LOG[0],",".join(f)],csv=True)["blocks"],[])
        f=LOG[2].split(",")
        f[4]="0"
        f[15]=""
        f[16]="5500"
        r=self.parse(LOG[:2]+[",".join(f)],csv=True)
        self.assertTrue({"log.time","log.missing.HISTORY.energy","log.outside"}<=codes(r))
        self.assertEqual(self.parse(ENV,csv=True)["blocks"][0]["rows"],3)
        self.assertIn("log.empty.CSV",codes(self.parse(ENV[:1]+["END 0"])))
        self.assertEqual(self.parse([*ENV,"END 3","extra"],csv=True)["blocks"],[])

    def test_08_timestamps_IR_and_errors(self):
        text=[f"[11:42:03.095] RX: {LAB}",f"[2026-12-28 11:42:04] [RX] {PRO}",
              "TX: "+PRO,"› STATUS","\x1b[31m"+IR+"\x1b[0m",
              changed(IR,LAST="12345678"),"ERR LINE","ERR EXPORT","ERR BUSY","ERR EEPROM",
              "ERR NOR","ERR FOREIGN","ERR RANGE","OK CANCEL"]
        r=self.parse(text)
        self.assertEqual((r["counts"]["PRO"],r["counts"]["LAB"],r["counts"]["IR"]),(1,1,2))
        self.assertTrue({"ir.code","uart.LINE","uart.EXPORT","uart.BUSY","uart.EEPROM","uart.NOR",
                         "uart.FOREIGN","uart.command"}<=codes(r))
        self.assertIn("format.LAB",codes(self.parse([LAB+" RATE=2000"])))
        self.assertNotIn("format.LAB",codes(self.parse([LAB+" FUTURE=A"])))

    def test_09_provenance_and_encoding(self):
        self.raw.write_bytes(("接收："+LAB).encode("utf-16"))
        self.assertEqual(collect([self.raw])["counts"]["LAB"],1)
        self.assertEqual(collect([self.raw])["provenance"],"external_unverified")
        with self.assertRaises(ValueError):
            collect([self.raw,SAMPLES/"reference.txt"])
        self.raw.write_bytes(("接收："+LAB).encode("gb18030"))
        self.assertEqual(collect([self.raw],encoding="gb18030")["counts"]["LAB"],1)
        renamed=self.dir/"renamed.csv"
        renamed.write_bytes(("\n".join(LOG)).encode("utf-8-sig"))
        self.assertEqual(collect([renamed])["provenance"],"simulation")
        with self.assertRaises(ValueError):
            collect([self.raw,self.raw],encoding="gb18030")

    def test_10_no_execution_or_overwrite(self):
        token=self.dir/"never"
        payload=f'<script>document.body.textContent="unsafe"</script>\\n; echo hello > "{token}"'
        self.raw.write_text(payload+"\n"+LAB+" BAD=<script>\n"+LAB+"\n"+payload,encoding="utf8")
        before=sha256(self.raw)
        d=collect([self.raw])
        d["files"][0]["name"]='<script>document.body.textContent="unsafe"</script>'
        out=self.dir/"new"
        publish(d,out)
        page=(out/"index.html").read_text("utf8")
        self.assertNotIn(payload,page)
        self.assertIn("&lt;script&gt;",page)
        self.assertIsNone(json.loads((out/"report.json").read_text("utf8"))["hardware_verdict"])
        original=sha256(out/"report.json")
        with self.assertRaises(ValueError):
            publish(d,out)
        self.assertEqual(original,sha256(out/"report.json"))
        self.assertFalse(token.exists())
        self.assertEqual(before,sha256(self.raw))
        self.assertFalse(str(self.dir.resolve()) in page)
        with self.assertRaises(ValueError):
            self.parse(["A"*4500])
        with self.assertRaises(ValueError):
            self.parse(["\x00"+LAB])
        self.assertIn("input.empty",codes(self.parse(["","> STATUS"])))

    def test_11_phase_and_loading(self):
        # Independent analytic stimulus with perturbed loading, unknown phase
        # and deterministic +/-10 mV disturbance. No fixture relay or real PWM.
        import math
        import random
        rng=random.Random(774)
        def periodic(t,period,high,tau):
            top=(1-math.exp(-high/tau))/(1-math.exp(-period/tau))
            bottom=top*math.exp((high-period)/tau)
            t=t%period
            return (1-(1-bottom)*math.exp(-t/tau) if t<high else
                    top*math.exp((high-t)/tau))
        def pair(t,fast):
            a=periodic(t,period,high,10.4)
            b=periodic(t,period,high,987)
            mv=3291*a if fast else 3120*(987*b-10.4*a)/(987-10.4)
            return max(0,round(mv)+rng.randint(-10,10))
        for hz,duty,dt in [(125,50,500),(250,20,100),(1000,50,100)]:
            period=1000000/hz
            high=period*duty/100
            for swapped in (False,True):
                for phase in (0.0,.123317*period,.73919*period):
                    pairs=[(pair(phase+i*dt,not swapped),pair(phase+i*dt+7,swapped)) for i in range(128)]
                    result=analyse(pairs,dt,(hz,duty))
                    want="swapped" if swapped else "closer_to_direct"
                    self.assertEqual(result["interpretation"],want)
        self.assertEqual(analyse([(6000,1000)]*128,500,(125,50))["interpretation"],"outside")
        self.assertEqual(analyse([(400,1000)]*128,500,(125,50))["interpretation"],"deviation")

    def test_12_static_release(self):
        manifest=json.loads((SAMPLES/"digests.json").read_text("utf8"))
        self.assertEqual({p.name:sha256(p) for p in SAMPLES.iterdir() if p.suffix in (".csv",".txt")},manifest)
        for name,data in assets().items():
            target=HOME/name
            self.assertTrue(data==target.read_bytes(),name+" has changed")
            if not name.endswith(".html"):
                continue
            markup=data.decode("utf8")
            parser=Links()
            parser.feed(markup)
            self.assertIn("U13",markup)
            script=re.search(r"<script>(.*?)</script>",markup,re.S).group(1).encode()
            h=base64.b64encode(digest(script).digest()).decode("ascii")
            self.assertIn("script-src 'sha256-"+h+"'",markup)
            for href in parser.targets:
                address=urlsplit(href)
                self.assertFalse(address.scheme or address.netloc)
                if not address.path and address.fragment:
                    self.assertIn(address.fragment,parser.ids)
                if address.path:
                    p=(target.parent/unquote(address.path)).resolve()
                    self.assertTrue(p.is_relative_to(ROOT.resolve()),href)
                    if p.is_relative_to(HOME.resolve()) or (ROOT/"index.html").is_file():
                        self.assertTrue(p.is_file(),href)


if __name__=="__main__":
    unittest.main(verbosity=2)
