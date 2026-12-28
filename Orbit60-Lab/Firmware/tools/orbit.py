"""Local ORBIT 60 LAB serial client. Python 3.10+ and optional pyserial 3.5."""
from __future__ import annotations

import argparse
import contextlib
from collections.abc import Iterator, Iterable
import datetime as dt
import math
from pathlib import Path
import re
import sys
import tempfile
import shutil
import time

HEADER = "seq,date,time,rtc,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc"
WAVE = "sample,t_us,a_raw,b_raw,a_mv,b_mv"
HISTORY = ("seq,date,time,rtc,uptime_ms,temp_c,rh_pct,pressure_pa,x_mg,y_mg,z_mg,adc,"
           "bus_mv,current_ua,power_mw,energy_uwh,a_mv,b_mv,pwm_hz,duty_pct")
HEADERS = {"CSV": HEADER, "WAVE": WAVE, "HISTORY": HISTORY}


def line(port, deadline: float) -> str:
    raw = bytearray()
    while time.monotonic() < deadline:
        data = port.read_until(b"\n", 513-len(raw))
        raw.extend(data)
        if len(raw) > 512:
            raise ValueError("response too long")
        if raw.endswith(b"\n"):
            if not raw.endswith(b"\r\n"):
                raise ValueError("expected CRLF")
            result = bytes(raw[:-2]).decode("ascii")
            if result.startswith("ERR "):
                raise ValueError(result)
            if not result.isprintable() or not result:
                raise ValueError("invalid reply")
            return result
    raise TimeoutError("no complete reply within the time limit")


def validate(row: str, allow_missing: bool = False) -> int:
    fields = row.split(",")
    if len(fields) != 11:
        raise ValueError("invalid column count")
    seq, date, clock, rtc, t, rh, pressure, x, y, z, adc = fields
    if not re.fullmatch(r"\d{1,10}", seq) or int(seq) > 0xffffffff:
        raise ValueError("invalid sequence")
    if date:
        if not re.fullmatch(r"20\d\d-\d\d-\d\d", date) or not clock:
            raise ValueError("invalid date")
        dt.date.fromisoformat(date)
    if clock:
        if not re.fullmatch(r"\d\d:\d\d:\d\d", clock):
            raise ValueError("invalid time")
        dt.time.fromisoformat(clock)
    if rtc not in ("OK", "SOFT", "LOST", "UNSET") or (rtc == "UNSET" and clock) or (
            rtc in ("OK", "SOFT") and not clock):
        raise ValueError("inconsistent RTC status")
    for value, low, high in ((t,-40,125),(rh,0,100)):
        if allow_missing and not t and not rh:
            break
        if not re.fullmatch(r"-?\d{1,3}\.\d\d", value) or not low <= float(value) <= high:
            raise ValueError("invalid temperature or humidity")
    if bool(x) != bool(y) or bool(y) != bool(z):
        raise ValueError("partial acceleration")
    for value, low, high in ((pressure,30000,125000),(x,-2048,2048),(y,-2048,2048),
                             (z,-2048,2048),(adc,0,4095)):
        if value and (not re.fullmatch(r"-?\d{1,6}", value) or not low <= int(value) <= high):
            raise ValueError("invalid numeric field")
    return int(seq)


def integer(value: str, maximum: int, minimum: int = 0) -> int:
    if not re.fullmatch(r"(?:0|-?[1-9][0-9]{0,9})", value) or not minimum <= int(value) <= maximum:
        raise ValueError("invalid integer field")
    return int(value)


def history_row(row: str) -> int:
    f = row.split(",")
    if len(f) != 20:
        raise ValueError("invalid HISTORY column count")
    seq = validate(",".join(f[:4] + f[5:12]), allow_missing=True)
    integer(f[4], 0xffffffff)
    if any(f[12:15]):
        mv = integer(f[12], 36000)
        ua = integer(f[13], 819150, -819175)
        mw = integer(f[14], 29491, -29491)
        power = (mv * abs(ua) + 500000) // 1000000
        if ua % 25 or mw != (-power if ua < 0 else power):
            raise ValueError("inconsistent INA226 reading")
    if f[15]:
        integer(f[15], 2147483647, -2147483647)
    if any(f[16:18]):
        integer(f[16], 6600)
        integer(f[17], 6600)
    if not integer(f[18], 20000) and f[19] != "0":
        raise ValueError("duty with disabled output")
    integer(f[19], 100)
    return seq


def wave_row(row: str, index: int, period: int) -> int:
    f = row.split(",")
    if len(f) != 6 or integer(f[0], 127) != index:
        raise ValueError("invalid WAVE row")
    t = integer(f[1], 1270000)
    if index == 1:
        if t not in (100, 500, 2000, 10000):
            raise ValueError("unsupported WAVE period")
        period = t
    if t != index * period:
        raise ValueError("invalid WAVE time")
    for raw, mv in zip(f[2:4], f[4:6]):
        if (integer(raw, 4095) * 6600 + 2047) // 4095 != integer(mv, 6600):
            raise ValueError("inconsistent ADC conversion")
    return period


def request(port, command: str, timeout: float) -> Iterator[str]:
    """Yield only validated rows. A complete result requires consuming the iterator."""
    if not 1 <= len(command) <= 79 or not command.isascii() or not command.isprintable():
        raise ValueError("expected 1..79 printable ASCII characters")
    command = " ".join(command.upper().split())
    if not command:
        raise ValueError("empty command")
    if command == "SYNC":
        now = dt.datetime.now()
        if not 2000 <= now.year <= 2099:
            raise ValueError("clock outside 2000..2099")
        command = now.strftime("TIME %Y-%m-%d %H:%M:%S")
    kind, *params = command.split()
    if kind in HEADERS:
        if len(params) > 1 or (kind == "WAVE" and params):
            raise ValueError("invalid export arguments")
        limit = {"CSV": 496, "WAVE": 128, "HISTORY": 120}[kind]
        if params and kind == "HISTORY" and params[0] == "ALL":
            limit = 258048
        elif params:
            limit = integer(params[0], 258048 if kind == "HISTORY" else 496, 1)
    packet = (command + "\r\n").encode("ascii")
    if port.write(packet) != len(packet):
        raise OSError("incomplete serial write")
    first = line(port, time.monotonic() + timeout)
    if kind not in HEADERS:
        if first != "OK" and not first.startswith("OK "):
            raise ValueError("unexpected reply")
        if kind == "TIME" and first == "OK PENDING":
            first = exchange(port, "STATUS", timeout)[0]
            if " RTC=OK " not in first:
                raise ValueError("RTC write unconfirmed. Check STATUS and backup supply.")
        yield first
        return
    if first != HEADERS[kind]:
        raise ValueError("invalid export header")
    count = period = 0
    prior = None
    try:
        yield first
        while True:
            # A full 16 MiB archive can exceed an hour at 115200 8N1.
            # Bound the time for one complete row and cap the number of rows.
            row = line(port, time.monotonic() + timeout)
            if row == f"END {count}":
                if kind == "WAVE" and count != 128:
                    raise ValueError("incomplete waveform")
                return
            if count >= limit:
                raise ValueError("too many samples")
            if kind == "WAVE":
                period = wave_row(row, count, period)
            else:
                seq = history_row(row) if kind == "HISTORY" else validate(row)
                if prior is not None:
                    delta = (seq-prior) % 2**32
                    if (kind == "HISTORY" and delta != 1) or not 0 < delta < 2**31:
                        raise ValueError("duplicate, unordered or missing sequence")
                prior = seq
            yield row
            count += 1
    except (OSError, ValueError, KeyboardInterrupt, GeneratorExit):
        # Stop a long export on corruption or operator interruption.
        try:
            port.write(b"CANCEL\r\n")
        except OSError:
            pass
        raise


def exchange(port, command: str, timeout: float) -> list[str]:
    return list(request(port, command, timeout))


def save_csv(path: Path, lines: Iterable[str]) -> int:
    """Spool verified rows on disk before creating the requested file exclusively."""
    it = iter(lines)
    header = next(it, None)
    if header not in HEADERS.values():
        raise ValueError("expected a complete CSV export")
    count = 0
    with tempfile.TemporaryFile(mode="w+b", dir=path.parent) as staged:
        staged.write((header + "\r\n").encode("ascii"))
        for row in it:
            staged.write((row + "\r\n").encode("ascii"))
            count += 1
        staged.seek(0)
        with path.open("xb") as stream:
            shutil.copyfileobj(staged, stream)
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-p","--port",required=True,help="e.g. COM7 or /dev/ttyUSB0")
    parser.add_argument("--timeout",type=float,default=20,help="seconds per response line (default 20)")
    parser.add_argument("-o","--out",type=Path,help="new CSV, WAVE or HISTORY file, no overwrite")
    parser.add_argument("command",nargs="*",help="STATUS (default), SYNC, CSV [N], WAVE, HISTORY [N|ALL] or any board command")
    args = parser.parse_args()
    command = " ".join(args.command) if args.command else "STATUS"
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 600:
        parser.error("choose a timeout between 0 and 600 seconds")
    if args.out and (not command.strip() or command.upper().split()[0] not in HEADERS):
        parser.error("--out requires CSV, WAVE or HISTORY")
    if args.out and args.out.exists():
        parser.error("output file already exists")
    try:
        import serial
    except ImportError:
        print("Install pyserial 3.5 in your Python environment.",file=sys.stderr)
        return 2
    try:
        with serial.Serial(args.port,115200,timeout=0.25,write_timeout=1,bytesize=8,
                           parity="N",stopbits=1,xonxoff=False,rtscts=False,dsrdtr=False) as port:
            with contextlib.closing(request(port, command, args.timeout)) as rows:
                if args.out:
                    n = save_csv(args.out, rows)
                    print(f"Saved {n} samples to {args.out}")
                else:
                    for row in rows:
                        print(row)
        return 0
    except (OSError, ValueError) as exc:
        print(f"ORBIT LAB: {exc}",file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
