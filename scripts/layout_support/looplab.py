"""Rebuild the small teaching boards using the installed Pro client and its component library."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import plane_trial as trial
import trace_trial as files
from eda_invoke import resolve_cli_bin, unpack_files_map
from eprj3_inspector import inspect_folder
from layout_compare import (
    Layout,
    canonical,
    decode,
    digest,
    read_pin_map,
    require,
    write,
)

from .editor import CopySession, unopened
from .reopen import reopen


@dataclass(frozen=True)
class Lab:
    name: str
    parts: int
    pins: int
    nc: int

    @property
    def root(self):
        return Path(__file__).resolve().parents[2] / "examples" / self.name.lower()


LOOP = Lab("LoopLab", 5, 15, 1)


def blank(index, raw, lab):
    doc = decode(raw[index.name])
    profile = doc["profile"]
    info = inspect_folder(index)
    require(
        index.name == lab.name + ".eprj3"
        and doc["friendlyName"] == lab.name
        and info["passed"]
        and not info["components"]
        and len(info["pcbs"]) == 1
        and all(len(profile[k]) == 1 for k in ("boards", "schematics", "sheets", "pcbs"))
        and not any(profile.get(k) for k in ("blockSymbols", "simSchematics", "simulations")),
        f"Use an empty {lab.name}.eprj3 file project with a linked P1 and one empty PCB",
    )
    (board,) = profile["boards"]
    (sch,) = profile["schematics"]
    (page,) = profile["sheets"].values()
    (pcb,) = profile["pcbs"]
    require(
        page["title"] == "P1"
        and page["schematic_uuid"] == sch
        and profile["pcbs"][pcb]["board"] == profile["schematics"][sch]["board"] == board,
        "Link P1 and the PCB to one board",
    )
    return pcb


def example(editor, lab, name, var, data):
    result = editor.invoke((lab.root / name).as_posix(), var, data)
    require(result.get("ok") is True, lab.name + " " + name + " failed")
    return result


def schematic(editor, lab):
    page = example(editor, lab, "activate", "__EXPECTED__", editor.scope)
    require(page.get("pageName") == "P1", "Select empty P1")
    inputs = decode((lab.root / "P1-plan.json").read_bytes())
    built = editor.invoke(
        "build_sch_sheet", "__SCH_PLAN__", dict(inputs, projectId=editor.scope["projectId"])
    )
    require(
        built.get("ok") is True
        and built["componentsPlaced"] == lab.parts
        and built["noConnectCount"] == lab.nc,
        "Verify the teaching parts, symbols and NC pins",
    )
    grid = editor.invoke("verify_sch_grid")
    style = editor.invoke("audit_sch_aesthetics")
    require(
        grid.get("ok") is True
        and grid["totalPinsChecked"] == lab.pins
        and grid["offGridPinCount"] == 0
        and grid["missingFootprintCount"] == 0
        and style.get("ok") is True
        and style["issueCount"] == 0,
        "Review pin grid, symbols and sheet layout",
    )
    export = editor.invoke(
        "export_sch_audit",
        "__SCH_CFG__",
        dict(prefix=lab.name, widthPx=2340, defaultRegion=dict(minX=0, minY=0, maxX=1170, maxY=825)),
    )
    require(
        export.get("ok") is True
        and export["drc"]["passed"] is True
        and export["drc"]["totalCount"] == 0
        and export["pageCount"] == 1
        and export["manifestComplete"] is True
        and export["componentManifestCount"] == lab.parts
        and export["pages"][0]["rendered"] is True,
        "Review the exported schematic and DRC",
    )
    payload = export.pop("files")
    require(
        set(payload) == {lab.name + k for k in ("_P1.png", "_NET.net", "_sch_manifest.json")}
        and payload[lab.name + "_NET.net"]["encoding"] == "utf8",
        "Incomplete schematic export",
    )
    raw = payload[lab.name + "_NET.net"]["data"].encode("utf8")
    nets = read_pin_map(raw)

    def normalized(table):
        return {k: sorted(v) for k, v in table.items()}

    require(
        normalized(nets) == normalized(read_pin_map((lab.root / (lab.name + ".net")).read_bytes())),
        "Schematic differs from the approved teaching networks",
    )
    return payload, raw, nets, dict(grid=grid, layout=style, build=built, export=export)


def place(editor, lab, placement_file):
    example(editor, lab, "import", "__UPDATE__", editor.scope)
    outline = decode((lab.root / "outline.json").read_bytes())
    placement = decode((lab.root / placement_file).read_bytes())
    board = editor.invoke("create_pcb_outline", "__BOARD_SPEC__", {**outline, **editor.scope})
    require(board.get("ok") is True, "Cannot create the board outline")
    for dry in (True, False):
        result = editor.invoke(
            "apply_pcb_placement", "__PCB_PLACE__", dict(placement, dryRun=dry, **editor.scope)
        )
        require(
            result.get("ok") is True
            and not result["missing"]
            and not result["conflicts"]
            and not result["skippedLocked"],
            "Check PCB placement",
        )


def route(editor, lab, options):
    for action in ("preview", "apply"):
        report = example(
            editor,
            lab,
            lab.name.lower(),
            "__" + lab.name.upper() + "__",
            dict(**editor.scope, **options, action=action, dryRun=action == "preview"),
        )
    require(report["saved"] is True and report["remaining"] == 0, "Incomplete teaching PCB")
    return editor.capture()


def demo(args, method):
    large = getattr(args, "large_type", False)
    value = getattr(args, "value_mark", False)
    recipe = "large-type.json" if large else "power-first.json" if value else "policy.json"
    return rebuild(args, method, LOOP, 23, dict(valueMark=value, largeType=large), recipe)


def rebuild(args, method, lab, count, options, recipe, *, placement="placement.json", review_path=None):
    require(not args.project.is_symlink(), "Use an ordinary local .eprj3 file")
    source = args.project.resolve(strict=True)
    root = args.out_dir.resolve()
    require(
        not root.exists()
        and not root.is_relative_to(source.parent)
        and not any(p.exists() and p.samefile(source.parent) for p in root.parents),
        "Choose a fresh output outside the source project",
    )
    binary = resolve_cli_bin(args.cli_bin)
    unopened(binary, source)
    original = files.source_files(source)
    uid = blank(source, original, lab)
    policy = (lab.root / recipe).read_bytes()
    rules = method.policy(decode(policy))
    with files.stage(binary, lab.name.lower(), source, original) as copy:
        with CopySession(binary, copy, uid).open() as editor:
            payload, raw, nets, sheet = schematic(editor, lab)
        with CopySession(binary, copy, uid).open() as editor:
            place(editor, lab, placement)
        # 4.1.126 normalises newly imported rules and the stack on first reopen.
        # Take both routing snapshots against that persisted configuration.
        with CopySession(binary, copy, uid).open() as editor:
            snap = route(editor, lab, options)
        data = (canonical(snap) + "\n").encode("utf8")
        before = Layout(Path("before.json"), snap, digest(data))
        files.check_source(before, nets)
        saved = files.source_files(copy)
        evidence = trial.read_capture(binary, copy, uid, "baseline", saved, rules, nets, method)
        report = reopen(before, evidence.layout, nets)
        require(report["ok"], "Control changed on reopen. " + " | ".join(report["failures"]))
        require(report["after"]["tracks"] == count and evidence.accepted(), "Check control traces and silk")
        require(evidence.hashes == files.fingerprint(saved), "Saved project changed during readback")
        if review_path:
            review, details = review_path(evidence, raw, rules)
        else:
            plan = method.audit(evidence.layout, evidence.plane, rules)
            require(plan["shortlist"], "Check changed library geometry and approved offsets")
            review = method.render(
                evidence.layout,
                evidence.plane,
                rules,
                plan,
                dict(decision="plan", registration=evidence.registration),
            )
            details = dict(screened=plan["screened"])
    unopened(binary, source)
    require(files.source_files(source) == original, "Original changed during the exercise")
    root.mkdir(exist_ok=False, parents=True)
    files.copy_project(root / source.stem, source.name, saved)
    unpack_files_map(payload, root)
    require((root / (lab.name + "_NET.net")).read_bytes() == raw, "Exported netlist bytes changed")
    result = dict(
        ok=True,
        decision="demo",
        project=f"{source.stem}/{source.name}",
        **options,
        netSha256=digest(raw),
        policySha256=digest(policy),
        schematic=sheet,
        board=report,
        baseline=evidence.describe(),
        **details,
    )
    write(root / "before.json", data)
    write(root / "baseline.json", (canonical(evidence.layout.data) + "\n").encode("utf8"))
    write(root / "baseline.zip", evidence.archive)
    write(root / "policy.json", policy)
    write(root / "review.html", review)
    write(root / "demo.json", files.encoded(result))
    return result
