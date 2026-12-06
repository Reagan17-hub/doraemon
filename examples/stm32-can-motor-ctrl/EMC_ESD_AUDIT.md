# EMC, ESD Protection & Safety Clearance Audit Report

- **Overall Status**: **PASS** (Passed: 5/6, Warnings: 1, Errors: 0)
- **Max Declared Voltage**: `5.0 V` -> IPC-2221B Min Clearance: `0.05 mm`, IEC-60664 PD2 Creepage: `0.2 mm`

## Audit Checklist

| ID | Category | Status | Finding | Recommended Action |
| --- | --- | --- | --- | --- |
| `ESD-USB` | ESD Protection | **PASS** | USB interface detected with TVS/ESD protection array present (e.g. USBLC6 / SRV05 / ESD diode). | - |
| `ESD-CAN` | ESD Protection | **WARN** | CAN external bus detected without dedicated TVS protection. | Add PESD1CAN / NUP2105L CAN TVS + 120 Ohm split termination. |
| `PROT-OC` | Power Protection | **PASS** | Input overcurrent protection configured (PPTC 500 mA). | - |
| `EMI-STACKUP` | Return Path | **PASS** | 4-layer stackup provides continuous internal GND reference plane for high-speed/RF signals. | - |
| `EMI-RF` | RF Hygiene | **PASS** | RF/Wireless module detected — ensure PCB antenna sits on board edge with full multi-layer copper keepout underneath. | Keep >= 15 mm clearance from metal enclosures and zero copper/traces on all layers beneath the PCB antenna. |
| `SAFE-CLR` | IPC-2221B Clearance | **PASS** | Max rail voltage 5.0 V -> IPC-2221B coated clearance >= 0.05 mm (2.0 mil), IEC-60664 PD2 creepage >= 0.2 mm. | Enforce clearance rule in PCB DRC via scripts/eda/pcb_set_rules.js. |
