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
    proc = subprocess.run(
        [cli_bin, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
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
    return proc.returncode, data


def unpack_files_map(files: dict, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for fname, meta in (files or {}).items():
        dest = out_dir / Path(fname).name
        enc = (meta.get("encoding") or "utf8").lower()
        data = meta.get("data") or ""
        if enc == "base64":
            dest.write_bytes(base64.b64decode(data))
        else:
            dest.write_text(data, encoding="utf-8")
        written.append(f"{dest.name} ({dest.stat().st_size} B)")
    return written


def compose_script(script_path: Path, config_var: str | None, config_obj: dict | None) -> str:
    body = script_path.read_text(encoding="utf-8")
    if config_var and config_obj is not None:
        header = f"globalThis.{config_var} = {json.dumps(config_obj, ensure_ascii=False)};\n"
        return header + body
    return body


def cmd_preflight(args: argparse.Namespace) -> int:
    cli_bin = resolve_cli_bin(args.cli_bin)
    _, doc_res = call_cli_json(cli_bin, ["doctor"], timeout=30.0)
    connected = bool((doc_res.get("value") or {}).get("connected"))
    mode_res = None
    sess_res = None
    if connected:
        _, mode_res = call_cli_json(cli_bin, ["mode", "query"], timeout=30.0)
        _, sess_res = call_cli_json(cli_bin, ["session", "list"], timeout=30.0)

    report = {
        "ok": bool(doc_res.get("ok")),
        "cliBin": cli_bin,
        "connected": connected,
        "doctor": doc_res.get("value"),
        "mode": (mode_res or {}).get("value"),
        "sessions": (sess_res or {}).get("value") or [],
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
        if not connected:
            print("[NOTICE] Desktop EasyEDA Pro / JLCEDA Pro client is not connected. Launch desktop client before running EDA mutations.")
    return 0 if connected else 2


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

    top_ok = bool(res.get("ok"))
    val = res.get("value")
    val_ok = True if args.ignore_value_ok else (not (isinstance(val, dict) and val.get("ok") is False))
    passed = (rc == 0) and top_ok and val_ok

    if args.save_value and val is not None:
        args.save_value.parent.mkdir(parents=True, exist_ok=True)
        args.save_value.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    unpacked: list[str] = []
    if args.unpack_to and isinstance(val, dict) and isinstance(val.get("files"), dict):
        unpacked = unpack_files_map(val["files"], args.unpack_to)

    summary = {
        "ok": passed,
        "script": args.script.name,
        "durationMs": res.get("durationMs"),
        "savedEvidence": str(args.save_evidence) if args.save_evidence else None,
        "savedValue": str(args.save_value) if args.save_value else None,
        "unpackedFiles": unpacked,
        "error": res.get("error") if not passed else None,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"eda_invoke ({args.script.name}): ok={passed} | durationMs={res.get('durationMs')}")
        if unpacked:
            print(f"Unpacked {len(unpacked)} file(s) to {args.unpack_to}: {', '.join(unpacked)}")
        if not passed:
            print(f"[FAIL] {res.get('error') or res}")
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
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
