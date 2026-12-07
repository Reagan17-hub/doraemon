# EMC, ESD Protection & Safety Clearance Audit Report

- **Overall Status**: **PASS** (Passed: 6/7, Warnings: 1, Errors: 0)
- **Max Declared Voltage**: `5.0 V` -> IPC-2221B Min Clearance: `0.05 mm`, IEC-60664 PD2 Creepage: `0.2 mm`

## Audit Checklist

| ID | Category | Status | Finding | Recommended Action |
| --- | --- | --- | --- | --- |
| `ESD-USB` | ESD Protection | **PASS** | USB interface detected with TVS/ESD protection array present (e.g. USBLC6 / SRV05 / ESD diode). | - |
| `ESD-RS485` | ESD Protection | **PASS** | RS485 interface has transient surge/TVS protection. | - |
| `PROT-OC` | Power Protection | **PASS** | Input overcurrent protection configured (PPTC 500 mA). | - |
| `EMC-FLYBACK` | Inductive Clamp | **PASS** | Inductive load(s) (Buzzer & Driver) protected by freewheeling/flyback diode. | - |
| `EMI-STACKUP` | Return Path | **WARN** | High-speed/RF interfaces detected on a 2-layer PCB — ground plane splits risk radiated EMI failures. | Upgrade to JLCPCB 4-layer (SIG-GND-PWR-SIG) or enforce unbroken bottom GND pour with dense via stitching. |
| `EMI-RF` | RF Hygiene | **PASS** | RF/Wireless module detected — ensure PCB antenna sits on board edge with full multi-layer copper keepout underneath. | Keep >= 15 mm clearance from metal enclosures and zero copper/traces on all layers beneath the PCB antenna. |
| `SAFE-CLR` | IPC-2221B Clearance | **PASS** | Max rail voltage 5.0 V -> IPC-2221B coated clearance >= 0.05 mm (2.0 mil), IEC-60664 PD2 creepage >= 0.2 mm. | Enforce clearance rule in PCB DRC via scripts/eda/pcb_set_rules.js. |
