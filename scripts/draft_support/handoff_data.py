"""Transport only editable inputs and explicitly selected records. Never import executable output."""
from __future__ import annotations

import hashlib
import json
from pathlib import PureWindowsPath
import re

import draft_inventory as inventory
import draft_trial
from draft_support import bench_batch, bench_records, manual_files

FORMAT = "eda-concept-to-fab/handoff/1"
MAX_BYTES = 32 * 1024 * 1024
DOCUMENT = "handoff.json"
REQUIREMENTS = ("requireHandoff", "requireReview", "requireMeasured")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def read(path, limit=MAX_BYTES):
    if not inventory.regular(path):
        raise ValueError(f"找不到文件 · {path.name}")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"{path.name} 超过 {limit // 1024**2} MiB")
    return raw


def parse(text):
    data = json.loads(text.removeprefix("\ufeff"), object_pairs_hook=inventory.unique)
    if not isinstance(data, dict):
        raise ValueError("交接数据必须是 JSON 对象")
    encode(data)  # refuse nonfinite values and invalid Unicode, including in nested design data
    return data


def policy(args):
    return {"requireHandoff": args.strict or args.require_handoff,
            "requireReview": args.strict or args.require_review,
            "requireMeasured": args.strict or args.require_measured,
            "expectedSerials": [s.strip() for s in args.expected_serials or []], "only": args.only or []}


def check_policy(rules):
    if (not isinstance(rules, dict) or set(rules) != {*REQUIREMENTS, "expectedSerials", "only"}
            or any(type(rules[k]) is not bool for k in REQUIREMENTS)):
        raise ValueError("交接条件无效")
    for key in ("expectedSerials", "only"):
        values = rules[key]
        if (not isinstance(values, list) or not all(isinstance(v, str) and v and v == v.strip()
                and v.isprintable() and len(v.encode('utf-16-le')) <= 240 for v in values)
                or len(set(values)) != len(values)):
            raise ValueError(f"{key} 含有重复、空白或无效的编号")


def selected(args):
    """Expand directories again on final read to catch late additions and replacements."""
    return {key: bench_batch.expand(paths) if paths else []
            for key, paths in (("records", args.records), ("baseline", args.baseline))}


def collect(args, report):
    root = args.draft
    before = manual_files.inputs(root)
    state = inventory.inspect_draft(root, args.expected_manifest_sha256)
    if not state["ok"] or not state["fullInventory"]:
        raise ValueError("请先用 draft-check 核对完整草案 · " + " / ".join(state["failures"]))
    report["manifestSha256"] = state["manifestSha256"]
    files = inventory.recorded(root)[1]
    if manual_files.pending(root, before, files):
        raise ValueError("检测到尚未单独保存的手工文件或已填测试表，请先用 trial-draft 在副本中另存并核对")
    names = sorted(k for k in files if inventory.is_source(k)) + [inventory.MANIFEST]
    chosen = selected(args)
    evidence = {}
    total = 0

    def capture(path):
        nonlocal total
        raw = read(path, bench_records.MAX_BYTES)
        if path.suffix.lower() == ".csv":
            raise ValueError("请在实测工作台核对 CSV 来源和板号，另行导出本版 JSON 再交接")
        total += len(raw)
        if total > MAX_BYTES:
            raise ValueError("交接数据超过 32 MiB，请缩小本次交接范围")
        current = digest(raw)
        if evidence.setdefault(path, current) != current:
            raise ValueError("重复读取同一输入时内容不同，请核对原件")
        return raw.decode("utf-8")

    info = {"format": FORMAT, "policy": policy(args),
            "draft": {k: capture(root / k) for k in names},
            "review": capture(args.review) if args.review else None,
            **{key: [capture(path) for path in paths] for key, paths in chosen.items()}}
    if any(evidence[root / name] != before[0][name] for name in names):
        raise ValueError("读取期间草案已改变")

    def unchanged():
        return (before == manual_files.inputs(root) and selected(args) == chosen
                and all(inventory.regular(p) and inventory.sha(p) == sha for p, sha in evidence.items()))

    return encode({"data": info, "dataSha256": digest(encode(info))}), unchanged


def open_document(raw, expected):
    if len(raw) > MAX_BYTES:
        raise ValueError("交接文件超过 32 MiB，请缩小本次交接范围")
    if expected is not None and digest(raw) != expected.lower():
        raise ValueError("handoff.json 与独立提供的 SHA-256 不符")
    doc = parse(raw.decode("utf-8"))
    if set(doc) != {"data", "dataSha256"} or doc["dataSha256"] != digest(encode(doc["data"])):
        raise ValueError("交接内容或内部摘要发生变化，请核对原件")
    data = doc["data"]
    if (not isinstance(data, dict) or set(data) != {"format", "policy", "draft", "review", "records", "baseline"}
            or data["format"] != FORMAT or not isinstance(data["draft"], dict)
            or any(not isinstance(data[k], list) for k in ("records", "baseline"))):
        raise ValueError("无法识别交接文件结构或版本")
    check_policy(data["policy"])
    return data


def materialize(root, name, text):
    if not isinstance(text, str):
        raise ValueError(f"{name} 缺少原始 JSON 文本")
    raw = text.encode()
    if len(raw) > bench_records.MAX_BYTES:
        raise ValueError(f"{name} 超过 8 MiB")
    try:
        parse(text)
    except ValueError as error:
        raise ValueError(f"{name} 需要有效的 JSON · {error}") from error
    target = root / name
    target.parent.mkdir(exist_ok=True, parents=True)
    with target.open("xb") as stream:
        stream.write(raw)
    return target


def restore(data, root, expected):
    """Validate every name before touching a dynamic path, including on Windows."""
    files = data["draft"]
    manifest = materialize(root, inventory.MANIFEST, files.get(inventory.MANIFEST))
    if expected is not None and inventory.sha(manifest) != expected.lower():
        raise ValueError("原草案清单与指定的 SHA-256 不符")
    if set(inventory.read_record(manifest)) - {"format", "files", "policy", "pendingManualFiles", "pendingManualIds"}:
        raise ValueError("草案清单含有未知字段")
    _, prior, rules = inventory.history(root)
    names = {k for k in prior if inventory.is_source(k)}
    if set(files) != names | {inventory.MANIFEST}:
        raise ValueError("交接中的源文件与原清单不一致")
    for name in sorted(names):
        if inventory.is_sheet(name) and (not re.fullmatch(r"sch_plans/[\w-][\w. -]*_plan\.json", name)
                                         or PureWindowsPath(name).is_reserved()):
            raise ValueError("图页名不适合跨平台交接")
        path = materialize(root, name, files[name])
        if inventory.sha(path) != prior[name]:
            raise ValueError(f"设计源文件与草案清单的摘要不符 · {name}")
    for name, raw in draft_trial.exports(root).items():
        original = inventory.recorded_bytes(raw, prior[name])
        if original is None:
            raise ValueError(f"无法按图页重现原导出文件 · {name}")
        (root / name).write_bytes(original)
    return prior, rules


def rebuild(source, candidate, prior, rules, report):
    """Replay the original design constraints and compare independent exports to the issuer's fingerprints."""
    proof = {"policy": rules, "normalized": draft_trial.outcome(draft_trial.audit(source, check_inventory=False))}
    try:
        result = draft_trial.rebuild(source, candidate, {}, rules, proof)
        draft_trial.check_rebuilt(source, candidate, {}, result, proof)
    finally:
        if "recheck" in proof:
            report["design"] = proof["recheck"]
    actual = inventory.snapshot(candidate)

    def scope(files):
        return {k for k in files if inventory.is_source(k) or k in inventory.EXPORTS
                or k in inventory.HANDOFF_FILES or k.endswith("_preview.svg")}

    names = scope(prior)
    if names != scope(actual):
        raise ValueError("重建后的设计交付文件集合与原清单不同")
    mismatch = [k for k in sorted(names) if actual[k] != prior[k] and
                inventory.recorded_bytes((candidate / k).read_bytes(), prior[k]) is None]
    if mismatch:
        raise ValueError("重建后与原清单不符 · " + "、".join(mismatch))
    if inventory.manual_state(candidate) != inventory.manual_state(source):
        raise ValueError("另存文件的待核对记录不一致")
    report["design"].update(verified=proof["verified"], comparedFiles=len(names))
    return result["manifestSha256"]
