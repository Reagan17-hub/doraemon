"""Compare paired exports under one two-lead policy without modifying any project."""

from __future__ import annotations

import plane_trial as copper
from layout_compare import Layout, decode, digest, read_pin_map, require, write


def inspect_export(layout, archive, rules):
    from layout_support.bypass_legend import inspect

    result = inspect(archive, rules["minTextGapMm"])
    require(result["maskOpenings"] == len(layout.pads), "Top mask and pad count differ")
    if "printProfile" in rules:
        from layout_support.bypass_print import lettering

        check = lettering(archive, rules["printProfile"])
        # Translating an existing label cannot enlarge its font. Do not publish
        # a "repair" for undersized text or a different count of connected marks.
        require(check["clear"], "Review mark count, height and stroke with legend --print-profile first")
        result["lettering"] = {k: v for k, v in check.items() if k != "marks"}
    return {"legend": result, "exportPassed": result["clear"]}


def compare_exports(args, method, rank):
    raw, limits = args.net.read_bytes(), args.policy.read_bytes()
    nets, rules = read_pin_map(raw), method.policy(decode(limits))
    files = [(args.snapshot, args.gerber), *args.candidate]
    require(2 <= len(files) <= 17, "Compare one to sixteen paired exports")
    require(len({f.stem.casefold() for f, _ in files}) == len(files), "Use distinct snapshot names")

    def load(snap, gerber):
        return copper.assess(Layout.load(snap), copper.read_archive(gerber), rules, nets, method=method)

    first = load(*files[0])
    plan = method.audit(first.layout, first.plane, rules, explore=False)
    for i, (snap, archive) in enumerate(files):
        if i:
            ev = load(snap, archive)
            method.check_translation(first, ev, rules, nets)
            row = method.audit(ev.layout, ev.plane, rules, explore=False)["baseline"]
            plan["positions"].append(row)
        else:
            ev = first
            row = plan["baseline"]
        row.update(
            name=snap.stem,
            snapshotSha256=ev.layout.sha,
            gerberSha256=ev.registration["gerberSha256"],
            legend=ev.registration["legend"],
        )
        if not ev.accepted():
            row["eligible"] = False
            row["failures"].append("minTextGapMm")
    rows = [plan["baseline"], *plan["positions"]]
    ranking = sorted((row for row in rows if row["eligible"]), key=lambda row: rank(row, rules))
    winner = ranking[0]["name"] if ranking else None
    decision = "reject" if not ranking else "unchanged" if winner == files[0][0].stem else "recommend"
    result = dict(
        **plan,
        ok=bool(ranking),
        decision=decision,
        selectedFile=winner,
        registration=first.registration,
        comparison={"ranking": [r["name"] for r in ranking], "priorities": plan["priorities"]},
        netSha256=digest(raw),
        policySha256=digest(limits),
    )
    if args.out_html:
        write(args.out_html, method.render(first.layout, first.plane, rules, plan, result))
    return result
