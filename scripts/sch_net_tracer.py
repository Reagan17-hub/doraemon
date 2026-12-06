#!/usr/bin/env python3
"""
sch_net_tracer.py - Multi-Page Schematic Signal Tracer, BFS Path Finder & Interactive Net Explorer (`eda_skill.py sch-trace`).

Builds a unified electrical connectivity graph from declarative `sch_plans/*_plan.json` files
(and/or a Protel 2.0 `.net` netlist) and provides three schematic review/debug workflows:
  1. `trace`  : Inspect complete cross-sheet fanout of any net (`--net I2C1_SDA`), detecting
                floating single-pin nets and missing pull-ups on open-drain buses.
  2. `path`   : Shortest electrical signal path (BFS) between any two components (`--from U1 --to J1`),
                automatically bypassing GND/power rails by default so real signal chains emerge.
  3. `explore`: Generates a zero-CDN Interactive Schematic Net & Component Cross-Probe HTML
                (`sch_explorer.html`) for rapid peer review.

Usage:
  python scripts/sch_net_tracer.py trace --plans sch_plans/*_plan.json --net 3V3
  python scripts/sch_net_tracer.py path --plans sch_plans/*_plan.json --from J1 --to U1
  python scripts/sch_net_tracer.py explore --plans sch_plans/*_plan.json --out-html sch_explorer.html
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

POWER_NET_PAT = re.compile(r"^(GND|AGND|PGND|VSS|3V3|3\.3V|5V|VBUS|VBAT|VIN|VCC|VDD|1V8|12V|24V)$", re.IGNORECASE)


def _is_power_net(net: str) -> bool:
    return bool(POWER_NET_PAT.match((net or "").strip()))


def _parse_protel_net(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    comps: dict[str, dict] = {}
    nets: dict[str, list[dict]] = defaultdict(list)

    # Components: [ ... ]
    for blk in re.findall(r"\[(.*?)\]", text, re.S):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if lines:
            des = lines[0]
            fp = lines[1] if len(lines) > 1 else ""
            val = lines[2] if len(lines) > 2 else ""
            comps[des] = {"designator": des, "lcsc": "", "value": val, "footprint": fp, "sheet": path.name}

    # Nets: ( ... )
    for blk in re.findall(r"\((.*?)\)", text, re.S):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        net_name = lines[0]
        for token in lines[1:]:
            if "-" in token:
                des, pin = token.rsplit("-", 1)
                nets[net_name].append({"comp": des.strip(), "pin": pin.strip(), "sheet": path.name})
                comps.setdefault(des.strip(), {"designator": des.strip(), "lcsc": "", "value": "", "footprint": "", "sheet": path.name})

    return {"components": comps, "nets": dict(nets)}


def load_graph(plan_paths: list[Path], netlist_path: Path | None = None) -> dict:
    comps: dict[str, dict] = {}
    nets: dict[str, list[dict]] = defaultdict(list)
    seen_edges: set[tuple[str, str, str]] = set()

    def add_edge(net_name: str, comp: str, pin: str, sheet: str) -> None:
        net_name, comp, pin = net_name.strip(), comp.strip(), pin.strip()
        if not net_name or not comp:
            return
        k = (net_name, comp, pin)
        if k in seen_edges:
            return
        seen_edges.add(k)
        nets[net_name].append({"comp": comp, "pin": pin, "sheet": sheet})
        comps.setdefault(comp, {"designator": comp, "lcsc": "", "value": "", "footprint": "", "sheet": sheet})

    for pp in plan_paths:
        if not pp.exists():
            continue
        plan = json.loads(pp.read_text(encoding="utf-8-sig"))
        sheet = str(plan.get("pageName") or pp.stem)
        for c in plan.get("components") or []:
            des = str(c.get("designator") or "").strip()
            if des:
                comps[des] = {
                    "designator": des,
                    "lcsc": str(c.get("lcsc") or ""),
                    "value": str(c.get("value") or c.get("name") or ""),
                    "footprint": str(c.get("footprint") or ""),
                    "sheet": sheet,
                }
        for conn in plan.get("connections") or []:
            net = str(conn.get("net") or "").strip()
            for ep_key in ("from", "to"):
                ep = str(conn.get(ep_key) or "")
                if "." in ep:
                    d, pn = ep.split(".", 1)
                    add_edge(net, d, pn, sheet)
        for bus in plan.get("buses") or []:
            net = str(bus.get("net") or "").strip()
            for tap in bus.get("taps") or []:
                if "." in str(tap):
                    d, pn = str(tap).split(".", 1)
                    add_edge(net, d, pn, sheet)
        for group_key in ("sideStubs", "staircases"):
            for grp in plan.get(group_key) or []:
                des = str(grp.get("comp") or grp.get("ref") or "").strip()
                for p in grp.get("pins") or []:
                    add_edge(str(p.get("net") or ""), des, str(p.get("pin") or ""), sheet)

    if netlist_path and netlist_path.exists():
        nl = _parse_protel_net(netlist_path)
        for des, info in nl["components"].items():
            comps.setdefault(des, info)
        for net, conns in nl["nets"].items():
            for c in conns:
                add_edge(net, c["comp"], c["pin"], c["sheet"])

    # Build reverse comp -> pins list
    comp_pins: dict[str, list[dict]] = defaultdict(list)
    for net, conns in sorted(nets.items()):
        for c in conns:
            comp_pins[c["comp"]].append({"pin": c["pin"], "net": net, "sheet": c["sheet"]})

    return {"components": comps, "nets": dict(nets), "compPins": dict(comp_pins)}


def trace_net(graph: dict, net_name: str) -> dict:
    # Case-insensitive lookup fallback
    target = net_name
    if target not in graph["nets"]:
        for k in graph["nets"]:
            if k.upper() == net_name.upper():
                target = k
                break
    conns = graph["nets"].get(target)
    if conns is None:
        return {"ok": False, "net": net_name, "error": f"Net '{net_name}' not found in schematic graph."}

    enriched = []
    sheets = sorted({c["sheet"] for c in conns})
    has_resistor = False
    for c in conns:
        info = graph["components"].get(c["comp"], {})
        if c["comp"].upper().startswith("R"):
            has_resistor = True
        enriched.append({**c, "lcsc": info.get("lcsc", ""), "value": info.get("value", "")})

    warnings: list[str] = []
    if len(enriched) < 2:
        warnings.append(f"Single-pin floating net '{target}' (only 1 connection: {enriched[0]['comp']}.{enriched[0]['pin']}).")
    if re.search(r"SDA|SCL|NRST|RESET", target, re.IGNORECASE) and not has_resistor:
        warnings.append(f"Open-drain/reset net '{target}' has no resistor (R*) attached — check pull-up resistor.")

    return {
        "ok": len(enriched) >= 2,
        "net": target,
        "isPower": _is_power_net(target),
        "fanout": len(enriched),
        "sheets": sheets,
        "connections": enriched,
        "warnings": warnings,
    }


def find_signal_path(graph: dict, src: str, dst: str, include_power: bool = False) -> dict:
    if src not in graph["components"]:
        return {"ok": False, "error": f"Source component '{src}' not found."}
    if dst not in graph["components"]:
        return {"ok": False, "error": f"Destination component '{dst}' not found."}
    if src == dst:
        return {"ok": True, "from": src, "to": dst, "hops": 0, "path": [{"comp": src}]}

    # Build component adjacency via shared nets
    adj: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    for net, conns in graph["nets"].items():
        if not include_power and _is_power_net(net):
            continue
        for i in range(len(conns)):
            for j in range(i + 1, len(conns)):
                a, b = conns[i], conns[j]
                if a["comp"] == b["comp"]:
                    continue
                adj[a["comp"]].append((b["comp"], net, a["pin"], b["pin"]))
                adj[b["comp"]].append((a["comp"], net, b["pin"], a["pin"]))

    q = deque([(src, [])])
    visited = {src}
    while q:
        cur, trail = q.popleft()
        for nxt, net, p_from, p_to in adj.get(cur, []):
            if nxt in visited:
                continue
            step = {"from": f"{cur}.{p_from}", "net": net, "to": f"{nxt}.{p_to}"}
            new_trail = trail + [step]
            if nxt == dst:
                return {"ok": True, "from": src, "to": dst, "hops": len(new_trail), "path": new_trail}
            visited.add(nxt)
            q.append((nxt, new_trail))

    return {
        "ok": False,
        "from": src,
        "to": dst,
        "error": f"No signal path found between '{src}' and '{dst}' (include_power={include_power}).",
    }


def render_explorer_html(graph: dict, title: str = "Schematic Signal Explorer") -> str:
    payload = {
        "components": sorted(graph["components"].values(), key=lambda c: c["designator"]),
        "nets": [
            {
                "name": k,
                "isPower": _is_power_net(k),
                "fanout": len(v),
                "sheets": sorted({x["sheet"] for x in v}),
                "conns": v,
            }
            for k, v in sorted(graph["nets"].items())
        ],
        "compPins": graph["compPins"],
    }
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>{html.escape(title)}</title>
<style>
  :root{{--bg:#0b1120;--panel:#111827;--card:#1e293b;--border:#334155;--text:#f1f5f9;--muted:#94a3b8;--accent:#38bdf8;--warn:#f59e0b;--ok:#10b981;}}
  *{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;height:100vh;display:flex;flex-direction:column}}
  header{{background:var(--panel);border-bottom:1px solid var(--border);padding:12px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
  header h1{{margin:0;font-size:16px}} .meta{{font-size:12px;color:var(--muted)}}
  input{{background:#0f172a;border:1px solid var(--border);color:var(--text);padding:6px 10px;border-radius:6px;width:260px}}
  main{{flex:1;display:grid;grid-template-columns:300px 300px 1fr;min-height:0}}
  .col{{border-right:1px solid var(--border);overflow-y:auto;padding:12px}}
  .col h2{{margin:0 0 10px;font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}}
  .item{{padding:7px 10px;border-radius:6px;cursor:pointer;display:flex;justify-content:space-between;align-items:center;font-size:12.5px;margin-bottom:4px;background:#0f172a;border:1px solid transparent}}
  .item:hover{{border-color:var(--accent)}} .item.sel{{background:#172554;border-color:var(--accent)}}
  .tag{{font-size:10px;padding:2px 6px;border-radius:999px;background:#334155;color:#e2e8f0}}
  .tag.pwr{{background:#7c2d12;color:#fed7aa}} .tag.flt{{background:#7f1d1d;color:#fecaca}}
  .detail{{padding:18px;overflow-y:auto}}
  .card{{background:var(--panel);border:1px solid var(--border);border-radius:8px;padding:16px;margin-bottom:14px}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th,td{{padding:7px 10px;border-bottom:1px solid #1e293b;text-align:left}}
  th{{color:var(--muted)}} a.jump{{color:var(--accent);cursor:pointer;text-decoration:underline}}
</style></head><body>
<header>
  <div><h1>{html.escape(title)}</h1><div class="meta" id="statsLine"></div></div>
  <input id="q" type="text" placeholder="Filter nets or components..." oninput="renderLists()"/>
</header>
<main>
  <div class="col"><h2>Nets</h2><div id="netList"></div></div>
  <div class="col"><h2>Components</h2><div id="compList"></div></div>
  <div class="detail" id="detailPane"><div class="card">Select any Net or Component to inspect cross-sheet connectivity.</div></div>
</main>
<script>
const G = {data_json};
document.getElementById('statsLine').textContent = G.nets.length + ' Nets | ' + G.components.length + ' Components | ' + G.nets.filter(n => n.fanout < 2).length + ' Single-Pin Nets';
let selType = null, selId = null;

function renderLists(){{
  const q = (document.getElementById('q').value || '').trim().toUpperCase();
  const nl = document.getElementById('netList'); nl.innerHTML = '';
  G.nets.filter(n => !q || n.name.toUpperCase().includes(q)).forEach(n => {{
    const div = document.createElement('div');
    div.className = 'item' + (selType==='net' && selId===n.name ? ' sel' : '');
    const cls = n.fanout < 2 ? 'tag flt' : (n.isPower ? 'tag pwr' : 'tag');
    div.innerHTML = '<span>' + n.name + '</span><span class="' + cls + '">' + n.fanout + '</span>';
    div.onclick = () => showNet(n.name);
    nl.appendChild(div);
  }});
  const cl = document.getElementById('compList'); cl.innerHTML = '';
  G.components.filter(c => !q || (c.designator + ' ' + c.lcsc + ' ' + c.value).toUpperCase().includes(q)).forEach(c => {{
    const div = document.createElement('div');
    div.className = 'item' + (selType==='comp' && selId===c.designator ? ' sel' : '');
    div.innerHTML = '<span><b>' + c.designator + '</b> ' + (c.lcsc || '') + '</span><span class="tag">' + c.sheet + '</span>';
    div.onclick = () => showComp(c.designator);
    cl.appendChild(div);
  }});
}}

function showNet(name){{
  selType = 'net'; selId = name; renderLists();
  const n = G.nets.find(x => x.name === name); if (!n) return;
  let rows = n.conns.map(c => '<tr><td><a class="jump" onclick="showComp(\\'' + c.comp + '\\')">' + c.comp + '</a></td><td><code>' + c.pin + '</code></td><td>' + c.sheet + '</td></tr>').join('');
  document.getElementById('detailPane').innerHTML =
    '<div class="card"><h3>Net: <code>' + n.name + '</code> (' + n.fanout + ' pins across ' + n.sheets.join(', ') + ')</h3>' +
    '<table><thead><tr><th>Component</th><th>Pin</th><th>Sheet</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
}}

function showComp(des){{
  selType = 'comp'; selId = des; renderLists();
  const c = G.components.find(x => x.designator === des); if (!c) return;
  const pins = G.compPins[des] || [];
  let rows = pins.map(p => '<tr><td><code>' + p.pin + '</code></td><td><a class="jump" onclick="showNet(\\'' + p.net + '\\')">' + p.net + '</a></td><td>' + p.sheet + '</td></tr>').join('');
  document.getElementById('detailPane').innerHTML =
    '<div class="card"><h3>Component: <code>' + c.designator + '</code> | LCSC: ' + (c.lcsc || '-') + ' | Sheet: ' + c.sheet + '</h3>' +
    '<table><thead><tr><th>Pin</th><th>Connected Net</th><th>Sheet</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
}}

renderLists();
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-page schematic signal tracer, BFS path finder & interactive HTML explorer.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, hlp in [("trace", "Trace fanout & ERC warnings for one net"), ("path", "Find shortest signal path between two components"), ("explore", "Generate interactive zero-CDN HTML schematic net explorer")]:
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("--plans", type=Path, nargs="*", default=[], help="Schematic plan JSON files")
        sp.add_argument("--netlist", type=Path, help="Optional Protel 2.0 .net netlist")
        sp.add_argument("--json", action="store_true")
        if name == "trace":
            sp.add_argument("--net", required=True, help="Net name to trace")
        elif name == "path":
            sp.add_argument("--from", dest="src", required=True, help="Start component designator (e.g. J1)")
            sp.add_argument("--to", dest="dst", required=True, help="Target component designator (e.g. U1)")
            sp.add_argument("--include-power", action="store_true", help="Allow traversing through GND/power rails")
        else:
            sp.add_argument("--out-html", type=Path, required=True, help="Output sch_explorer.html path")
            sp.add_argument("--title", default="Schematic Signal Explorer")

    args = ap.parse_args()
    graph = load_graph(args.plans, args.netlist)

    if args.cmd == "trace":
        res = trace_net(graph, args.net)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            if "error" in res:
                print(f"[SCH-TRACE] FAIL: {res['error']}")
                return 1
            print(f"[SCH-TRACE] Net '{res['net']}' | Fanout={res['fanout']} | Sheets={res['sheets']}")
            for c in res["connections"]:
                print(f"  - {c['comp']}.{c['pin']} ({c['lcsc'] or '-'}) [{c['sheet']}]")
            for w in res["warnings"]:
                print(f"  [WARN] {w}")
        return 0 if res.get("ok") else 1

    if args.cmd == "path":
        res = find_signal_path(graph, args.src, args.dst, include_power=args.include_power)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            if not res["ok"]:
                print(f"[SCH-PATH] FAIL: {res['error']}")
                return 1
            chain = " -> ".join(f"{s['from']} ==[{s['net']}]==> {s['to']}" for s in res["path"])
            print(f"[SCH-PATH] PASS ({res['hops']} hops): {chain or args.src}")
        return 0 if res.get("ok") else 1

    args.out_html.parent.mkdir(parents=True, exist_ok=True)
    args.out_html.write_text(render_explorer_html(graph, title=args.title), encoding="utf-8")
    summary = {"ok": True, "outHtml": str(args.out_html), "netCount": len(graph["nets"]), "componentCount": len(graph["components"])}
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(f"[SCH-EXPLORE] Built {args.out_html} ({summary['netCount']} nets, {summary['componentCount']} components)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
