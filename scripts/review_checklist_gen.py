#!/usr/bin/env python3
"""
review_checklist_gen.py - Tailored Interactive Pre-Tapeout Hardware Design Review App (`eda_skill.py review-ui`).

Reads `design_spec.json` and dynamically generates a zero-CDN, single-file Interactive Hardware
Design Review Workbench (`design_review_checklist.html`) tailored to the board's actual subsystems
(Power, MCU, PCB DFM, Assembly, plus conditional USB-C/ESD, LiPo/Charger, Wireless RF, Motor/Inductive,
and CAN/RS485 sections):
  - Tri-state Pass / N/A / Flag Issue toggles + reviewer notes persisted in `localStorage`
  - Real-time readiness progress bar & flagged-issue counter
  - One-click `Export Signed Markdown` button downloading `DESIGN_REVIEW_SIGNOFF.md`

Usage:
  python scripts/review_checklist_gen.py --spec design_spec.json --out design_review_checklist.html
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path


def build_checklist_items(spec: dict) -> list[dict]:
    corpus = json.dumps(spec, ensure_ascii=False).upper()
    mech = spec.get("mechanical_and_stackup") or {}
    layers = int(mech.get("copper_layers", 4))
    mcu = (spec.get("pin_allocation") or {}).get("mcu") or "MCU"
    rails = ", ".join(str(r.get("net")) for r in ((spec.get("power_budget") or {}).get("rails") or [])) or "3V3/5V"

    sections = [
        {
            "section": "1. Power Distribution & Thermal Margin",
            "items": [
                f"Verify every power rail ({rails}) has >= 20% current derating and safe LDO dropout headroom.",
                "Verify every IC VDD/VCC pin has a dedicated 100nF bypass cap within <= 3 mm on the same layer.",
                "Verify bulk MLCC voltage ratings are >= 2x nominal rail voltage to avoid X5R DC-bias capacitance collapse.",
                "Verify worst-case regulator junction temperature Tj <= 110 C (and thermal via array beneath hot pads).",
            ],
        },
        {
            "section": f"2. MCU ({mcu}), Clocks, Reset & Boot Strapping",
            "items": [
                "Verify NRST/EN has external RC pull-up (10k + 100nF) and clean tactile/debugger reset access.",
                "Verify boot-strapping pins (BOOT0/GPIO0/GPIO45/46) cannot be pulled into wrong boot mode by peripherals.",
                "Verify all open-drain buses (I2C SDA/SCL) and SPI Chip-Select (CS) lines have deterministic pull-up resistors.",
                "Verify programming/debug interface (USB CDC/JTAG, SWD, or UART TX/RX) is pinned out and silkscreen-labeled.",
            ],
        },
        {
            "section": f"3. PCB Layout, {layers}-Layer Stackup & DFM",
            "items": [
                f"Verify {layers}-layer stackup preserves an unbroken GND reference plane (zero signal tracks splitting In1).",
                "Verify board outline (.GKO) is closed, mounting holes have screw-head keepouts, and MLCCs sit >= 2 mm from V-Cut edges.",
                "Verify all silkscreen text meets JLCPCB >= 6 mil stroke / >= 32 mil height and never overlaps exposed SMD pads.",
                "Verify 3 asymmetric optical fiducials (1.0 mm copper / 2.0 mm mask) are present for automated SMT assembly.",
            ],
        },
    ]

    if any(k in corpus for k in ("USB", "TYPE-C", "VBUS")):
        sections.append({
            "section": "4. USB-C, ESD & Differential Pair Integrity",
            "items": [
                "Verify USB-C CC1 and CC2 each have an INDEPENDENT 5.1k 1% pulldown resistor to GND (never tied together!).",
                "Verify USBLC6 / TVS ESD array sits within <= 5 mm of the USB-C receptacle on D+/D-/VBUS.",
                "Verify USB_DP / USB_DM routed as 90 Ohm differential pair with length skew <= 1.0 mm over solid GND.",
                "Verify USB-C receptacle SMD pads face INWARD and plastic tongue faces OUTWARD flush with board edge.",
            ],
        })

    if any(k in corpus for k in ("LIPO", "TP4056", "BATTERY", "锂电")):
        sections.append({
            "section": "5. Lithium Battery Charging & Power-Path Safety",
            "items": [
                "Verify JST-PH 2.0mm battery connector silkscreen clearly marks '+' and '-' polarity (verify vs cell pack!).",
                "Verify charge current <= 0.5C via R_PROG and charger IC thermal pad stitched with thermal vias to GND.",
                "Verify USB power-path ORing (P-MOSFET + Schottky) prevents load current from blocking charge termination.",
            ],
        })

    if any(k in corpus for k in ("ESP32", "WROOM", "WIFI", "BLE", "LORA", "NRF52", "RF")):
        sections.append({
            "section": "6. Wireless RF & Antenna Keepout Hygiene",
            "items": [
                "Verify PCB module antenna protrudes past or sits flush at board edge with ZERO copper on ALL layers underneath.",
                "Verify high-noise buck inductors and tall metallic connectors stay >= 15 mm away from the antenna zone.",
            ],
        })

    if any(k in corpus for k in ("BUZZER", "MOTOR", "DRV8833", "RELAY", "SOLENOID")):
        sections.append({
            "section": "7. Inductive Load / Motor Drive Protection",
            "items": [
                "Verify every inductive coil/buzzer has an antiparallel flyback diode (1N4148WS/SS34) and 10k MOSFET gate pulldown.",
                "Verify motor VM power path uses wide IPC-2221 copper traces and local bulk decoupling close to H-bridge pins.",
            ],
        })

    if any(k in corpus for k in ("CAN", "RS485", "TJA1051", "SP3485")):
        sections.append({
            "section": "8. Industrial Fieldbus (CAN / RS-485) Robustness",
            "items": [
                "Verify 120 Ohm termination (or split 60R+60R+4.7nF) and dedicated bus TVS (PESD1CAN / SM712) sit right at connector.",
                "Verify differential fieldbus pair maintains consistent spacing and polarity silkscreen (H/L or A/B).",
            ],
        })

    sections.append({
        "section": "Final Pre-Order Factory Handover Gate",
        "items": [
            "Confirm SCH DRC = 0, PCB DRC = 0, Unrouted Ratlines = 0, and visual inspection of Gerber viewer (`gerber_viewer.html`).",
            "Confirm `JLC_BOM.csv` & `JLC_CPL.csv` verified in JLCPCB 3D SMT viewer (all IC pin-1 dots & diode cathodes aligned).",
        ],
    })

    # Assign deterministic IDs
    idx = 1
    for sec in sections:
        numbered = []
        for txt in sec["items"]:
            numbered.append({"id": f"R{idx:02d}", "text": txt})
            idx += 1
        sec["items"] = numbered
    return sections


def render_html(proj_name: str, sections: list[dict]) -> str:
    payload = json.dumps({"project": proj_name, "sections": sections}, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(proj_name)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Design Review Sign-Off — {title}</title>
<style>
  :root{{--bg:#0b1120;--panel:#111827;--card:#1e293b;--border:#334155;--text:#f1f5f9;--muted:#94a3b8;--ok:#10b981;--warn:#f59e0b;--err:#ef4444;--accent:#38bdf8;}}
  *{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;padding:20px}}
  .wrap{{max-width:1040px;margin:0 auto}}
  header{{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px 20px;margin-bottom:16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}}
  h1{{margin:0;font-size:19px}} .meta{{font-size:12.5px;color:var(--muted);margin-top:4px}}
  .bar-row{{display:flex;gap:10px;align-items:center;flex-wrap:wrap}}
  input.field{{background:#0f172a;border:1px solid var(--border);color:var(--text);padding:6px 10px;border-radius:6px;font-size:13px}}
  button.exp{{background:#0284c7;border:1px solid #38bdf8;color:#fff;padding:7px 14px;border-radius:6px;cursor:pointer;font-weight:600;font-size:13px}}
  .pbar{{width:100%;height:10px;background:#1e293b;border-radius:999px;overflow:hidden;margin:10px 0 6px;border:1px solid var(--border)}}
  .pfill{{height:100%;background:var(--ok);width:0%;transition:width .2s}}
  .sec{{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:14px 18px;margin-bottom:14px}}
  .sec h2{{margin:0 0 10px;font-size:15px;color:var(--accent)}}
  .item{{border-top:1px solid #1e293b;padding:10px 0;display:grid;grid-template-columns:46px 1fr 220px;gap:10px;align-items:start}}
  .item:first-of-type{{border-top:none}}
  .cid{{font-family:Consolas,monospace;color:var(--muted);font-weight:700;padding-top:4px}}
  .btns{{display:flex;gap:4px;justify-content:flex-end}}
  .btns button{{background:#0f172a;border:1px solid var(--border);color:var(--muted);padding:4px 9px;border-radius:5px;cursor:pointer;font-size:11.5px;font-weight:600}}
  .btns button.on-pass{{background:#064e3b;border-color:var(--ok);color:#a7f3d0}}
  .btns button.on-na{{background:#334155;border-color:#94a3b8;color:#f8fafc}}
  .btns button.on-flag{{background:#7f1d1d;border-color:var(--err);color:#fecaca}}
  .note{{width:100%;margin-top:6px;background:#090d16;border:1px solid #1e293b;color:var(--text);padding:5px 8px;border-radius:5px;font-size:12px}}
</style></head><body>
<div class="wrap">
  <header>
    <div>
      <h1>Pre-Tapeout Hardware Design Review — {title}</h1>
      <div class="meta" id="summaryText">0% complete</div>
    </div>
    <div class="bar-row">
      <input class="field" id="reviewer" placeholder="Reviewer Name" oninput="saveMeta()"/>
      <input class="field" id="revTag" placeholder="Rev (e.g. V1.0)" value="V1.0" style="width:100px" oninput="saveMeta()"/>
      <button class="exp" onclick="exportMd()">Export Signed Markdown</button>
    </div>
    <div style="width:100%"><div class="pbar"><div class="pfill" id="pfill"></div></div></div>
  </header>
  <div id="sections"></div>
</div>
<script>
const CFG = {payload};
const KEY = 'hw_review_' + CFG.project.replace(/\\W+/g, '_');
let state = JSON.parse(localStorage.getItem(KEY) || '{{"items":{{}},"reviewer":"","rev":"V1.0"}}');
document.getElementById('reviewer').value = state.reviewer || '';
document.getElementById('revTag').value = state.rev || 'V1.0';

function save(){{ localStorage.setItem(KEY, JSON.stringify(state)); }}
function saveMeta(){{ state.reviewer = document.getElementById('reviewer').value; state.rev = document.getElementById('revTag').value; save(); }}

function setStatus(id, st){{
  state.items[id] = state.items[id] || {{status:'', note:''}};
  state.items[id].status = (state.items[id].status === st) ? '' : st;
  save(); render();
}}
function setNote(id, txt){{
  state.items[id] = state.items[id] || {{status:'', note:''}};
  state.items[id].note = txt;
  save();
}}

function render(){{
  const host = document.getElementById('sections'); host.innerHTML = '';
  let total = 0, done = 0, flagged = 0;
  CFG.sections.forEach(sec => {{
    const div = document.createElement('div'); div.className = 'sec';
    div.innerHTML = '<h2>' + sec.section + '</h2>';
    sec.items.forEach(it => {{
      total++;
      const cur = state.items[it.id] || {{status:'', note:''}};
      if (cur.status === 'PASS' || cur.status === 'NA') done++;
      if (cur.status === 'FLAG') flagged++;
      const row = document.createElement('div'); row.className = 'item';
      row.innerHTML =
        '<div class="cid">' + it.id + '</div>' +
        '<div><div>' + it.text + '</div><input class="note" placeholder="Optional reviewer note / action item..." value="' + (cur.note || '').replace(/"/g, '&quot;') + '" oninput="setNote(\\'' + it.id + '\\', this.value)"/></div>' +
        '<div class="btns">' +
          '<button class="' + (cur.status==='PASS'?'on-pass':'') + '" onclick="setStatus(\\'' + it.id + '\\',\\'PASS\\')">Pass</button>' +
          '<button class="' + (cur.status==='NA'?'on-na':'') + '" onclick="setStatus(\\'' + it.id + '\\',\\'NA\\')">N/A</button>' +
          '<button class="' + (cur.status==='FLAG'?'on-flag':'') + '" onclick="setStatus(\\'' + it.id + '\\',\\'FLAG\\')">Flag</button>' +
        '</div>';
      div.appendChild(row);
    }});
    host.appendChild(div);
  }});
  const pct = total ? Math.round(done / total * 100) : 0;
  document.getElementById('pfill').style.width = pct + '%';
  document.getElementById('summaryText').textContent = done + '/' + total + ' cleared (' + pct + '%) | Flagged Issues: ' + flagged;
}}

function exportMd(){{
  const lines = [
    '# Hardware Design Review Sign-Off — ' + CFG.project + ' (' + (state.rev || 'V1.0') + ')',
    '',
    '- **Reviewer**: ' + (state.reviewer || 'Unspecified'),
    '- **Date**: ' + new Date().toISOString().slice(0, 10),
    '',
    '| ID | Status | Check Item | Reviewer Notes |',
    '| --- | :---: | --- | --- |',
  ];
  CFG.sections.forEach(sec => sec.items.forEach(it => {{
    const cur = state.items[it.id] || {{status:'OPEN', note:''}};
    lines.push('| `' + it.id + '` | **' + (cur.status || 'OPEN') + '** | ' + it.text + ' | ' + (cur.note || '-') + ' |');
  }}));
  const blob = new Blob([lines.join('\\n') + '\\n'], {{type: 'text/markdown;charset=utf-8'}});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'DESIGN_REVIEW_SIGNOFF.md'; a.click();
}}

render();
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a tailored zero-CDN Interactive Pre-Tapeout Hardware Design Review UI.")
    ap.add_argument("--spec", type=Path, required=True, help="Path to design_spec.json")
    ap.add_argument("--out", type=Path, required=True, help="Output HTML path (e.g. design_review_checklist.html)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    proj_name = (spec.get("project") or {}).get("friendly_name") or args.spec.parent.name
    sections = build_checklist_items(spec)
    total_items = sum(len(s["items"]) for s in sections)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_html(proj_name, sections), encoding="utf-8")

    res = {"ok": True, "project": proj_name, "sectionCount": len(sections), "itemCount": total_items, "outHtml": str(args.out)}
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"[REVIEW-UI] Built tailored Pre-Tapeout Review UI ({proj_name}): {len(sections)} sections, {total_items} checks -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
