#!/usr/bin/env python3
"""
eda_invoke.py - Cross-platform `lceda-pro` / `easyeda-pro` CLI runner, config injector,
evidence logger, and bundle unpacker.

Eliminates Windows PowerShell empty-stdout capture pitfalls on GUI binaries, automatically
injects `globalThis.<VAR> = <JSON>;` before JS bridge scripts, enforces top-level `ok === true`,
persists JSON step evidence, and optionally saves `value` JSON or unpacks `value.files` to disk.

Subcommands:
  preflight  Run `doctor`, `mode query`, and `session list` in one call
  run        Invoke a JS script (e.g. scripts/eda/*.js) with optional config injection & unpacking
  doc        Query authoritative client API docs (`doc api --class-name ...`)

Usage:
  python scripts/eda_invoke.py preflight --json
  python scripts/eda_invoke.py run --session <SID> --script scripts/eda/snapshot_pcb.js --save-value pcb_snapshot.json --save-evidence evidence/snap.json
  python scripts/eda_invoke.py run --session <SID> --script scripts/eda/export_fab_bundle.js --config-var __FAB_CFG__ --config-json '{"prefix":"Badge_V2"}' --unpack-to outputs/
  python scripts/eda_invoke.py doc --class-name SCH_SourcePrimitiveComponent --method-name replace
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def resolve_cli_bin(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    for candidate in ("lceda-pro", "easyeda-pro"):
        found = shutil.which(candidate)
        if found:
            return found
    raise FileNotFoundError("Neither 'lceda-pro' nor 'easyeda-pro' was found in PATH.")


def call_cli_json(cli_bin: str, args: list[str], timeout: float = 180.0) -> tuple[int, dict]:
    try:
        proc = subprocess.run(
            [cli_bin, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, {"ok": False, "error": str(exc)}
    raw = (proc.stdout or "").strip()
    if not raw:
        return proc.returncode or 1, {
            "ok": False,
            "error": "Empty stdout from CLI",
            "stderr": (proc.stderr or "").strip(),
            "returncode": proc.returncode,
        }
    # Parse last JSON object if logs preceded it
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        idx = raw.find("{")
        if idx >= 0:
            try:
                data = json.loads(raw[idx:])
            except json.JSONDecodeError as exc:
                return 1, {"ok": False, "error": f"JSON parse error: {exc}", "rawStdout": raw[:1000]}
        else:
            return 1, {"ok": False, "error": "Non-JSON CLI output", "rawStdout": raw[:1000]}
    if not isinstance(data, dict):
        return 1, {"ok": False, "error": "Expected a JSON object from the EDA client"}
    return proc.returncode, data


def drc_check(payload: dict, *, snapshot=False) -> dict:
    drc = payload.get("drc")
    label = "Snapshot" if snapshot else "Export"
    if not isinstance(drc, dict):
        return {"ok": False, "failures": [f"{label} is missing the detailed DRC result"]}
    counts = {key: drc.get(key) for key in ("totalCount", "errorCount", "warningCount")}
    ok = (drc.get("passed", snapshot) is True and not drc.get("error") and counts["totalCount"] is not None
          and all(v is None or (type(v) is int and v == 0) for v in counts.values()))
    return {"ok": ok, **counts, "failures": [] if ok else [
        f"{label} DRC failed or could not confirm zero violations: passed={drc.get('passed')}, {counts}"
    ]}


def ratline_check(count) -> dict:
    ok = type(count) is int and count == 0
    return {"ok": ok, "count": count, "failures": [] if ok else [
        f"Expected zero unrouted ratlines, got {count!r}. Check routing in EDA and export again"
    ]}


def unpack_files_map(files: dict, out_dir: Path) -> list[str]:
    if not isinstance(files, dict) or not files:
        raise ValueError("Expected a nonempty files map")
    decoded = {}
    names = set()
    for fname, meta in files.items():
        name = Path(fname.replace("\\", "/")).name
        if not name or name in (".", "..") or ":" in name or name.casefold() in names:
            raise ValueError(f"Invalid or duplicate export filename: {fname}")
        names.add(name.casefold())
        if not isinstance(meta, dict) or not isinstance(meta.get("data"), str) or not meta["data"]:
            raise ValueError(f"Empty or malformed export: {fname}")
        enc = str(meta.get("encoding") or "utf8").lower()
        data = meta["data"]
        if enc == "base64":
            decoded[name] = base64.b64decode("".join(data.split()), validate=True)
        elif enc in ("utf8", "utf-8", "text"):
            decoded[name] = data.encode("utf-8")
        else:
            raise ValueError(f"Unknown export encoding {enc} for {fname}")
        if not decoded[name]:
            raise ValueError(f"Empty export: {fname}")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir) as scratch:
        stage = Path(scratch)
        for name, payload in decoded.items():
            if (out_dir / name).is_dir():
                raise ValueError(f"Export destination is a directory: {name}")
            (stage / name).write_bytes(payload)
        for name in decoded:
            (stage / name).replace(out_dir / name)
    return [f"{name} ({len(payload)} B)" for name, payload in decoded.items()]


def compose_script(script_path: Path, config_var: str | None, config_obj: dict | None) -> str:
    body = script_path.read_text(encoding="utf-8")
    if config_var and config_obj is not None:
        header = f"globalThis.{config_var} = {json.dumps(config_obj, ensure_ascii=False)};\n"
        return header + body
    return body


def cmd_preflight(args: argparse.Namespace) -> int:
    errors = []
    try:
        cli_bin = resolve_cli_bin(args.cli_bin)
    except FileNotFoundError as error:
        cli_bin = None
        errors.append(str(error))

    def query(command):
        rc, result = call_cli_json(cli_bin, command, timeout=30.0)
        value = result.get("value")
        if rc or result.get("ok") is not True or value is None:
            detail = result.get("error") or f"invalid response (exit {rc})"
            errors.append(f"{' '.join(command)}: {detail}")
            return None
        return value

    doctor = query(["doctor"]) if cli_bin else None
    connected = isinstance(doctor, dict) and doctor.get("connected") is True
    mode = None
    sessions = []
    if connected:
        mode = query(["mode", "query"])
        session_data = query(["session", "list"])
        if isinstance(session_data, dict):
            session_data = session_data.get("sessions")
        if isinstance(session_data, list) and all(isinstance(s, dict) for s in session_data):
            sessions = session_data
        else:
            errors.append("Unable to verify session ownership from session list")
        if not mode:
            errors.append("Unable to determine client mode")
    elif not errors:
        errors.append("Desktop client disconnected. Open the desktop app to use live operations.")

    report = {
        "ok": connected and not errors,
        "errors": errors,
        "cliBin": cli_bin,
        "connected": connected,
        "doctor": doctor,
        "mode": mode,
        "sessions": sessions,
    }
    if args.save_evidence:
        args.save_evidence.parent.mkdir(parents=True, exist_ok=True)
        args.save_evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"CLI: {cli_bin} | Connected: {connected} | Mode: {report['mode']} | Sessions: {len(report['sessions'])}")
        for s in report["sessions"]:
            print(f"  - session={s.get('sessionId') or s.get('id')} origin={s.get('origin')} title={s.get('title') or s.get('projectName')}")
        for error in errors:
            print(f"[FAIL] {error}")
    return 0 if report["ok"] else 2


def cmd_run(args: argparse.Namespace) -> int:
    config_obj = None
    if args.config_json:
        config_obj = json.loads(args.config_json)
    elif args.config_file:
        config_obj = json.loads(args.config_file.read_text(encoding="utf-8-sig"))

    composed = compose_script(args.script, args.config_var, config_obj)

    if args.dry_run:
        info = {
            "ok": True,
            "dryRun": True,
            "script": str(args.script),
            "configVar": args.config_var,
            "hasConfig": config_obj is not None,
            "composedBytes": len(composed.encode("utf-8")),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2) if args.json else f"[DRY-RUN] {args.script.name} ({info['composedBytes']} B, configVar={args.config_var})")
        return 0

    cli_bin = resolve_cli_bin(args.cli_bin)
    with tempfile.TemporaryDirectory(prefix="eda_invoke_") as td:
        tmp_js = Path(td) / args.script.name
        tmp_js.write_text(composed, encoding="utf-8")
        invoke_args = ["invoke", "--file", str(tmp_js)]
        if args.session:
            invoke_args.extend(["--session", args.session])
        rc, res = call_cli_json(cli_bin, invoke_args, timeout=args.timeout)

    if args.save_evidence:
        args.save_evidence.parent.mkdir(parents=True, exist_ok=True)
        args.save_evidence.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    transport_ok = rc == 0 and res.get("ok") is True
    val = res.get("value")
    val_ok = True if args.ignore_value_ok else (not (isinstance(val, dict) and val.get("ok") is False))
    passed = transport_ok and val_ok
    error = res.get("error")
    if not val_ok:
        error = val.get("error") or val.get("failures") or "EDA script returned ok=false"
    if passed and args.script.name == "export_fab_bundle.js":
        payload = val if isinstance(val, dict) else {}
        evidence = [drc_check(payload), ratline_check(payload.get("ratlines"))]
        if not all(item["ok"] for item in evidence):
            passed = False
            error = " | ".join(msg for item in evidence for msg in item["failures"])
    if args.save_value and val is None:
        passed = False
        error = error or "No value returned for --save-value"

    if args.save_value and val is not None:
        args.save_value.parent.mkdir(parents=True, exist_ok=True)
        args.save_value.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    unpacked: list[str] = []
    if args.unpack_to and passed:
        files = val.get("files") if isinstance(val, dict) else None
        if not isinstance(files, dict) or not files:
            passed = False
            error = "No files returned for --unpack-to"
        else:
            unpacked = unpack_files_map(files, args.unpack_to)

    summary = {
        "ok": passed,
        "transportOk": transport_ok,
        "script": args.script.name,
        "durationMs": res.get("durationMs"),
        "savedEvidence": str(args.save_evidence) if args.save_evidence else None,
        "savedValue": str(args.save_value) if args.save_value and val is not None else None,
        "unpackedFiles": unpacked,
        "error": (error or f"EDA client failed (exit {rc})") if not passed else None,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"eda_invoke ({args.script.name}): ok={passed} | durationMs={res.get('durationMs')}")
        if unpacked:
            print(f"Unpacked {len(unpacked)} file(s) to {args.unpack_to}: {', '.join(unpacked)}")
        if not passed:
            print(f"[FAIL] {summary['error']}")
    return 0 if passed else 1


def cmd_doc(args: argparse.Namespace) -> int:
    cli_bin = resolve_cli_bin(args.cli_bin)
    cmd = ["doc", "api", "--class-name", args.class_name]
    if args.method_name:
        cmd.extend(["--method-name", args.method_name])
    proc = subprocess.run([cli_bin, *cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30.0)
    if proc.stdout:
        print(proc.stdout.strip())
    if proc.stderr:
        print(proc.stderr.strip(), file=sys.stderr)
    return proc.returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="Cross-platform lceda-pro CLI runner & evidence logger")
    ap.add_argument("--cli-bin", default=None, help="Explicit path to lceda-pro / easyeda-pro binary")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight", help="Check doctor, mode, and active sessions")
    p_pre.add_argument("--save-evidence", type=Path)
    p_pre.add_argument("--json", action="store_true")
    p_pre.set_defaults(func=cmd_preflight)

    p_run = sub.add_parser("run", help="Invoke a JS bridge script with optional config injection & unpacking")
    p_run.add_argument("--script", type=Path, required=True)
    p_run.add_argument("--session", default=None)
    p_run.add_argument("--config-var", default=None, help="Global variable name, e.g. __FAB_CFG__, __ECO_UNLOCK__, __L4_CFG__")
    p_run.add_argument("--config-json", default=None, help="Inline JSON config string")
    p_run.add_argument("--config-file", type=Path, default=None, help="JSON config file path")
    p_run.add_argument("--save-evidence", type=Path, default=None, help="Save raw CLI JSON response here")
    p_run.add_argument("--save-value", type=Path, default=None, help="Save response.value JSON here")
    p_run.add_argument("--unpack-to", type=Path, default=None, help="Decode response.value.files into this directory")
    p_run.add_argument("--timeout", type=float, default=180.0)
    p_run.add_argument("--ignore-value-ok", action="store_true")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_doc = sub.add_parser("doc", help="Query authoritative lceda-pro API documentation")
    p_doc.add_argument("--class-name", required=True)
    p_doc.add_argument("--method-name", default=None)
    p_doc.set_defaults(func=cmd_doc)

    args = ap.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(error)}))
        else:
            print(f"[FAIL] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
