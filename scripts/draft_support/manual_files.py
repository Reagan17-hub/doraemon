"""Identify operator work separately from files owned by the draft generator."""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil

import draft_inventory as inventory


BENCH_LOG = "bench_test_log.csv"
APP_SUFFIXES = {".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".ino", ".py", ".s", ".ld", ".rs"}
CACHES = {"__pycache__", "build", "dist", "node_modules", "venv", "out"}


def user_files(root: Path) -> dict[str, str]:
    """Only read the worksheet and application source, never a whole workspace or a build cache."""
    paths = []
    if inventory.regular(root / BENCH_LOG):
        paths.append(root / BENCH_LOG)

    def visit(directory):
        for path in sorted(directory.iterdir()):
            if path.name.startswith(".") or path.name.casefold() in CACHES:
                continue
            if path.is_dir():
                if inventory.regular(path, directory=True):
                    visit(path)
            elif path.suffix.lower() in APP_SUFFIXES and inventory.regular(path):
                if path.relative_to(root).as_posix() not in inventory.HANDOFF_FILES:
                    paths.append(path)

    if inventory.regular(root / "firmware", directory=True):
        visit(root / "firmware")
    return {p.relative_to(root).as_posix(): inventory.sha(p) for p in paths}


def inputs(root: Path) -> tuple[dict, dict]:
    current = inventory.snapshot(root)
    if inventory.regular(root / inventory.MANIFEST):
        current[inventory.MANIFEST] = inventory.sha(root / inventory.MANIFEST)
    return current, user_files(root)


def copy_checked(source, dest, expected):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, dest.open("xb") as dst:
        shutil.copyfileobj(src, dst, length=1024 * 1024)
    if inventory.sha(dest) != expected:
        raise ValueError(f"复制过程中输入发生变化，请重新运行 · {source.name}")


def _empty_log(root, generated):
    if generated is not None:
        return (generated / BENCH_LOG).read_bytes()
    from bringup_testplan import generate_testplan, render_csv

    try:
        spec = inventory.read_record(root / "design_spec.json")
        return render_csv(generate_testplan(spec))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
        # Missing or damaged design inputs cannot establish that a worksheet is disposable.
        return None


def pending(root, files, prior, generated=None):
    """Compare with the actual regenerated files when available, including on legacy drafts."""
    managed, user = files
    result = dict(user)
    if BENCH_LOG in user:
        empty = _empty_log(root, generated)
        if empty is not None and inventory.recorded_bytes(empty, user[BENCH_LOG]) is not None:
            del result[BENCH_LOG]
    for name, digest in managed.items():
        if not name.startswith("firmware/"):
            continue
        # A review may have been made *after* editing firmware. Its digest alone is
        # not evidence that the bytes can be reproduced by the generator.
        if generated is not None:
            path = generated / name
            if inventory.regular(path) and inventory.recorded_bytes(path.read_bytes(), digest) is not None:
                continue
        elif prior.get(name) == digest:
            continue
        result[name] = digest
    return result


def identities(files):
    """Bind a pending file to its relative path and bytes without publishing the path or contents."""
    return {hashlib.sha256((name + "\0" + digest).encode()).hexdigest() for name, digest in files.items()}


def include(record, files):
    if not files:
        return
    old = set(record.get("pendingManualIds", []))
    new = identities(files) - old
    # v10.37 stored a count only. Do not clear that count when new evidence is added.
    record["pendingManualFiles"] = record.get("pendingManualFiles", 0) + len(new)
    record["pendingManualIds"] = sorted(old | new)
