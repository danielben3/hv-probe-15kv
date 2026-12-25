# hv-probe-15kv — Experimental Open-Source 15 kV Passive HV Probe Reference Design

> **⚠️ DANGER — EXPERIMENTAL, EDUCATIONAL & UNCERTIFIED (`v0.1-experimental`)**
> **Simulated only — NOT bench-verified on physical hardware. NO `UL` / `CE` / `IEC 61010` / `CAT` certification.**
> High voltage (`15 kV` design target / `22.5 kV` Hipot target) **can kill**. Do **NOT** use on AC mains, medical, or life-safety circuits. Read **[SAFETY.md](SAFETY.md)** before downloading, building, or energizing anything. All files are provided **"AS IS"** with zero warranty or performance sign-off.

An open-source passive high-voltage oscilloscope probe **reference design** targeting up to `15 kV` (DC/peak) and `≥100 MHz (-3 dB)` bandwidth with `1000:1` nominal attenuation (plus optional DNP `2000:1` pads), created in **EasyEDA Pro** for **100% SMD JLCPCB Economic PCBA**.

---

## Simulated Design Targets (Not Guaranteed / Not Bench-Verified)

| Parameter | Default (`1000:1`) | Optional (`2000:1` DNP) | Basis |
| :--- | :---: | :---: | :--- |
| **Target Working Voltage** | `15 kV` DC / peak | `15 kV` DC / peak | Design target (`12 × 3 kV` parts, `42%` derating) |
| **Target Hipot Test** | `22.5 kV` (60 s) | `22.5 kV` (60 s) | Requires builder-verified vacuum silicone potting |
| **Nominal Output (@ 15 kV)** | `15 V` | `7.5 V` | Into `1 MΩ ‖ 15 pF` scope |
| **Bandwidth (-3 dB)** | `126.2 MHz` | `119.1 MHz` | *Simulated* (`ngspice`, FEM-extracted parasitics) |
| **Rise Time (`10–90%`)** | `2.97 ns` | `3.05 ns` | *Simulated* (`Rtip = 300 Ω`) |
| **Step Overshoot** | `5.48%` | `3.26%` | *Simulated* (`< 4.5%` modeled with `RD = 15 Ω`) |
| **Input Impedance** | `120 MΩ ‖ 2.75 pF` | `120 MΩ ‖ 2.75 pF` | Nominal component values (`125 µA` @ `15 kV DC`) |
| **Modeled Field in Air (@ 15 kV)** | `1.585 kV/mm` | `1.585 kV/mm` | *Simulated* 2D axisymmetric FEM (`2.378 kV/mm` @ `22.5 kV`) |
| **Modeled Thermal Rise (@ 15 kV DC)** | `ΔT = 16.6 °C` | `ΔT = 16.6 °C` | *Simulated* (`1.875 W` total dissipation) |

---

## Simulation & Mechanical Preview

| Post-Layout SPICE (`1000:1` & `2000:1`) | Electrostatic Field Map | Mechanical Assembly Cross-Section |
| :---: | :---: | :---: |
| ![Post-Layout SPICE](sim/spice/out/post_layout.png) | ![Field Map](sim/fem/out/field_map.png) | ![Mechanical Section](mech/hv_probe_15kv_assembly_section_views.png) |

---

## Prototyping Fabrication Files (`JLCPCB` 100% SMD)

Files in [`mfg/jlcpcb/`](mfg/jlcpcb/) passed automated EasyEDA Pro DRC (`0` errors, `0` ratlines) and geometric Gerber checks for **experimental prototype fabrication only**:

1. **Gerbers:** `mfg/jlcpcb/hv-probe-15kv_gerber.zip` (`253 × 26 mm`, milled isolation slots — see [`mfg/manufacturing_review.md`](mfg/manufacturing_review.md) for current stackup/Rev details)
2. **BOM:** `mfg/jlcpcb/hv-probe-15kv_bom.csv` (9 SMD line items: **4 Basic + 5 Extended**, `Rev 3.1`)
3. **CPL:** `mfg/jlcpcb/hv-probe-15kv_cpl.csv` (50 SMD placements; DNP/THT + `CT1` + `C2H` removed)

**Rough JLCPCB Prototype Estimate (5 PCBs + 5 SMD boards):** **~$105–$125** (~**$21–$25**/board incl. shipping).
Builder hand-solders **3 parts AFTER ultrasonic IPA wash of the HV neck** (and is solely responsible for verification):
- `CT1`: `7–50 pF` trimmer (`Murata TZB4R500AB10R00`, LCSC `C125363` — **do NOT ultrasonically wash**; Pin 1 `+` -> `LO`, Pin 2 `-` rotor -> `GND`)
- `RV1`: `20 kΩ` multi-turn trimmer (`Bourns 3296W-1-203LF`, LCSC `C34845`)
- `J1`: `50 Ω` right-angle BNC (`BNC-KYWE-295-W4-N`, LCSC `C41416668`)

### Known Open Items (Builder Must Verify)
- Check live stock of `R1–R12` (`C4239651`, `Vishay RCV251210M0FKEGAT`) via JLCPCB Global Sourcing if local LCSC stock is 0.
- In JLCPCB order settings: select 4-layer `JLC04161H-7628` (`1.6 mm`, `1 oz`), **Edge Rails / Tab-Routing only (no V-cut)**, and place `JLCJLCJLCJLC` inside the compensation box only.
- Consider adding permanent **`DANGER: 15 kV — EXPERIMENTAL / UNCERTIFIED`** silkscreen marking on the PCB/enclosure.
- **No physical prototype has been built or bench-tested yet.**

---

## Repository Structure

| Directory | Contents |
| :--- | :--- |
| [`SAFETY.md`](SAFETY.md) | Mandatory HV safety notice, prohibitions, and builder responsibility terms |
| [`docs/`](docs/) | Technical spec (`spec.md`), wireless DAQ architecture (`daq_architecture.md`), and design plan (`implementation_plan.md`) |
| [`daq/`](daq/) | Wireless galvanically-isolated DAQ (`afe_sim/` ngspice 1:5000/1:10000 + 22.5 kV clamp, `stm32_fw/` STM32G474 4 MSPS, `esp32_fw/` ESP32-S3 WiFi bridge, `pc_receiver/` UDP/TCP receiver & simulator) |
| [`hw/easyeda/hv-probe-15kv/`](hw/easyeda/hv-probe-15kv/) | Native **EasyEDA Pro** project (`.eprj3`, schematic, PCB, panel) |
| [`mfg/jlcpcb/`](mfg/jlcpcb/) | Prototype JLCPCB Gerber/BOM/CPL files |
| [`mfg/`](mfg/) | Draft BOM, PCB file review (`manufacturing_review.md`), potting & test notes |
| [`mech/`](mech/) | Parametric `build123d` enclosure (`probe_enclosure.py`), `STEP`/`STL`/`SVG` |
| [`sim/`](sim/) | `ngspice` SPICE results + 2D axisymmetric electrostatic/thermal FEM |
| [`tools/`](tools/) | EasyEDA Pro automation, Gerber checker (`verify_gerbers.py`), sim scripts |

---

## Licensing & No Commercial Warranty

- **Software & scripts (`tools/`):** [MIT License](LICENSE).
- **Hardware design files (`hw/`, `mech/`, `mfg/`):** [LICENSE-HARDWARE](LICENSE-HARDWARE) (permissive open-hardware notice, **"AS IS"**, zero warranty or safety certification).
- **Not a commercial product:** No assembled units are sold or endorsed by the authors. Any commercial derivative assumes full product-liability and regulatory compliance responsibility.

---

<div dir="rtl" style="direction: rtl; text-align: right;">

### תקציר בעברית (`v0.1-experimental`)

תכנון ייחוס (Reference Design) **ניסיוני ולימודי בקוד פתוח** לפרוב פסיבי למתח גבוה עד יעד של **`15 kV`** (`22.5 kV` Hipot) ברוחב סרט משוער **`≥ 100 MHz`**, מבוסס **סימולציות בלבד** (`ngspice` + FEM).

- **אזהרת בטיחות חובה:** קרא את [SAFETY.md](SAFETY.md) לפני כל שימוש. **אין לפרויקט תקן `UL`/`CE`/`IEC 61010`/`CAT`, הוא טרם נבדק על חומרה פיזית, ואסור לשימוש ב-`AC Mains` או ביישומים מצילי חיים.**
- **ללא אחריות (`AS IS`):** כל קבצי התכנון, ההרכבה, הפוטינג והבדיקות הם באחריותו הבלעדית של הבונה בלבד (ראה [LICENSE-HARDWARE](LICENSE-HARDWARE) ו-[LICENSE](LICENSE)).
- **קבצי ייצור לאב-טיפוס (`JLCPCB`):** בתיקיית `mfg/jlcpcb/` (`gerber.zip`, `bom.csv`, `cpl.csv`).

</div>
