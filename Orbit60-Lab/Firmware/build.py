"""Build, test and verify ORBIT LAB. Python 3.10+, Zig 0.14.1 and a host C compiler.
The optional ARM smoke test also uses Node and @alexaltea/unicorn-js/arm.
No automatic installation, downloads, flashing, or global configuration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parent
FLASH, SRAM = 0x08000000, 0x20000000
FLASH_BYTES, SRAM_BYTES = 65536, 20480
COMMON = ("src/logic.c", "src/ring.c", "src/display.c", "src/devices.c", "src/outputs.c",
          "src/calendar.c", "src/console.c", "src/infrared.c", "src/journal.c", "src/sensors.c",
          "src/lab.c", "src/archive.c")
TARGET = (*COMMON, "src/board.c", "src/main.c", "src/startup.c")
SOURCES = (*TARGET, "include/lab.h", "include/board.h", "include/pro.h", "include/devices.h", "include/orbit.h", "include/outputs.h",
           "tests/test_power.c", "tests/test_pro.c",
           "stm32f103c8.ld", "build.py", "tests/test.c", "tests/arm_smoke.cjs", "tests/aux_model.cjs",
           "tests/test_client.py", "tools/orbit.py", "tests/test_lab.c", "tests/lab_model.cjs")
OUTPUTS = ("orbit-lab.elf", "orbit-lab.bin", "oled.png", "test.log", "serial.txt", "build.json")
EXE = ".exe" if os.name == "nt" else ""


def require(value, explanation):
    if not value:
        raise RuntimeError(explanation)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(folder):
    return "".join(f"{digest(folder / name)}  {name}\n" for name in OUTPUTS)


def source_hashes():
    return {name: digest(ROOT / name) for name in sorted(SOURCES)}


def footprint(elf, binary):
    """Independently check ELF32 load addresses, raw payload and entry vectors."""
    require(elf[:6] == b'\x7fELF\x01\x01', "expected little-endian ELF32")
    kind, machine = struct.unpack_from("<HH", elf, 16)
    require(kind == 2 and machine == 40, "target must be ARM EXEC")
    entry, phoff = struct.unpack_from("<II", elf, 24)
    stride, count = struct.unpack_from("<HH", elf, 42)
    require(256 < len(binary) <= FLASH_BYTES, "payload outside flash")
    expected = bytearray(len(binary))
    end = used = 0
    for i in range(count):
        typ, off, virt, phys, size, memsize, flags, _ = struct.unpack_from("<8I", elf, phoff + i * stride)
        if typ != 1:
            continue
        if size:
            pos = phys - FLASH
            require(0 <= pos and pos + size <= len(binary), "unexpected flash load range")
            require(off + size <= len(elf), "truncated segment")
            expected[pos:pos+size] = elf[off:off+size]
            end = max(end, pos + size)
        if SRAM <= virt < SRAM + SRAM_BYTES:
            used = max(used, virt + memsize - SRAM)
        else:
            require(FLASH <= virt <= FLASH + FLASH_BYTES - memsize, "unexpected virtual range")
    require(end == len(binary) and binary == expected, "BIN differs from ELF load segments")
    vectors = struct.unpack_from("<64I", binary)
    require(vectors[0] == SRAM + SRAM_BYTES and entry == vectors[1], "bad stack or reset vector")
    require(len({vectors[i] for i in (15, 16, 23, 53)}) == 4, "SysTick, EXTI1 or USART1 not linked")
    for n, addr in enumerate(vectors[1:], start=1):
        if n in (7, 8, 9, 10, 13):
            require(addr == 0, f"reserved vector {n}")
        else:
            require(addr & 1 and FLASH + 256 <= addr < FLASH + end, f"invalid Thumb vector {n}")
    require(0 < used <= SRAM_BYTES - 4096, "insufficient RAM reserve")
    return dict(flash_base=f"0x{FLASH:08X}", flash_bytes=end, flash_limit=FLASH_BYTES,
                static_ram_bytes=used, ram_limit=SRAM_BYTES, ram_reserve=SRAM_BYTES-used,
                stack_top=f"0x{vectors[0]:08X}", reset=f"0x{entry:08X}", systick=f"0x{vectors[15]:08X}",
                exti1=f"0x{vectors[23]:08X}", usart1=f"0x{vectors[53]:08X}")


def render(framefile, png):
    """Lay out twenty real SSD1306 page buffers; no font or external image library."""
    data = framefile.read_bytes()
    require(len(data) == 20480, "missing display captures")
    scale, gap = 3, 12
    w, h = 128 * scale, 64 * scale
    width, height = 2 * w + 3 * gap, 10 * h + 11 * gap
    bg, off, on = b"\x19\x28\x31", b"\x04\x0a\x10", b"\xd2\xf7\xff"
    raw = bytearray()
    blank = b"\0" + bg * width
    for row in range(10):
        raw.extend(blank * gap)
        for y in range(64):
            scan = bytearray(b"\0" + bg * gap)
            for col in range(2):
                offset = (row * 2 + col) * 1024 + (y // 8) * 128
                for x in range(128):
                    scan.extend((on if data[offset+x] & (1 << (y % 8)) else off) * scale)
                scan.extend(bg * gap)
            raw.extend(scan * scale)
    raw.extend(blank * gap)

    def chunk(typ, content):
        return struct.pack(">I", len(content)) + typ + content + struct.pack(">I", zlib.crc32(typ+content))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
                    chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def verify(folder):
    require((folder / "SHA256SUMS").read_text("ascii") == manifest(folder), "release hash mismatch")
    info = json.loads((folder / "build.json").read_text("utf-8"))
    require(info["sources"] == source_hashes(), "source or test files changed since build")
    actual = footprint((folder / "orbit-lab.elf").read_bytes(), (folder / "orbit-lab.bin").read_bytes())
    require(info["memory"] == actual, "footprint mismatch")
    log = (folder / "test.log").read_text("utf-8")
    require("PASS checks=" in log, "host evidence missing")
    if info["arm_smoke"]:
        for scenario in ("normal", "set", "absent", "stuck", "pll", "dma_error",
                         "chime_te", "chime_short", "chime_timeout", "chime_pll", "chime_late_te",
                         "aux_stuck", "aux_scl", "aux_start", "aux_berr", "aux_dma",
                         "aux_partial", "aux_hang", "aux_byte", "aux_early", "only_bmp_lost",
                         "one_lost", "retry", "wrap", "replay", "pro", "lab", "cold"):
            require("PASS ARM " + scenario + " " in log, "ARM evidence missing for " + scenario)
        require("TRACE lab INA_reads=" in log and "TRACE cold recovered=3" in log,
                "missing Cortex-M3 LAB replay evidence")
        require("TRACE wrap writes=1503 log_head_seq=500" in log and
                "TRACE replay rows=496 first=5 last=500" in log,
                "missing Cortex-M3 archive replay evidence")
        require("TRACE normal ms " in log and "peak_model_mA=372" in log,
                "missing PB0 / LED timing evidence")
        require("TRACE pro UART=115200_8N1 IRQ=USART1/EXTI1" in log and "EEPROM_writes=6 CSV=" in log,
                "missing Cortex-M3 transport trace")
    require("PASS interlock:" in log, "missing interlock evidence")
    require("PASS client:" in log, "missing serial client tests")
    for case in ("serial:", "INA226:", "scope:", "NOR:", "recovery:", "integrity:", "rollover:", "checks="):
        require("PASS LAB " + case in log, "missing LAB evidence for " + case)
    serial = (folder / "serial.txt").read_text("ascii")
    require("sample,t_us,a_raw,b_raw,a_mv,b_mv" in serial and "END 128" in serial,
            "missing waveform transcript")
    for case in ("calendar:", "SHT40:", "BMP581:", "level:", "NEC:", "nine pages", "EEPROM config:", "journal:",
                 "media:", "ring:"):
        require("PASS PRO " + case in log, "missing host evidence for " + case)
    print("Verified source hashes, release hashes, ELF / BIN, vectors and test log")
    print(json.dumps(actual, ensure_ascii=True, sort_keys=True))
    print("BIN SHA256", digest(folder / "orbit-lab.bin"))


def build(args, work, out):
    stage = work / ("staging-800" if args.calibrated_800 else "staging")
    stage.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(ZIG_GLOBAL_CACHE_DIR=str(work / "zigcache"), ZIG_LOCAL_CACHE_DIR=str(work / "localcache"),
               TEMP=str(stage), TMP=str(stage), TMPDIR=str(stage), PYTHONDONTWRITEBYTECODE="1")
    local = work / "tools" / "ziglang" / ("zig" + EXE)
    zig = args.zig or (str(local) if local.is_file() else shutil.which("zig"))
    require(zig, "Zig 0.14.1 unavailable; see README.md")
    if Path(zig).exists():
        zig = str(Path(zig).resolve())
    cc = args.cc or shutil.which("gcc") or shutil.which("clang")
    host = [str(Path(cc).resolve()) if cc and Path(cc).is_file() else cc] if cc else [zig, "cc"]

    def run(cmd, directory=ROOT):
        result = subprocess.run([str(t) for t in cmd], cwd=directory, env=env, check=False,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        lines = result.stdout.decode("utf-8", "replace").replace("\r\n", "\n").rstrip()
        if result.returncode:
            print(lines, file=sys.stderr)
            raise RuntimeError(f"{Path(cmd[0]).name} exited with {result.returncode}")
        return lines

    version = run([zig, "version"])
    native_version = run([*host, "--version"]).splitlines()[0]
    cfg = ["-DORBIT_CALIBRATED_800=1"] if args.calibrated_800 else []
    ticks = 60 if cfg else 62
    warn = ["-Wall", "-Wextra", "-Werror"]
    exe = stage / ("host-test" + EXE)
    print("Host", native_version)
    run([*host, "-std=c11", "-O2", *warn, "-Iinclude", *cfg, *COMMON,
         "tests/test.c", "tests/test_power.c", "tests/test_pro.c", "-o", exe])
    evidence = run([exe, stage / "oled.raw"], stage)
    lab_exe = stage / ("lab-test" + EXE)
    run([*host, "-std=c11", "-O2", *warn, "-Iinclude", *cfg,
         *(s for s in COMMON if s not in ("src/outputs.c", "src/devices.c")),
         "tests/test_lab.c", "-o", lab_exe])
    evidence += "\n" + run([lab_exe, stage / "serial.txt"], stage)
    evidence += "\n" + run([sys.executable, "-B", "tests/test_client.py", stage / "serial.txt"])
    print(evidence)
    render(stage / "oled.raw", stage / "oled.png")

    elf, binary = stage / "orbit-lab.elf", stage / "orbit-lab.bin"
    flags = ["-target", "thumb-freestanding-eabi", "-mcpu=cortex_m3", "-std=gnu11",
             "-Oz", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
             "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
             "-fdata-sections", "-ffunction-sections", "-nostdlib", "-g", *warn,
             "-Iinclude", *cfg, "-Wl,--gc-sections", "-Wl,-e,Reset_Handler",
             "-Wl,-T,stm32f103c8.ld"]
    print("ARM Zig", version, "TIM1", ticks, "ticks")
    zig_home = Path(shutil.which(zig) or zig).resolve().parent
    maps = [f"-ffile-prefix-map={ROOT}=/orbit-lab", f"-ffile-prefix-map={zig_home}=/zig",
            "-fdebug-compilation-dir=/orbit-lab"]
    output = run([zig, "cc", *flags, *maps, *TARGET, "-o", elf])
    require("warning:" not in output, "link warning: " + output)
    run([zig, "objcopy", "-O", "binary", elf, binary])
    mem = footprint(elf.read_bytes(), binary.read_bytes())
    for local_path in (ROOT, zig_home):
        require(str(local_path).encode() not in elf.read_bytes(), "absolute path in debug info")
    arm_engine = None
    if args.arm_test:
        env["NODE_PATH"] = os.pathsep.join(filter(None, (str(work / "node_modules"), env.get("NODE_PATH"))))
        node = shutil.which("node")
        require(node, "--arm-test requires Node; see README.md")
        module_version = run([node, "-p", "require('@alexaltea/unicorn-js/package.json').version"], work)
        arm_engine = {"node": run([node, "--version"]), "unicorn_js": module_version}
        arm_result = run([node, "tests/arm_smoke.cjs", elf, binary, ticks])
        print(arm_result)
        evidence += "\n" + arm_result
    else:
        print("ARM execution skipped. Enable --arm-test to run the MMIO profiles.")
        evidence += "\nARM execution skipped."
    (stage / "test.log").write_text(evidence + "\n", encoding="utf-8", newline="\n")
    info = dict(target="STM32F103C8T6", zig=version, cpu="Cortex-M3", tim1_period=ticks,
                board="ORBIT 60 LAB Rev.C, six-layer",
                i2c2={"pins":["PB10","PB11"],"nominal_hz":round(24e6/(3*48),3),
                      "slaves_7bit":{"SHT40":"0x44","BMP581":"0x46","LIS3DH":"0x18","AT24C256C":"0x50","INA226":"0x40"}},
                spi1={"mode":0,"hz":12000000,"part":"W25Q128JVSIQ","id":"EF4018","entries":258048},
                inputs={"pins":["PA2","PA3"],"trigger":"TIM4_CC4","groups":128},
                pwm={"pin":"PB1","timer":"TIM3_CH4","min_hz":1,"max_hz":20000},
                dma1={"1":"ADC1_IN2_IN3","2":"TIM1_CH1 via CCDS","4":"I2C2_TX","5":"I2C2_RX","6":"I2C1_TX","7":"I2C1_RX"},
                nominal_bps=round(48000000 / ticks, 3), memory=mem, native_cc=native_version,
                arm_smoke=arm_engine, flags=flags, sources=source_hashes())
    (stage / "build.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8", newline="\n")
    (stage / "SHA256SUMS").write_text(manifest(stage), encoding="ascii", newline="\n")
    out.mkdir(parents=True, exist_ok=True)
    for name in (*OUTPUTS, "SHA256SUMS"):
        if stage != out:
            shutil.copyfile(stage / name, out / name)
    verify(out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, default=ROOT / "build")
    p.add_argument("--out", type=Path)
    p.add_argument("--zig", help="path to the Zig executable")
    p.add_argument("--cc", help="host C compiler, normally gcc or clang")
    p.add_argument("--verify", action="store_true", help="offline verification only")
    p.add_argument("--arm-test", action="store_true", help="execute target in Unicorn.js")
    p.add_argument("--calibrated-800", action="store_true", help="60 ticks, bench-calibrated HSI only")
    args = p.parse_args()
    work = args.work.resolve()
    if args.out:
        out = args.out.resolve()
    elif args.calibrated_800:
        out = work / "calibrated-800"
    elif args.verify:
        out = ROOT / "release"
    else:
        out = work / "rebuilt"
    if args.verify:
        verify(out)
    else:
        build(args, work, out)


if __name__ == "__main__":
    main()
