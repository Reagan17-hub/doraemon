"""Run without pyserial or an attached port."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from orbit import HEADER, HISTORY, WAVE, exchange, request, save_csv  # noqa: E402


class MockSerial:
    def __init__(self, *lines):
        self.sent = []
        self.pending = ("\r\n".join(lines) + "\r\n").encode("ascii")

    def write(self, data):
        self.sent.append(data)
        return len(data)

    def read_until(self, suffix, limit):
        # Make every reply arrive in fragments, even the header.
        pos = self.pending.find(suffix)
        n = min(limit, 9, pos+1 if pos >= 0 else len(self.pending))
        buf, self.pending = self.pending[:n], self.pending[n:]
        return buf


def reject(cmd, *lines):
    try:
        exchange(MockSerial(*lines), cmd, 0.1)
    except (ValueError, OSError):
        return
    raise AssertionError(f"accepted invalid exchange {cmd} {lines}")


def check(condition):
    if not condition:
        raise AssertionError("unexpected serial client result")


def test_client():
    row = "4294967295,2028-02-29,10:10:39,OK,25.00,56.50,100653,-10,966,259,3400"
    other = "0,,,UNSET,-2.34,51.23,,,,,"
    port = MockSerial(HEADER, row, other, "END 2")
    result = exchange(port, "csv  2", 1)
    check(port.sent == [b"CSV 2\r\n"] and result == [HEADER,row,other])
    with tempfile.TemporaryDirectory() as out:
        target = Path(out)/"data.csv"
        save_csv(target,result)
        original = target.read_bytes()
        check(original.decode("ascii") == "\r\n".join(result)+"\r\n")
        try:
            save_csv(target,[HEADER])
        except FileExistsError:
            check(target.read_bytes()==original)
        else:
            raise AssertionError("overwrote an existing file")
    port = MockSerial("OK PENDING", "OK PRO PAGE=CLOCK RTC=OK DATE=2028-02-29 TIME=10:09:36")
    check(exchange(port, "time 2028-02-29 10:09:36", 1)[0].startswith("OK PRO"))
    check(port.sent == [b"TIME 2028-02-29 10:09:36\r\n",b"STATUS\r\n"])
    reject("TIME 10:09:36", "OK PENDING","OK PRO PAGE=CLOCK RTC=SOFT DATE=-")
    reject("STATUS\r\nSTART", "OK")
    reject("CSV", "ERR BUSY")
    reject("CSV", HEADER, row, "END 2")
    reject("CSV 1", HEADER, row, other, "END 2")
    reject("CSV", HEADER, row, row, "END 2")
    reject("CSV", HEADER, row.replace("2028","2027"), "END 1")
    reject("CSV", HEADER, row.replace("56.50","100.01"), "END 1")
    for value in ("30000","125000"):
        edge = row.replace("100653", value)
        check(exchange(MockSerial(HEADER,edge,"END 1"),"CSV",1) == [HEADER,edge])
    for value in ("29999","125001"):
        reject("CSV", HEADER, row.replace("100653",value), "END 1")
    reject("CSV", HEADER, row.replace("-10","=2+2"), "END 1")
    reject("CSV", HEADER, row.replace("966",""), "END 1")
    reject("CSV", HEADER, row.replace("OK","UNSET"), "END 1")
    reject("STATUS", "OK " + "x"*520)
    row = "4294967295,2028-02-29,10:10:39,OK,6220,25.00,56.50,100653,-10,966,259,3400,4980,121500,605,4382,1650,2490,125,50"
    other = "0,,,UNSET,10,,,,,,,,4980,-10000,-50,-1,,,0,0"
    check(exchange(MockSerial(HISTORY, row, other, "END 2"), "history all", 1) == [HISTORY,row,other])
    check(exchange(MockSerial(HISTORY, "END 0"), "history", 1) == [HISTORY])
    reject("HISTORY", HISTORY, row, other.replace("0,,,", "1,,,"), "END 2")
    reject("HISTORY 258049", HISTORY, "END 0")
    reject("HISTORY 1", HISTORY, row, other, "END 2")
    reject("HISTORY 0", HISTORY, "END 0")
    for old, wrong in [("605","604"),("121500","121501"),("25.00",""),("2490",""),
                       ("4382","-2147483648"),("125,50","0,50"),("125,50","125,150"),
                       ("6220","=2+3"),("6220","4294967296"),("2490","6601")]:
        reject("HISTORY", HISTORY, row.replace(old,wrong), "END 1")
    for step in (100,500,2000,10000):
        rows = [f"{i},{i*step},1024,1545,1650,2490" for i in range(128)]
        check(exchange(MockSerial(WAVE,*rows,"END 128"),"wave",1) == [WAVE,*rows])
    reject("WAVE", WAVE, *rows[:127], "END 127")
    reject("WAVE", WAVE, rows[0].replace("1650","1651"), *rows[1:], "END 128")
    reject("WAVE", WAVE, rows[0], rows[1], rows[1], *rows[3:], "END 128")
    reject("WAVE", WAVE, rows[0], rows[1].replace("10000","9900"), *rows[2:], "END 128")
    reject("WAVE", WAVE, rows[0], rows[1], rows[2].replace("20000","19990"), *rows[3:], "END 128")
    reject("WAVE", WAVE, *rows, "END 129")
    with tempfile.TemporaryDirectory() as out:
        target = Path(out)/"data.csv"
        port = MockSerial(HISTORY,row,"ERR NOR")
        try:
            save_csv(target, request(port,"HISTORY ALL",1))
        except ValueError:
            check(not target.exists() and port.sent[-1] == b"CANCEL\r\n")
        else:
            raise AssertionError("published a partial log")
        port = MockSerial(HISTORY,row,other,"END 2")
        check(save_csv(target,request(port,"HISTORY ALL",1)) == 2)
        check(target.read_bytes().decode("ascii") == "\r\n".join((HISTORY,row,other,"")))
    if len(sys.argv) > 1:
        # Consume actual responses from the C console tests, not just fixtures.
        trace = Path(sys.argv[1]).read_text("ascii").splitlines()
        completed = set()
        for i,cmd in enumerate(trace):
            if cmd not in ("> WAVE", "> HISTORY 3") or trace[i+1].startswith("ERR"):
                continue
            stop = next(j for j in range(i+1,len(trace)) if trace[j].startswith("END "))
            lines = trace[i+1:stop+1]
            check(exchange(MockSerial(*lines),cmd[2:],1) == lines[:-1])
            completed.add(cmd)
        check(completed == {"> WAVE", "> HISTORY 3"})
    print("PASS client: framed serial / CSV, WAVE, HISTORY validation / time readback / partial abort / no overwrite")


if __name__ == "__main__":
    test_client()
