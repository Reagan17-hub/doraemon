#!/usr/bin/env python3
"""
skill_doctor.py - Skill Meta-Integrity, Stdlib-Only AST, Registry, Link & Environment Health Auditor (`eda_skill.py doctor`).

Performs a fast (<1s) comprehensive structural & runtime health check of the `eda-concept-to-fab` skill:
  1. Runtime Environment   : Verifies Python >= 3.10, detects optional `node` & `lceda-pro`/`easyeda-pro` CLI
  2. Zero-Dependency AST   : Checks the imports of Python tools and internal packages under `scripts/`
  3. CLI & Doc Sync        : Checks dispatch and documentation in SKILL.md or directly linked references
  4. Markdown Link Check   : Resolves every relative `[label](./path)` link in `SKILL.md`, `README.md` & `references/*.md`
  5. Windows UTF-8 Guard   : Flags any `subprocess.run(..., text=True)` missing explicit `encoding=` (cp1252 trap)
  6. Privacy & Cleanliness : Scans for hardcoded personal paths / tokens and stray `__pycache__` directories

Usage:
  python scripts/skill_doctor.py [--json]
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent

LEAK_PAT = re.compile(
    "|".join([
        "C:" + r"\\Users\\",
        "D:" + r"\\Program Files",
        "ghp" + r"_[A-Za-z0-9]{20,}",
        "github" + r"_pat_[A-Za-z0-9_]{20,}",
    ])
)


def _check_stdlib_only(py_files: list[Path]) -> list[str]:
    stdlib = set(sys.stdlib_module_names)
    local_mods = {p.stem for p in py_files if p.parent == SCRIPTS_DIR}
    local_mods.update(p.parent.name for p in py_files if p.name == "__init__.py" and p.parent.parent == SCRIPTS_DIR)
    bad: list[str] = []
    for pf in py_files:
        tree = ast.parse(pf.read_text(encoding="utf-8-sig"), filename=str(pf))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top not in stdlib and top not in local_mods:
                        bad.append(f"{pf.name}: non-stdlib import '{top}'")
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".", 1)[0]
                    if top not in stdlib and top not in local_mods:
                        bad.append(f"{pf.name}: non-stdlib from-import '{top}'")
    return bad


def _check_markdown_links() -> list[str]:
    md_files = [SKILL_DIR / "SKILL.md", SKILL_DIR / "README.md", *sorted((SKILL_DIR / "references").glob("*.md"))]
    broken: list[str] = []
    link_re = re.compile(r"\[[^\]]+\]\((\./[^)#\s]+|\.\./[^)#\s]+)\)")
    for mf in md_files:
        if not mf.exists():
            continue
        txt = mf.read_text(encoding="utf-8-sig")
        for m in link_re.finditer(txt):
            rel = m.group(1)
            target = (mf.parent / rel).resolve()
            if not target.exists():
                broken.append(f"{mf.relative_to(SKILL_DIR).as_posix()} -> broken link '{rel}'")
    return broken


def _check_subprocess_utf8(py_files: list[Path]) -> list[str]:
    warnings: list[str] = []
    for pf in py_files:
        if pf.name == "skill_doctor.py":
            continue
        tree = ast.parse(pf.read_text(encoding="utf-8-sig"), filename=str(pf))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run":
                kw = {k.arg: k.value for k in node.keywords if k.arg}
                has_text = isinstance(kw.get("text"), ast.Constant) and kw["text"].value is True
                has_enc = "encoding" in kw
                if has_text and not has_enc:
                    warnings.append(f"{pf.name}:L{node.lineno} subprocess.run(..., text=True) without explicit encoding='utf-8'")
    return warnings


def run_doctor() -> dict:
    py_files = sorted(SCRIPTS_DIR.glob("*.py"))
    # Top-level scripts are CLI entry points. Package modules need the same code checks but have no CLI.
    modules = sorted(p for p in SCRIPTS_DIR.rglob("*.py") if p.parent != SCRIPTS_DIR)
    js_files = sorted((SCRIPTS_DIR / "eda").glob("*.js"))

    errors: list[str] = []
    warnings: list[str] = []

    # 1. Runtime environment
    py_ok = sys.version_info >= (3, 10)
    if not py_ok:
        errors.append(f"Python >= 3.10 required (found {sys.version.split()[0]})")
    node_bin = shutil.which("node")
    eda_bin = shutil.which("lceda-pro") or shutil.which("easyeda-pro")

    # 2. Stdlib-only AST check
    non_stdlib = _check_stdlib_only(py_files + modules)
    errors.extend(non_stdlib)

    # 3. A tool can be documented in the entrypoint or in a discoverable reference.
    sys.path.insert(0, str(SCRIPTS_DIR))
    import eda_skill  # noqa: E402
    registered_scripts = {v[0] for v in eda_skill.COMMANDS.values()}
    entrypoint = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8-sig")
    docs = [entrypoint]
    for name in set(re.findall(r"\]\((?:\./)?references/([\w.-]+\.md)\)", entrypoint)):
        reference = SKILL_DIR / "references" / name
        if reference.is_file():
            docs.append(reference.read_text(encoding="utf-8-sig"))
    documented = set(re.findall(r"\b[\w-]+\.(?:py|js)\b", "\n".join(docs)))

    unregistered = [p.name for p in py_files if p.name not in registered_scripts and p.name != "eda_skill.py"]
    undoc_py = [p.name for p in py_files if p.name != "eda_skill.py" and p.name not in documented]
    undoc_js = [p.name for p in js_files if p.name not in documented]

    for u in unregistered:
        errors.append(f"Script '{u}' is missing from scripts/eda_skill.py COMMANDS registry")
    for u in undoc_py:
        warnings.append(f"Script '{u}' is missing from SKILL.md and its linked references")
    for u in undoc_js:
        warnings.append(f"EDA JS '{u}' is missing from SKILL.md and its linked references")

    # 4. Broken relative Markdown links
    broken_links = _check_markdown_links()
    errors.extend(broken_links)

    # 5. Windows cp1252 subprocess.run(..., text=True) guard
    subproc_warns = _check_subprocess_utf8(py_files + modules)
    warnings.extend(subproc_warns)

    # 6. Privacy leak & __pycache__ scan
    leaks: list[str] = []
    for f in SKILL_DIR.rglob("*"):
        if ".git" in f.parts or not f.is_file():
            continue
        # Python bytecode embeds the local compilation path. Count caches separately.
        if f.parent.name == "__pycache__" and f.suffix == ".pyc":
            continue
        if f.name == "skill_doctor.py" or f.suffix.lower() in (".png", ".jpg", ".zip", ".pdf"):
            continue
        try:
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if LEAK_PAT.search(txt):
                leaks.append(f.relative_to(SKILL_DIR).as_posix())
        except Exception:
            pass
    if leaks:
        errors.append(f"Personal path or token leak detected in: {leaks}")

    pycache_dirs = [str(p.relative_to(SKILL_DIR)) for p in SKILL_DIR.rglob("__pycache__") if p.is_dir()]

    # 7. CLI dispatch target existence & EasyEDA JS syntax verification (`node --check`)
    missing_targets = [
        f"{cmd} -> {script}"
        for cmd, (script, _) in eda_skill.COMMANDS.items()
        if not (SCRIPTS_DIR / script).exists()
    ]
    for mt in missing_targets:
        errors.append(f"CLI command points to missing script: {mt}")

    js_syntax_errors: list[str] = []
    from eda_invoke import compose_script
    sources = {}
    for jf in [*js_files, SKILL_DIR / "examples/pulselab/route-C.js"]:
        try:
            sources[jf.name] = compose_script(jf, None, None)
        except (ValueError, OSError) as exc:
            js_syntax_errors.append(f"Missing or invalid EDA script dependency for {jf.name}: {exc}")
    if node_bin and sources:
        checker = (
            "const fs=require('fs');"
            "const AF=Object.getPrototypeOf(async function(){}).constructor;"
            "const bad=[];"
            "for(const [p,body] of Object.entries(JSON.parse(fs.readFileSync(0,'utf8')))){"
            "  try{ new AF(body); }"
            "  catch(e){ bad.push(p+': '+e.message); }"
            "}"
            "if(bad.length){ console.error(bad.join('\\n')); process.exit(1); }"
        )
        proc = subprocess.run(
            [node_bin, "-e", checker], input=json.dumps(sources),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            for ln in (proc.stderr or "").splitlines():
                if ln.strip():
                    js_syntax_errors.append(f"JS syntax error: {ln.strip()[:160]}")
    errors.extend(js_syntax_errors)

    return {
        "ok": len(errors) == 0,
        "environment": {
            "python": sys.version.split()[0],
            "nodeFound": bool(node_bin),
            "edaCliFound": bool(eda_bin),
        },
        "inventory": {
            "pythonTools": len(py_files),
            "pythonModules": len(modules),
            "cliSubcommands": len(eda_skill.COMMANDS),
            "edaJsScripts": len(js_files),
        },
        "checks": {
            "stdlibOnlyViolations": len(non_stdlib),
            "unregisteredScripts": len(unregistered),
            "missingCliTargets": len(missing_targets),
            "jsSyntaxErrors": len(js_syntax_errors),
            "brokenMarkdownLinks": len(broken_links),
            "subprocessEncodingWarnings": len(subproc_warns),
            "privacyLeaks": len(leaks),
            "pycacheCount": len(pycache_dirs),
        },
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify eda-concept-to-fab skill integrity, stdlib AST, links & environment.")
    ap.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = run_doctor()
    ok = res["ok"] and (not args.strict or len(res["warnings"]) == 0)
    res["ok"] = ok

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        inv = res["inventory"]
        env = res["environment"]
        print(
            f"[DOCTOR] {'PASS' if ok else 'FAIL'} | Python {env['python']} | Node={env['nodeFound']} | EDA_CLI={env['edaCliFound']} "
            f"| Tools={inv['pythonTools']}py / {inv['cliSubcommands']}cmd / {inv['edaJsScripts']}js "
            f"| Errors={len(res['errors'])} | Warnings={len(res['warnings'])}"
        )
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
