"""Replay ORBIT console commands through the released Thumb code.
The browser runs headlessly with a test serial stream. No serial hardware,
package installation, Internet access or firmware flashing is required.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CONSOLE = HERE.parent

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--firmware", type=Path, default=CONSOLE.parent / "Firmware")
    ap.add_argument("--browser", type=Path, help="local Edge or Chromium executable")
    ap.add_argument("--cc", default="gcc")
    ap.add_argument("--work", type=Path, default=CONSOLE / "build")
    args = ap.parse_args()
    work = args.work.resolve()
    firmware = args.firmware.resolve()
    browser = args.browser
    if not browser:
        choices = [Path(os.environ.get("ProgramFiles(x86)", "")) /
                   "Microsoft/Edge/Application/msedge.exe"]
        choices += [Path(p) for name in ("chromium", "google-chrome", "microsoft-edge")
                    if (p := shutil.which(name))]
        browser = next((p for p in choices if p.is_file()), None)
    if not browser or not browser.is_file():
        ap.error("Pass --browser with the path to an installed Chromium-based browser.")
    if not (firmware / "release" / "orbit-lab.bin").is_file():
        ap.error("Use --firmware to locate the supplied Firmware tree.")
    work.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="replay-", dir=work))
    print("Writing test output to",run,flush=True)
    env = dict(os.environ)
    env["ORBIT_PAGE"] = str(CONSOLE / "index.html")
    env["ORBIT_BROWSER"] = str(browser.resolve())
    env["ORBIT_RELEASE"] = str(firmware / "release")
    nodes = [str(work/"node_modules"), str(firmware/"build"/"node_modules"), env.get("NODE_PATH","")]
    env["NODE_PATH"] = os.pathsep.join(filter(None,nodes))
    def call(*cmd):
        subprocess.run([str(s) for s in cmd], check=True, cwd=run, env=env)
    call(sys.executable, "-B", firmware / "build.py", "--verify")
    files = ["logic","calendar","console","journal","sensors","infrared","ring","display","lab","archive"]
    fixture = run / ("fixture.exe" if os.name=="nt" else "fixture")
    call(args.cc,"-std=c11","-O2","-Werror","-Wall","-Wextra",
         "-I",firmware/"include","-I",firmware/"tests",HERE/"fixture.c",
         *[firmware/"src"/(f+".c") for f in files],"-lm","-o",fixture)
    call(fixture)
    # Reuse the MMIO model, omitting only the standalone command-line runner.
    source = (firmware/"tests"/"arm_smoke.cjs").read_text("utf8")
    prefix, marker, _ = source.partition("async function main()")
    if not marker:
        raise ValueError("unexpected MMIO model format")
    (run/"browser-model.cjs").write_bytes((prefix+"module.exports={Model,symbols,factory};\n").encode())
    shutil.copyfile(firmware/"tests"/"aux_model.cjs",run/"aux_model.cjs")
    shutil.copyfile(firmware/"tests"/"lab_model.cjs",run/"lab_model.cjs")
    shutil.copyfile(HERE/"snap.cjs",run/"snap.cjs")
    for test in ("verify.cjs","logs.cjs","lab.cjs"):
        shutil.copyfile(HERE/test,run/test)
        call("node",test)
    result=json.loads((run/"checks.json").read_text("utf8"))
    result["import"]=json.loads((run/"import-report.json").read_text("utf8"))
    result["lab"]=json.loads((run/"lab-report.json").read_text("utf8"))
    for name in ("console","firmware"):
        if result[name]!=result["lab"][name]:
            raise RuntimeError("Mismatched test inputs for "+name)
    result["method"]="Headless browser, mock Web Serial, Thumb release binary on Unicorn.js, synthetic peripherals, host transcript and offline files. No hardware."
    (run/"report.json").write_bytes((json.dumps(result,indent=2)+"\n").encode())
    print("Verified. Screenshots and report:",run)

if __name__=="__main__":
    main()
