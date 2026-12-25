"""ngspice cascade simulation of hv-probe-15kv (1:1000, 120M || 2.75pF) into the
Wireless DAQ Analog Front-End (AFE) and STM32G474 ADC input.

Simulates:
  1. Range 1:5000 Unipolar (0..+15 kV -> 0..+3.000 V):
     - Full 12-stage distributed HV probe + 1.2m 50-ohm coax
     - 1 MOhm || 15 pF compensated 1:5 divider (800k/200k, 18.75pF/75pF total)
     - Behavioral OPA350 (38 MHz GBW, rail-to-rail 0..3.3V) unity-gain buffer
     - 1.5 MHz RC anti-aliasing filter (100 Ohm + 1.0 nF + clamp/ADC C)
     - BAT54S + 3.3V TVS protection clamp into STM32G474 ADC pin
     - Verifies DC accuracy at 0/7.5/15 kV, AC -3 dB bandwidth, and step response.

  2. Range 1:10000 Bipolar (-15..+15 kV -> +0.150..+3.150 V, 0 kV -> +1.650 V):
     - Full 12-stage distributed HV probe + 1.2m 50-ohm coax
     - 1 MOhm || 15 pF compensated 1:10 divider to GND (900k/100k, 16.67pF/150pF total)
       -> zero DC bias current injected back into the HV probe!
     - U1: Behavioral OPA350 unity-gain buffer on +/-2.5 V split rail (LM27762)
     - U2: Behavioral OPA350 non-inverting level-shifter (+1.65 V offset, gain +2) on 0..3.3 V
     - 1.5 MHz RC anti-aliasing filter + BAT54S + 3.3V TVS clamp -> STM32G474 ADC pin
     - Verifies DC accuracy at +15 kV (3.15V), 0 V (1.65V), -15 kV (0.15V), AC BW, step response.

  3. Fault / Hipot Overvoltage Surge Tests (+22.5 kV and -22.5 kV):
     - Fast 22.5 kV step/surge (10 ns rise time, 20 us pulse) on both 1:5000 and 1:10000 ranges
     - Verifies STM32G474 ADC pin voltage stays strictly within absolute safe bounds [-0.3 V, +3.6 V].

Outputs written to C:\\Repos\\hv-probe-15kv\\daq\\afe_sim\\out\\:
  - range_5000_uni.cir, range_10000_bip.cir, fault_22p5kv.cir (saved ngspice netlists)
  - afe_summary.json (all measured metrics and pass/fail assertions)
  - afe_sim.png (4-panel publication-grade verification plot)
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

NGSPICE = os.environ.get("NGSPICE", r"C:\Spice64\bin\ngspice_con.exe")
HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "out"

# ---------------------------------------------------------------------------
# Exact 12-stage hv-probe-15kv model parameters (matching tools/probe_sim.py)
# ---------------------------------------------------------------------------
PROBE = dict(
    N=12,
    Rs=10e6,       # 12 * 10 MOhm = 120 MOhm
    Cs=33e-12,     # 33 pF / 12 = 2.75 pF
    Rd=10.0,       # 10 Ohm damping per stage
    Ls=12e-9,      # 12 nH trace inductance per stage
    esl=1.0e-9,    # 1 nH cap ESL
    Cg=0.15e-12,   # 0.15 pF stray to ground per stage node
    Cring=2.0e-12, # 2 pF corona ring to ground
    Rtip=300.0,    # 300 Ohm tip damping
    Lhv=100e-9,    # 100 nH HV lead
    Lgnd=100e-9,   # 100 nH ground lead
    Rsrc=25.0,     # 25 Ohm test source impedance
    Rterm=50.0,    # 50 Ohm coax series termination
    cab_len=1.2,   # 1.2 m RG-58/50 Ohm coax
    cab_R=0.5,
    cab_L=250e-9,
    cab_C=100e-12,
    esl2=0.12e-9,
    esr2=0.05,
    Rscope=1.0e6,  # Nominal 1 MOhm scope / AFE load
    Cscope=15e-12, # Nominal 15 pF scope / AFE load
)

R1_TOTAL = PROBE["N"] * PROBE["Rs"]                # 120 MOhm
C1_TOTAL = PROBE["Cs"] / PROBE["N"]                # 2.75 pF
R2_EFF = R1_TOTAL / 999.0                          # 120,120.12 Ohm
R2_PHYS = 1.0 / (1.0 / R2_EFF - 1.0 / PROBE["Rscope"])  # 136,518.60 Ohm
C2_IDEAL = R1_TOTAL * C1_TOTAL / R2_EFF - PROBE["cab_C"] * PROBE["cab_len"] - PROBE["Cscope"]


def probe_subckt_lines(c2_val: float) -> list[str]:
    """Generate the exact 12-stage hv-probe-15kv SPICE section (dut -> so)."""
    p = PROBE
    L = [
        "* --- hv-probe-15kv (1:1000, 120M || 2.75pF, 12 stages + 1.2m 50R coax) ---",
        f"Rsrc sp dut {p['Rsrc']}",
        f"Lgnd dg 0 {p['Lgnd']}",
        f"Lhv dut tip {p['Lhv']}",
        f"Rtip tip n0 {p['Rtip']}",
        f"Cring n0 0 {p['Cring']}",
    ]
    for i in range(p["N"]):
        a = f"n{i}"
        b = f"n{i+1}" if i < p["N"] - 1 else "lo"
        L += [
            f"Ls{i} {a} m{i} {p['Ls']}",
            f"Rs{i} m{i} {b} {p['Rs']}",
            f"Rd{i} m{i} x{i} {p['Rd']}",
            f"Le{i} x{i} y{i} {p['esl']}",
            f"Cs{i} y{i} {b} {p['Cs']}",
        ]
        if i < p["N"] - 1:
            L.append(f"Cg{i} {b} 0 {p['Cg']}")
    L += [
        f"Rlo lo 0 {R2_PHYS:.6f}",
        f"Rdlo lo z1 {p['esr2']}",
        f"Lelo z1 z2 {p['esl2']}",
        f"Clo z2 0 {c2_val:.6e}",
        f"Rt lo co {p['Rterm']}",
        "O1 co 0 so 0 cab",
        f".model cab ltra r={p['cab_R']} l={p['cab_L']} g=0 c={p['cab_C']} len={p['cab_len']}",
    ]
    return L


def common_models_lines() -> list[str]:
    """Behavioral OPA350 (38 MHz GBW, rail-to-rail), BAT54S Schottky, and 3.3V TVS models."""
    return [
        "* --- Behavioral OPA350 (38 MHz GBW, Aol=120dB, rail-to-rail) & Protection Models ---",
        ".model D_IDEAL_CLAMP D(Is=1e-12 N=0.02 Rs=5)",
        ".model BAT54S D(Is=2e-7 N=1.05 Rs=2.0 Cjo=5p Vj=0.35 M=0.35 Bv=30 Ibv=100u)",
        ".model TVS3V3 D(Is=1e-9 N=1.5 Rs=0.4 Cjo=25p Bv=3.40 Ibv=1m)",
        "",
        ".subckt OPA350_BEH inp inm vpos vneg out",
        "Rin inp inm 1e13",
        "Cin_p inp 0 5p",
        "Cin_m inm 0 5p",
        "Gin 0 n1 inp inm 1m",
        "R1 n1 0 1e9",
        "C1 n1 0 4.188p",
        "Voff_hi vpos vhi 0.015",
        "Voff_lo vlo vneg 0.015",
        "Dhi n1 vhi D_IDEAL_CLAMP",
        "Dlo vlo n1 D_IDEAL_CLAMP",
        "Eout n2 0 n1 0 1.0",
        "Rout n2 out 10",
        ".ends OPA350_BEH",
        "",
    ]


def afe_5000_lines() -> list[str]:
    """Range 1:5000 Unipolar AFE (1M || 15pF input -> 1:5 div -> OPA350 -> 1.5MHz AAF -> clamp -> ADC)."""
    # Ca = 18.75 pF, Cb_total = 75.0 pF -> Cin = 15.0 pF, Ra*Ca = Rb*Cb_total = 15 us
    # Node div_out sees: OPA350 Cin_p (5pF) + 2x BAT54S (~7pF reverse-biased) + Cb_disc (63pF) = 75pF
    return [
        "* --- AFE Range 1:5000 Unipolar (0..15kV -> 0..3.000V) ---",
        "Vdd v3v3 0 DC 3.3",
        "Ra so div_out 800k",
        "Ca so div_out 18.75p",
        "Rb div_out 0 200k",
        "Cb div_out 0 66.8p",
        "* Input clamp before buffer (protects OPA350 during 22.5kV fast surge)",
        "D_in_hi div_out v3v3 BAT54S",
        "D_in_lo 0 div_out BAT54S",
        "Riso div_out buf_in 100",
        "* OPA350 unity-gain buffer (0..3.3V single supply)",
        "Xbuf buf_in buf_out v3v3 0 buf_out OPA350_BEH",
        "* 1.5 MHz RC Anti-Alias Filter (100 Ohm * 1.061 nF -> fc = 1.50 MHz)",
        "Raaf buf_out adc_in 100",
        "Caaf adc_in 0 1.06n",
        "* STM32G474 ADC protection clamp (BAT54S + 3.3V TVS) + ADC input load",
        "D_adc_hi adc_in v3v3 BAT54S",
        "D_adc_lo 0 adc_in BAT54S",
        "D_tvs 0 adc_in TVS3V3",
        "Radc adc_in 0 10Meg",
        "Cadc adc_in 0 5p",
    ]


def afe_10000_lines() -> list[str]:
    """Range 1:10000 Bipolar AFE (1M || 15pF -> 1:10 div -> +/-2.5V buf -> +1.65V shift -> 1.5MHz AAF -> ADC)."""
    # Ca = 16.6667 pF, Cb_total = 150.0 pF -> Cin = 15.0 pF, Ra*Ca = Rb*Cb_total = 15 us
    # Node div_out sees: OPA350 Cin_p (5pF) + 2x BAT54S (~7pF) + Cb_disc (138pF) = 150pF
    return [
        "* --- AFE Range 1:10000 Bipolar (-15..+15kV -> 0.15..3.15V, 0kV -> 1.65V) ---",
        "Vdd v3v3 0 DC 3.3",
        "Vpos2v5 vp25 0 DC 2.5",
        "Vneg2v5 vn25 0 DC -2.5",
        "Vref_mid v1v65 0 DC 1.65",
        "Ra so div_out 900k",
        "Ca so div_out 16.6667p",
        "Rb div_out 0 100k",
        "Cb div_out 0 141.5p",
        "* Input clamp to +/-2.5V rail (protects U1 during +/-22.5kV surge)",
        "D_in_hi div_out vp25 BAT54S",
        "D_in_lo vn25 div_out BAT54S",
        "Riso div_out buf_in 100",
        "* U1: OPA350 unity-gain buffer on +/-2.5V rail (zero bias current into probe)",
        "Xu1 buf_in u1_out vp25 vn25 u1_out OPA350_BEH",
        "* U2: Non-inverting level-shifter on 0..3.3V: V+ = (u1_out + 1.65)/2, Gain = +2 -> Vout = u1_out + 1.65",
        "Rsum1 u1_out sum_p 2k",
        "Rsum2 v1v65 sum_p 2k",
        "D_sum_hi sum_p v3v3 BAT54S",
        "D_sum_lo 0 sum_p BAT54S",
        "Xu2 sum_p sum_m v3v3 0 u2_out OPA350_BEH",
        "Rf u2_out sum_m 2k",
        "Rg sum_m 0 2k",
        "* 1.5 MHz RC Anti-Alias Filter (100 Ohm * 1.061 nF -> fc = 1.50 MHz)",
        "Raaf u2_out adc_in 100",
        "Caaf adc_in 0 1.06n",
        "* STM32G474 ADC protection clamp (BAT54S + 3.3V TVS) + ADC input load",
        "D_adc_hi adc_in v3v3 BAT54S",
        "D_adc_lo 0 adc_in BAT54S",
        "D_tvs 0 adc_in TVS3V3",
        "Radc adc_in 0 10Meg",
        "Cadc adc_in 0 5p",
    ]


def run_ngspice(netlist_text: str, workdir: Path, name: str) -> str:
    cir = workdir / f"{name}.cir"
    cir.write_text(netlist_text, encoding="utf-8")
    res = subprocess.run(
        [NGSPICE, "-b", str(cir)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"ngspice failed for {name} (rc={res.returncode})\n"
            f"STDOUT:\n{res.stdout[-2500:]}\nSTDERR:\n{res.stderr[-2500:]}"
        )
    return res.stdout


def load_wrdata(path: Path) -> np.ndarray:
    return np.loadtxt(path, skiprows=1)


def calibrate_probe_c2() -> float:
    """Calibrate probe C2 (emulating production trim) against ideal 1M || 15pF load."""
    c2 = C2_IDEAL
    cext = PROBE["cab_C"] * PROBE["cab_len"] + PROBE["Cscope"]
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        for _ in range(3):
            lines = [
                "* Probe C2 calibration",
                "V1 sp dg DC 0 AC 1",
                *probe_subckt_lines(c2),
                "Rsc so 0 1Meg",
                "Csc so 0 15p",
                ".control",
                "set wr_singlescale",
                "set wr_vecnames",
                "ac dec 30 10 10Meg",
                "let hm = mag(v(so)/(v(dut)-v(dg))*1000)",
                f"wrdata {td / 'cal.txt'} hm",
                ".endc",
                ".end",
            ]
            run_ngspice("\n".join(lines) + "\n", td, "cal")
            d = load_wrdata(td / "cal.txt")
            f, hm = d[:, 0], d[:, 1]
            lf = hm[np.argmin(np.abs(f - 10.0))]
            mf = hm[np.argmin(np.abs(f - 100e3))]
            err = (mf - lf) / lf
            c2 = (c2 + cext) * (1.0 + err) - cext
    return float(c2)


def sim_range_5000(c2_cal: float) -> tuple[dict, dict]:
    """Run DC sweep, AC sweep, and step response for Range 1:5000 Unipolar."""
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        # 1. DC + AC + Step in one script
        ac_f = td / "ac_5000.txt"
        dc_f = td / "dc_5000.txt"
        tr_f = td / "tr_5000.txt"
        net = "\n".join([
            "* hv-probe-15kv + AFE Range 1:5000 Unipolar",
            "V1 sp dg DC 7500 AC 1 PULSE(0 15000 0.5u 5n 5n 4u 10u)",
            *common_models_lines(),
            *probe_subckt_lines(c2_cal),
            *afe_5000_lines(),
            ".control",
            "set wr_singlescale",
            "set wr_vecnames",
            "dc V1 0 15000 500",
            f"wrdata {dc_f} v(so) v(adc_in)",
            "reset",
            "ac dec 40 10 50Meg",
            "let h = v(adc_in)/(v(dut)-v(dg))*5000",
            "let hm = mag(h)",
            "let hp = ph(h)*180/pi",
            f"wrdata {ac_f} hm hp",
            "reset",
            "tran 2n 3.5u 0 2n",
            f"wrdata {tr_f} v(dut) v(so) v(adc_in)",
            ".endc",
            ".end",
        ]) + "\n"
        run_ngspice(net, td, "range_5000_uni")
        (OUT_DIR / "range_5000_uni.cir").write_text(net, encoding="utf-8")

        dc = load_wrdata(dc_f)
        ac = load_wrdata(ac_f)
        tr = load_wrdata(tr_f)

    # DC metrics
    vin_dc, vso_dc, vadc_dc = dc[:, 0], dc[:, 1], dc[:, 2]
    v_0kv = float(np.interp(0.0, vin_dc, vadc_dc))
    v_7p5kv = float(np.interp(7500.0, vin_dc, vadc_dc))
    v_15kv = float(np.interp(15000.0, vin_dc, vadc_dc))
    dc_err_15kv_pct = float((v_15kv - 3.0) / 3.0 * 100.0)

    # AC metrics
    f, hm = ac[:, 0], ac[:, 1]
    ref = hm[np.argmin(np.abs(f - 10.0))]
    db = 20.0 * np.log10(np.maximum(hm, 1e-12) / ref)
    below = np.where(db <= -3.0)[0]
    f3db_mhz = float(f[below[0]] / 1e6) if len(below) else float("nan")
    flat_100k_db = float(db[np.argmin(np.abs(f - 100e3))])

    # Step response metrics
    t, vdut_tr, vso_tr, vadc_tr = tr[:, 0], tr[:, 1], tr[:, 2], tr[:, 3]
    v_fin = float(vadc_tr[t > 2.5e-6].mean())
    v10, v90 = 0.1 * v_fin, 0.9 * v_fin
    i10 = int(np.argmax(vadc_tr >= v10))
    i90 = int(np.argmax(vadc_tr >= v90))
    rise_ns = float((t[i90] - t[i10]) * 1e9)
    overshoot_pct = float((vadc_tr.max() - v_fin) / v_fin * 100.0)

    metrics = dict(
        range="1:5000_UNIPOLAR",
        dc_0kv_v=round(v_0kv, 6),
        dc_7p5kv_v=round(v_7p5kv, 6),
        dc_15kv_v=round(v_15kv, 6),
        dc_15kv_target_v=3.0,
        dc_15kv_err_pct=round(dc_err_15kv_pct, 4),
        ac_f3db_mhz=round(f3db_mhz, 4),
        ac_flatness_100khz_db=round(flat_100k_db, 4),
        step_final_v=round(v_fin, 5),
        step_rise_10_90_ns=round(rise_ns, 2),
        step_overshoot_pct=round(overshoot_pct, 3),
        pass_dc=abs(dc_err_15kv_pct) < 0.5,
        pass_bw=1.2 <= f3db_mhz <= 1.8,
        pass_step=overshoot_pct < 2.0,
    )
    waves = dict(
        dc_vin=vin_dc, dc_vadc=vadc_dc,
        ac_f=f, ac_db=db,
        tr_t=t, tr_vadc=vadc_tr, tr_vso=vso_tr,
    )
    return metrics, waves


def sim_range_10000(c2_cal: float) -> tuple[dict, dict]:
    """Run DC sweep (-15..+15 kV), AC sweep, and step response for Range 1:10000 Bipolar."""
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        ac_f = td / "ac_10000.txt"
        dc_f = td / "dc_10000.txt"
        tr_f = td / "tr_10000.txt"
        net = "\n".join([
            "* hv-probe-15kv + AFE Range 1:10000 Bipolar",
            "V1 sp dg DC 0 AC 1 PULSE(-15000 15000 0.5u 5n 5n 4u 10u)",
            *common_models_lines(),
            *probe_subckt_lines(c2_cal),
            *afe_10000_lines(),
            ".control",
            "set wr_singlescale",
            "set wr_vecnames",
            "dc V1 -15000 15000 500",
            f"wrdata {dc_f} v(so) v(adc_in)",
            "reset",
            "ac dec 40 10 50Meg",
            "let h = v(adc_in)/(v(dut)-v(dg))*10000",
            "let hm = mag(h)",
            "let hp = ph(h)*180/pi",
            f"wrdata {ac_f} hm hp",
            "reset",
            "tran 2n 3.5u 0 2n",
            f"wrdata {tr_f} v(dut) v(so) v(adc_in)",
            ".endc",
            ".end",
        ]) + "\n"
        run_ngspice(net, td, "range_10000_bip")
        (OUT_DIR / "range_10000_bip.cir").write_text(net, encoding="utf-8")

        dc = load_wrdata(dc_f)
        ac = load_wrdata(ac_f)
        tr = load_wrdata(tr_f)

    vin_dc, vso_dc, vadc_dc = dc[:, 0], dc[:, 1], dc[:, 2]
    v_neg15 = float(np.interp(-15000.0, vin_dc, vadc_dc))
    v_0kv = float(np.interp(0.0, vin_dc, vadc_dc))
    v_pos15 = float(np.interp(15000.0, vin_dc, vadc_dc))
    err_pos_mv = float((v_pos15 - 3.15) * 1e3)
    err_zero_mv = float((v_0kv - 1.65) * 1e3)
    err_neg_mv = float((v_neg15 - 0.15) * 1e3)

    f, hm = ac[:, 0], ac[:, 1]
    ref = hm[np.argmin(np.abs(f - 10.0))]
    db = 20.0 * np.log10(np.maximum(hm, 1e-12) / ref)
    below = np.where(db <= -3.0)[0]
    f3db_mhz = float(f[below[0]] / 1e6) if len(below) else float("nan")
    flat_100k_db = float(db[np.argmin(np.abs(f - 100e3))])

    t, vdut_tr, vso_tr, vadc_tr = tr[:, 0], tr[:, 1], tr[:, 2], tr[:, 3]
    v_init = float(vadc_tr[t < 0.4e-6].mean())
    v_fin = float(vadc_tr[t > 2.5e-6].mean())
    dv = v_fin - v_init
    v10, v90 = v_init + 0.1 * dv, v_init + 0.9 * dv
    i10 = int(np.argmax(vadc_tr >= v10))
    i90 = int(np.argmax(vadc_tr >= v90))
    rise_ns = float((t[i90] - t[i10]) * 1e9)
    overshoot_pct = float((vadc_tr.max() - v_fin) / dv * 100.0)

    metrics = dict(
        range="1:10000_BIPOLAR",
        dc_neg15kv_v=round(v_neg15, 6),
        dc_0kv_v=round(v_0kv, 6),
        dc_pos15kv_v=round(v_pos15, 6),
        targets_v=dict(neg15kv=0.15, zero=1.65, pos15kv=3.15),
        errors_mv=dict(
            neg15kv=round(err_neg_mv, 3),
            zero=round(err_zero_mv, 3),
            pos15kv=round(err_pos_mv, 3),
        ),
        ac_f3db_mhz=round(f3db_mhz, 4),
        ac_flatness_100khz_db=round(flat_100k_db, 4),
        step_init_v=round(v_init, 5),
        step_final_v=round(v_fin, 5),
        step_rise_10_90_ns=round(rise_ns, 2),
        step_overshoot_pct=round(overshoot_pct, 3),
        pass_dc=max(abs(err_pos_mv), abs(err_zero_mv), abs(err_neg_mv)) < 5.0,
        pass_bw=1.2 <= f3db_mhz <= 1.8,
        pass_step=overshoot_pct < 2.0,
    )
    waves = dict(
        dc_vin=vin_dc, dc_vadc=vadc_dc,
        ac_f=f, ac_db=db,
        tr_t=t, tr_vadc=vadc_tr, tr_vso=vso_tr,
    )
    return metrics, waves


def sim_fault_22p5kv(c2_cal: float) -> tuple[dict, dict]:
    """Fault test: +22.5 kV and -22.5 kV Hipot/overvoltage surge on both ranges."""
    results = {}
    waves = {}
    saved_netlists = []

    cases = [
        ("uni_5000_pos22p5kv", afe_5000_lines, +22500.0),
        ("uni_5000_neg22p5kv", afe_5000_lines, -22500.0),
        ("bip_10000_pos22p5kv", afe_10000_lines, +22500.0),
        ("bip_10000_neg22p5kv", afe_10000_lines, -22500.0),
    ]

    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        for name, afe_fn, vpeak in cases:
            tr_f = td / f"{name}.txt"
            net = "\n".join([
                f"* Fault test {name}: {vpeak/1e3:+.1f} kV surge (10ns rise)",
                f"V1 sp dg PULSE(0 {vpeak:.1f} 0.5u 10n 10n 4u 10u)",
                *common_models_lines(),
                *probe_subckt_lines(c2_cal),
                *afe_fn(),
                ".control",
                "set wr_singlescale",
                "set wr_vecnames",
                "tran 2n 4.0u 0 2n",
                f"wrdata {tr_f} v(so) v(div_out) v(adc_in)",
                ".endc",
                ".end",
            ]) + "\n"
            run_ngspice(net, td, name)
            saved_netlists.append(net)
            d = load_wrdata(tr_f)
            t, vso, vdiv, vadc = d[:, 0], d[:, 1], d[:, 2], d[:, 3]
            vmin = float(vadc.min())
            vmax = float(vadc.max())
            safe = (vmin >= -0.3) and (vmax <= 3.6)
            results[name] = dict(
                surge_kv=vpeak / 1e3,
                bnc_peak_v=round(float(vso[np.argmax(np.abs(vso))]), 3),
                div_min_v=round(float(vdiv.min()), 4),
                div_max_v=round(float(vdiv.max()), 4),
                adc_min_v=round(vmin, 4),
                adc_max_v=round(vmax, 4),
                stm32_abs_max_bounds_v=[-0.3, 3.6],
                safe_within_stm32_limits=safe,
            )
            waves[name] = dict(t=t, vso=vso, vdiv=vdiv, vadc=vadc)

    (OUT_DIR / "fault_22p5kv.cir").write_text(saved_netlists[0], encoding="utf-8")
    all_safe = all(v["safe_within_stm32_limits"] for v in results.values())
    return dict(all_cases_safe=all_safe, cases=results), waves


def make_plot(m5: dict, w5: dict, m10: dict, w10: dict, mf: dict, wf: dict, out_png: Path) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.2), dpi=160)
    fig.patch.set_facecolor("#ffffff")

    # Panel 1: DC Transfer Characteristic
    ax = axes[0, 0]
    ax.plot(w5["dc_vin"] / 1e3, w5["dc_vadc"], color="#1d4ed8", lw=2.2,
            label=f"1:5000 Unipolar (15 kV -> {m5['dc_15kv_v']:.4f} V)")
    ax.plot(w10["dc_vin"] / 1e3, w10["dc_vadc"], color="#b91c1c", lw=2.2,
            label=f"1:10000 Bipolar (-15/0/+15 kV -> {m10['dc_neg15kv_v']:.3f}/{m10['dc_0kv_v']:.3f}/{m10['dc_pos15kv_v']:.3f} V)")
    ax.axhline(3.3, color="#6b7280", ls="--", lw=1.0, label="STM32 VREF+ (3.30 V)")
    ax.axhline(0.0, color="#6b7280", ls=":", lw=1.0)
    ax.set_title("DC Transfer: HV Input to STM32 ADC Pin", fontweight="bold")
    ax.set_xlabel("HV Input Voltage [kV]")
    ax.set_ylabel("STM32 ADC Pin Voltage [V]")
    ax.set_xlim(-16, 16)
    ax.set_ylim(-0.2, 3.6)
    ax.grid(True, alpha=0.35)
    ax.legend(fontsize=8.2, loc="upper left")

    # Panel 2: AC Frequency Response
    ax = axes[0, 1]
    ax.semilogx(w5["ac_f"] / 1e3, w5["ac_db"], color="#1d4ed8", lw=2.2,
                label=f"1:5000 Uni: f(-3dB) = {m5['ac_f3db_mhz']:.2f} MHz")
    ax.semilogx(w10["ac_f"] / 1e3, w10["ac_db"], color="#b91c1c", lw=2.0, ls="--",
                label=f"1:10000 Bip: f(-3dB) = {m10['ac_f3db_mhz']:.2f} MHz")
    ax.axhline(-3.0, color="#111827", ls=":", lw=1.2, label="-3 dB cutoff")
    ax.axvline(2000.0, color="#059669", ls="-.", lw=1.1, label="Nyquist (2.0 MHz @ 4 MSPS)")
    ax.set_title("Cascade AC Magnitude Response (Probe + AFE + 1.5 MHz AAF)", fontweight="bold")
    ax.set_xlabel("Frequency [kHz]")
    ax.set_ylabel("Normalized Gain [dB]")
    ax.set_xlim(1e-2, 5e4)
    ax.set_ylim(-35, 3)
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8.2, loc="lower left")

    # Panel 3: Step Response
    ax = axes[1, 0]
    ax.plot(w5["tr_t"] * 1e6, w5["tr_vadc"], color="#1d4ed8", lw=2.2,
            label=f"1:5000 (0->15 kV): tr={m5['step_rise_10_90_ns']:.0f} ns, OS={m5['step_overshoot_pct']:.2f}%")
    ax.plot(w10["tr_t"] * 1e6, w10["tr_vadc"], color="#b91c1c", lw=2.2,
            label=f"1:10000 (-15->+15 kV): tr={m10['step_rise_10_90_ns']:.0f} ns, OS={m10['step_overshoot_pct']:.2f}%")
    ax.set_title("Step Response at STM32 ADC Pin (5 ns HV Step)", fontweight="bold")
    ax.set_xlabel("Time [us]")
    ax.set_ylabel("STM32 ADC Pin Voltage [V]")
    ax.set_xlim(0.2, 2.2)
    ax.set_ylim(-0.1, 3.5)
    ax.grid(True, alpha=0.35)
    ax.legend(fontsize=8.2, loc="lower right")

    # Panel 4: 22.5 kV Hipot / Overvoltage Fault Clamping
    ax = axes[1, 1]
    c_u_p = wf["uni_5000_pos22p5kv"]
    c_u_n = wf["uni_5000_neg22p5kv"]
    c_b_p = wf["bip_10000_pos22p5kv"]
    c_b_n = wf["bip_10000_neg22p5kv"]
    ax.plot(c_u_p["t"] * 1e6, c_u_p["vadc"], color="#1d4ed8", lw=2.0,
            label=f"1:5000 +22.5 kV (max={mf['cases']['uni_5000_pos22p5kv']['adc_max_v']:.3f} V)")
    ax.plot(c_u_n["t"] * 1e6, c_u_n["vadc"], color="#0284c7", lw=1.8, ls="--",
            label=f"1:5000 -22.5 kV (min={mf['cases']['uni_5000_neg22p5kv']['adc_min_v']:.3f} V)")
    ax.plot(c_b_p["t"] * 1e6, c_b_p["vadc"], color="#b91c1c", lw=2.0,
            label=f"1:10000 +22.5 kV (max={mf['cases']['bip_10000_pos22p5kv']['adc_max_v']:.3f} V)")
    ax.plot(c_b_n["t"] * 1e6, c_b_n["vadc"], color="#ea580c", lw=1.8, ls="--",
            label=f"1:10000 -22.5 kV (min={mf['cases']['bip_10000_neg22p5kv']['adc_min_v']:.3f} V)")
    ax.axhline(3.6, color="#dc2626", ls=":", lw=1.5, label="STM32 Abs Max (+3.60 V / -0.30 V)")
    ax.axhline(-0.3, color="#dc2626", ls=":", lw=1.5)
    ax.fill_between([0, 4.0], -0.3, 3.6, color="#dcfce7", alpha=0.25)
    ax.set_title("22.5 kV Hipot Surge Fault Test (ADC Clamp Verification)", fontweight="bold")
    ax.set_xlabel("Time [us]")
    ax.set_ylabel("STM32 ADC Pin Voltage [V]")
    ax.set_xlim(0.2, 2.5)
    ax.set_ylim(-0.55, 3.95)
    ax.grid(True, alpha=0.35)
    ax.legend(fontsize=7.8, loc="center right")

    fig.suptitle(
        "hv-probe-15kv (120 MOhm || 2.75 pF) + Wireless DAQ AFE Cascade — ngspice Verification",
        fontsize=12.5,
        fontweight="bold",
        y=0.985,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(out_png)
    plt.close(fig)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not Path(NGSPICE).exists():
        print(f"ERROR: ngspice not found at {NGSPICE}", file=sys.stderr)
        return 1

    print(f"[1/4] Calibrating 12-stage hv-probe-15kv C2 using {NGSPICE}...")
    c2_cal = calibrate_probe_c2()
    print(f"      C2_ideal = {C2_IDEAL*1e12:.2f} pF, C2_calibrated = {c2_cal*1e12:.2f} pF")

    print("[2/4] Simulating Range 1:5000 Unipolar (DC, AC, Step)...")
    m5, w5 = sim_range_5000(c2_cal)
    print(f"      15 kV -> {m5['dc_15kv_v']:.4f} V (err {m5['dc_15kv_err_pct']:+.3f}%), "
          f"f3dB = {m5['ac_f3db_mhz']:.3f} MHz, tr = {m5['step_rise_10_90_ns']:.1f} ns, OS = {m5['step_overshoot_pct']:.2f}%")

    print("[3/4] Simulating Range 1:10000 Bipolar (DC, AC, Step)...")
    m10, w10 = sim_range_10000(c2_cal)
    print(f"      -15/0/+15 kV -> {m10['dc_neg15kv_v']:.4f} / {m10['dc_0kv_v']:.4f} / {m10['dc_pos15kv_v']:.4f} V, "
          f"f3dB = {m10['ac_f3db_mhz']:.3f} MHz, tr = {m10['step_rise_10_90_ns']:.1f} ns, OS = {m10['step_overshoot_pct']:.2f}%")

    print("[4/4] Simulating +/-22.5 kV Hipot Surge Fault Clamping...")
    mf, wf = sim_fault_22p5kv(c2_cal)
    for cname, cdata in mf["cases"].items():
        print(f"      {cname:22s}: ADC=[{cdata['adc_min_v']:+.4f}, {cdata['adc_max_v']:+.4f}] V -> "
              f"{'SAFE' if cdata['safe_within_stm32_limits'] else 'FAIL'}")

    summary = dict(
        simulator=NGSPICE,
        probe_model=dict(
            R1_mohm=R1_TOTAL / 1e6,
            C1_pf=C1_TOTAL * 1e12,
            R2_phys_ohm=round(R2_PHYS, 2),
            C2_calibrated_pf=round(c2_cal * 1e12, 2),
            coax_len_m=PROBE["cab_len"],
        ),
        range_5000_unipolar=m5,
        range_10000_bipolar=m10,
        fault_22p5kv=mf,
        overall_pass=bool(
            m5["pass_dc"] and m5["pass_bw"] and m5["pass_step"]
            and m10["pass_dc"] and m10["pass_bw"] and m10["pass_step"]
            and mf["all_cases_safe"]
        ),
    )

    summary_path = OUT_DIR / "afe_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    plot_path = OUT_DIR / "afe_sim.png"
    make_plot(m5, w5, m10, w10, mf, wf, plot_path)

    print(f"\nSaved: {summary_path}")
    print(f"Saved: {plot_path}")
    print(f"OVERALL PASS: {summary['overall_pass']}")
    return 0 if summary["overall_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
