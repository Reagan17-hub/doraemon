"""Live JLCEDA work is confined to independent, newly staged copies."""
from __future__ import annotations

from contextlib import contextmanager

import trace_trial as files
from eda_invoke import resolve_cli_bin, unpack_files_map
from layout_compare import Layout, canonical, decode, digest, read_pin_map, require, write
from .editor import CopySession, unopened
from .looplab import Lab, blank, example, schematic
from . import return_bundle as bundle
from .return_paths import validate
from .return_plan import proposal
from .native import check_native
from .reopen import reopen

LAB = Lab("ViaLab", 10, 29, 2)
CASES = ("far", "single", "paired", "notch", "rescue")


@contextmanager
def private_copy(source, out):
    binary = resolve_cli_bin()
    source = source.absolute()
    out = out.absolute()
    require(not out.exists() and not out.resolve().is_relative_to(source.parent.resolve()),
            "Choose a new output folder outside the source project")
    unopened(binary, source)
    original = files.source_files(source)
    with files.stage(binary, "return", source, original) as index:
        yield binary, index, original
        unopened(binary, source)
        require(files.fingerprint(original) == files.fingerprint(files.source_files(source)),
                "Source changed during the trial. Discard the candidate.")


def prepare(out):
    """Start with an empty, calibrated four-layer page and board. Fetch teaching parts in the client."""
    source = LAB.root / "starter" / "ViaLab" / "ViaLab.eprj3"
    with private_copy(source, out) as (binary, index, raw):
        uid = blank(index, raw, LAB)
        with CopySession(binary, index, uid).open() as editor:
            payload, net, _, sheet = schematic(editor, LAB)
        with CopySession(binary, index, uid).open() as editor:
            outline = decode((LAB.root / "outline.json").read_bytes())
            result = editor.invoke("create_pcb_outline", "__BOARD_SPEC__", {**outline, **editor.scope})
            require(result["ok"] is True and result["outlineCreated"] and result["copperLayers"] == 4,
                    "Check ViaLab outline or physical stack")
            example(editor, LAB, "header", "__HEADER__", editor.scope)
        with CopySession(binary, index, uid).open() as editor:
            imported = example(editor, LAB, "import", "__UPDATE__", editor.scope)
            require(imported["saved"] and imported["imported"], "Import did not finish")
        with CopySession(binary, index, uid).open() as editor:
            plan = decode((LAB.root / "placement.json").read_bytes())
            for dry in (True, False):
                placed = editor.invoke("apply_pcb_placement", "__PCB_PLACE__", dict(plan, dryRun=dry, **editor.scope))
                require(placed["ok"] and not placed["missing"] and not placed["conflicts"]
                        and not placed["skippedLocked"] and len(placed["proposed" if dry else "moved"]) == LAB.parts,
                        "Incomplete placement or changed lock")
        with CopySession(binary, index, uid).open() as editor:
            preview = route(editor, "paired", True)
            snap = editor.capture()
            actual = {p["ref"] + "-" + p["pin"]: p["net"] for p in snap["layoutEvidence"]["pads"]}
            expected = {pin: name for name, pins in read_pin_map(net).items() for pin in pins}
            require(actual == {**expected, "U1-1": "", "U2-1": ""} and snap["ratlines"] == 20,
                    "Expected the unconnected teaching board and both NC pads")
        placed = files.source_files(index)
        files.identity(index, placed)
    out.mkdir(parents=True, exist_ok=False)
    files.copy_project(out / LAB.name, source.name, placed)
    unpack_files_map(payload, out)
    report = dict(parts=LAB.parts, pads=preview["pins"], nc=LAB.nc, ratlines=20,
                  schematicDrc=sheet["export"]["drc"], layers=4, componentLayer=71)
    write(out / "preparation.json", files.encoded(report))
    return report


def route(editor, variant, dry):
    cfg = dict(editor.scope, action="preview" if dry else "apply", dryRun=dry, variant=variant)
    result = editor.invoke((LAB.root / "vialab").as_posix(), "__VIALAB__", cfg)
    require(result.get("ok") is True and result.get("variant") == variant and result.get("pins") == LAB.pins
            and (result.get("preview") is True if dry else
                 result.get("saved") is True and result["count"] == 26 and result["holes"] == 11),
            "ViaLab drawing did not verify. Check the installed Pro version and teaching copy.")
    return result


def shift(editor, item, config, netlist):
    plan = proposal(item, config)
    # Baseline is captured afresh in the staging session, never inferred from the requested edit.
    data = editor.capture()
    baseline = Layout(item.view.path, data, digest(canonical(data).encode("utf8")))
    require(reopen(item.view, baseline, read_pin_map(netlist))["ok"], "Staged PCB differs from approved inputs")
    args = dict(editor.scope, moves=plan["moves"], reference=item.policy["reference"], dryRun=True)
    dry = editor.invoke("move_return_vias", "__MOVE_RETURNS__", args)
    require(dry.get("ok") is True and len(dry["chosen"]) == len(plan["moves"]), "Via preview failed")
    args.update(dryRun=False, expected=dry["chosen"])
    result = editor.invoke("move_return_vias", "__MOVE_RETURNS__", args)
    require(result["ok"] is True and result["saved"] is True and result["chosen"] == dry["chosen"],
            "Return via change did not save")
    return dry["chosen"]


def capture(source, out, netlist, policy, *, variant=None, trial=None):
    """Verify two independent sessions and publish only a fully bound set."""
    validate(policy)
    require(read_pin_map(netlist), "Provide a schematic netlist")
    require(not (variant and trial), "Use one edit per trial")
    with private_copy(source, out) as (binary, index, original):
        uid, _ = files.identity(index, original)
        with CopySession(binary, index, uid).open() as editor:
            if trial:
                approved, config = trial
                require(approved.policy == policy and approved.index == source, "Check approved via policy")
                chosen = shift(editor, approved, config, netlist)
            if variant:
                route(editor, variant, True)
                route(editor, variant, False)
            before = editor.capture()
        first = files.checked_files(index, original)
        with CopySession(binary, index, uid).open() as editor:
            after = editor.capture()
            result = editor.invoke("export_return_vias", "__RETURN_EXPORT__",
                                   dict(editor.scope, reference=policy["reference"]))
            require(result["projectId"] == editor.scope["projectId"], "Wrong export project")
        require(first == files.checked_files(index, original), "Reopen changed the project. Check the saved source.")
        witness = bundle.witnesses(before, after, result, netlist)
        candidate = bundle.measure(index, policy, witness)
        raw = files.source_files(index)
        if trial:
            bundle.comparable(approved, candidate)
            _, info = files.identity(index, raw)
            stamp = check_native(index, candidate.view, info, strict_lines=True, via_moves=chosen, four_layer=True)
            require(stamp == approved.report["nativeSha256"], "Other native records changed during the move")
            require(candidate.report["passed"], "Proposed return locations failed the reopened audit")
        elif not variant:
            require(files.fingerprint(raw) == files.fingerprint(original), "Read-only copy changed")
    return bundle.publish(out, source.name, policy, raw, witness)
