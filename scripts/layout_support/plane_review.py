"""Portable, inert report data. Source names are always text, never markup."""

from pathlib import Path

from layout_compare import canonical, require

TEMPLATE = Path(__file__).resolve().parents[2] / "resources" / "plane-reference.template.html"


def fill_template(path, data):
    text = canonical(data).replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    template = path.read_text(encoding="utf-8")
    require(template.count("@@PLANE@@") == 1, "Plane report template missing data slot")
    return template.replace("@@PLANE@@", text).encode("utf-8")


def render_scan(layout, plane, result):
    """Full-board overview. Keep unmeasurable rows separate from the measured ones."""
    tracks = [
        [t["x1_mm"], t["y1_mm"], t["x2_mm"], t["y2_mm"], t["width_mm"], t["net"]]
        for t in layout.data["tracks"]
        if t["layer"] == 1
    ]
    data = dict(
        result=result,
        ground=vars(plane),
        bounds=layout.data["board_outline"],
        tracks=tracks,
        snapshot=layout.sha,
    )
    return fill_template(TEMPLATE.with_name("plane-scan.template.html"), data)


def render(layout, plane, rules, plan, record):
    source = layout.data["planeExport"]
    rows = [
        dict(name=a["name"], status=a["status"], after=a["checks"]["after"], measured=a.get("measured"))
        for a in (record or {}).get("attempts", [])
    ]
    data = dict(
        rules=rules,
        net=plan["net"],
        base=plan["baseline"],
        positions=plan["positions"],
        shortlist=[item["name"] for item in plan["shortlist"]],
        attempts=rows,
        stop=plan.get("stop"),
        decision=(record or {}).get("decision", "preview"),
        ground=vars(plane),
        coverage=(record or {}).get("coverage"),
        bounds=layout.data["board_outline"],
        pads=list(layout.pads.values()),
        other=[
            [t["x1_mm"], t["y1_mm"], t["x2_mm"], t["y2_mm"], t["width_mm"]]
            for t in layout.data["tracks"]
            if t["layer"] == 1 and t["net"] != plan["net"]
        ],
        snapshot=layout.sha,
        artwork=source["gerberSha256"],
    )
    return fill_template(TEMPLATE, data)
