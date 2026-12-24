# hv-probe-15kv — Open-Source 15 kV / ≥100 MHz Passive HV Probe

An open-source, manufacturing-ready passive high-voltage oscilloscope probe rated up to **15 kV** (DC/peak, **22.5 kV** Hipot) with **≥100 MHz (-3 dB)** bandwidth, **1000:1** default attenuation (plus an optional **2000:1** mode for scopes with lower input voltage limits), designed in **EasyEDA Pro** for low-cost **100% SMD JLCPCB Economic PCBA**.

> **⚠️ DANGER — HIGH VOLTAGE SAFETY DISCLAIMER**
> This project involves **lethal voltages (15 kV working / 22.5 kV Hipot)**. It is **not** UL/IEC 61010 certified. Build, pot, test, and operate this probe **only** if you are qualified to work safely with high-voltage equipment, use proper vacuum silicone potting, verify insulation with a Hipot test before use, and take full responsibility for your own safety and equipment. The authors accept no liability for injury, death, or equipment damage.

---

## Key Specifications

| Parameter | Default (`1000:1`) | Optional (`2000:1` DNP) | Notes |
| :--- | :---: | :---: | :--- |
| **Max Working Voltage** | `15 kV` DC / peak | `15 kV` DC / peak | `12 × 3 kV` divider stack (`42%` derating) |
| **Hipot Test Voltage** | `22.5 kV` (60 s) | `22.5 kV` (60 s) | Vacuum silicone potted |
| **Output Voltage (@ 15 kV)** | `15 V` | `7.5 V` | Into `1 MΩ ‖ 15 pF` scope |
| **Bandwidth (-3 dB, Post-Layout)** | `126.2 MHz` | `119.1 MHz` | `ngspice` with FEM-extracted parasitics |
| **Rise Time (`10–90%`, Post-Layout)** | `2.97 ns` | `3.05 ns` | `Rtip = 300 Ω` (`3 × 100 Ω 2512`) |
| **Step Overshoot (Post-Layout)** | `5.48%` | `3.26%` | `< 4.5%` achievable with `RD = 15 Ω` |
| **Input Impedance** | `120 MΩ ‖ 2.75 pF` | `120 MΩ ‖ 2.75 pF` | `125 µA` @ `15 kV DC` |
| **Peak Field in Air (@ 15 kV)** | `1.585 kV/mm` | `1.585 kV/mm` | `2.378 kV/mm` @ `22.5 kV` Hipot (`< 3.0 kV/mm`) |
| **Thermal Rise (@ 15 kV DC)** | `ΔT = 16.6 °C` | `ΔT = 16.6 °C` | `1.875 W` total dissipation |

---

## Simulation & Mechanical Preview

| Post-Layout SPICE (`1000:1` & `2000:1`) | Electrostatic Field Map | Mechanical Assembly Cross-Section |
| :---: | :---: | :---: |
| ![Post-Layout SPICE](sim/spice/out/post_layout.png) | ![Field Map](sim/fem/out/field_map.png) | ![Mechanical Section](mech/hv_probe_15kv_assembly_section_views.png) |

---

## Ordering from JLCPCB (100% SMD Economic PCBA)

Upload the three files from [`mfg/jlcpcb/`](mfg/jlcpcb/) directly to JLCPCB:

1. **Gerbers:** `mfg/jlcpcb/hv-probe-15kv_gerber.zip` (2-layer `FR4`, `1.6 mm`, `253 × 26 mm`, 12 milled isolation slots)
2. **BOM:** `mfg/jlcpcb/hv-probe-15kv_bom.csv` (10 SMD line items: **4 Basic + 6 Extended**)
3. **CPL:** `mfg/jlcpcb/hv-probe-15kv_cpl.csv` (47 clean SMD placements; DNP/THT parts removed)

**Estimated JLCPCB Cost (5 PCBs + 5 SMD-assembled boards):** **~$109–$128** (~**$22–$26** per assembled PCB including shipping).
Hand-solder **2 THT parts** after delivery:
- `RV1`: `20 kΩ` multi-turn trimmer (`Bourns 3296W-1-203LF`, LCSC `C34845`)
- `J1`: `50 Ω` right-angle BNC (`BNC-KYWE-295-W4-N`, LCSC `C41416668`)

### Before-Order Checklist
- Verify live stock of `R1–R12` (`C2073549`, `Bourns CHV2512-FX-1005ELF`); if out of stock, substitute any in-stock **2512, 10 MΩ, 1%, 1 W, 3 kV** HV resistor.
- Confirm orientation of `CT1` (`Murata TZB4R500AB10R00` trimmer) in the JLCPCB 3D Placement Preview.

---

## Repository Structure

| Directory | Contents |
| :--- | :--- |
| [`docs/`](docs/) | Technical specification (`spec.md`) and design plan (`implementation_plan.md`) |
| [`hw/easyeda/hv-probe-15kv/`](hw/easyeda/hv-probe-15kv/) | Native **EasyEDA Pro** project (`.eprj3`, schematic, PCB, panel) |
| [`mfg/jlcpcb/`](mfg/jlcpcb/) | Ready-to-order JLCPCB Gerber/BOM/CPL package |
| [`mfg/`](mfg/) | Full BOM draft, manufacturing review (`manufacturing_review.md`), potting & test procedures |
| [`mech/`](mech/) | Parametric `build123d` enclosure (`probe_enclosure.py`), `STEP`/`STL`/`SVG` outputs |
| [`sim/`](sim/) | `ngspice` SPICE netlists/results/Monte Carlo + 2D axisymmetric electrostatic/thermal FEM |
| [`tools/`](tools/) | EasyEDA Pro automation scripts, Gerber verification (`verify_gerbers.py`), simulation scripts |

---

## Open-Source Status & Roadmap

This design is **simulation- and DRC-verified** (`0` DRC errors, `0` ratlines, verified Gerber layers). Next milestones for public v1.0 release:
- [ ] Sync mechanical `STEP` tube length (`mech/probe_enclosure.py`: `168 mm → 205 mm`) to match final PCB neck length 1:1.
- [ ] First physical prototype assembly, vacuum silicone potting, `22.5 kV` Hipot verification, and bench bandwidth measurement.
- [ ] Publish measured step response plots and confirmed LCSC alternate part numbers for `R1–R12`.

---

## License

Released under the [MIT License](LICENSE) for open-source public use, modification, and fabrication. Hardware files are provided as open hardware without warranty or safety certification.

---

<div dir="rtl" style="direction: rtl; text-align: right;">

### תקציר בעברית

פרוב מדידה פסיבי בקוד פתוח למתח גבוה עד **`15 kV`** (`22.5 kV` Hipot) ברוחב סרט **`≥ 100 MHz`**, יחס חלוקה **`1000:1`** (עם אופציית **`2000:1`** להנחתה נוספת), מתוכנן ב-`EasyEDA Pro` להזמנת **`100% SMD Economic PCBA`** ב-`JLCPCB`.

- **אזהרת בטיחות:** מדובר במתחים מסכני חיים (`15 kV` / `22.5 kV`). אין לפרויקט תקן UL/IEC 61010 — הבנייה, הפוטינג והבדיקות באחריות המשתמש המוסמך בלבד.
- **קבצי הזמנה:** נמצאים תחת `mfg/jlcpcb/` (`gerber.zip`, `bom.csv`, `cpl.csv`).
- **סקירת מוכנות לייצור:** [mfg/manufacturing_review.md](mfg/manufacturing_review.md) (`✅ מוכן לייצור`).
- **נהלי פוטינג ובדיקות:** [mfg/potting_procedure.md](mfg/potting_procedure.md), [mfg/test_procedure.md](mfg/test_procedure.md).

</div>
