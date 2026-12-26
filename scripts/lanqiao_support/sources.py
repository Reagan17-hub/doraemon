"""Verify selected paper bytes, without opening PDF content or extracting archives."""
from __future__ import annotations

import hashlib
import os
import stat
import zipfile
from pathlib import Path


def sources(papers: list[dict]) -> list[dict]:
    files = []
    for paper in papers:
        files.append(paper["source"])
        if paper["objective"]:
            files.append(paper["objective"]["source"])
    return files


def _digest(stream) -> str:
    # Each reference paper in this set is under 2 MiB.
    block = stream.read(2 * 1024 * 1024 + 1)
    if len(block) > 2 * 1024 * 1024:
        return "oversize"
    return hashlib.sha256(block).hexdigest()


def _ordinary(path: Path, directory: bool) -> bool:
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    return kind(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _directory(folder: Path, found: dict[str, list]) -> None:
    for base, dirs, files in os.walk(folder, followlinks=False):
        root = Path(base)
        dirs[:] = [d for d in dirs if _ordinary(root / d, True)]
        for name in files:
            if name in found:
                found[name].append(root / name)
    for name, matches in found.items():
        if len(matches) == 1:
            path = matches[0]
            if _ordinary(path, False):
                with path.open("rb") as stream:
                    found[name] = [_digest(stream)]
            else:
                found[name] = ["non-regular"]


def _archive(path: Path, found: dict[str, list]) -> None:
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if name in found and not entry.is_dir():
                found[name].append(entry)
        for name, matches in found.items():
            if len(matches) == 1:
                entry = matches[0]
                if entry.file_size > 2 * 1024 * 1024 or stat.S_ISLNK(entry.external_attr >> 16):
                    found[name] = ["non-regular"]
                elif entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or entry.flag_bits & 1:
                    raise ValueError(f"试卷条目不支持加密或该压缩格式 · {name}")
                else:
                    with archive.open(entry) as stream:
                        found[name] = [_digest(stream)]


def verify(path: Path, papers: list[dict]) -> dict:
    reference = {item["file"]: item["sha256"] for item in sources(papers)}
    found = {name: [] for name in reference}
    if path.is_dir():
        _directory(path, found)
    elif path.is_file() and zipfile.is_zipfile(path):
        _archive(path, found)
    else:
        raise ValueError("请提供真题文件夹或 ZIP")
    issues = []
    for name, expected in reference.items():
        values = found[name]
        if values != [expected]:
            reason = "missing" if not values else "duplicate" if len(values) > 1 else "different"
            issues.append({"file": name, "reason": reason})
    return {"files": len(found), "matched": len(found) - len(issues), "issues": issues}
