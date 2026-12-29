"""Build a self-contained, local inspection page from audited Gerber coordinates."""
from pathlib import Path
from layout_compare import canonical, require


def dataset(e):
    report = e.report
    return dict(
        name=report["case"], board=e.index.stem, bounds=e.view.data["board_outline"],
        sha=report["manifestSha256"], policy=e.policy, ok=report["passed"],
        covered=report["covered"], total=report["transitions"], counts=report["summary"],
        drc=report["drc"], wires=report["ratlines"],
        changes=report["switches"], runs=report["runs"], length=report["signalLengthMm"],
        checks=e.copper.checks, vias=e.copper.rows,
        tracks=[[l, *t] for l, art in [("L1", e.copper.top), ("L4", e.copper.bottom)] for t in art.tracks],
        pads=e.copper.top.pads, drills=sorted(e.copper.holes.items()),
        planes={k: dict(rings=p.rings, strokes=p.strokes) for k, p in e.copper.planes.items()},
    )


def render(items, *, lab=False):
    require(items, "No return via evidence")
    rows = [dataset(e) for e in items]
    if lab:
        for i, row in enumerate(rows):
            row["experiment"] = "完整地层" if i < 3 else "L3 缺口"
    raw = canonical(rows).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    return template.replace("/*EVIDENCE*/[]", raw).encode("utf8")
