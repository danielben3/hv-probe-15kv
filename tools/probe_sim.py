"""Parametric ngspice netlist generator + runner + post-processor for the
15 kV / >=100 MHz passive HV probe.

Topology (see docs/spec.md):
  DUT --L_hv--> tip(ring) --[N x stage: L_s -> R_s || (Rd + ESL + C_s)]--> lo
  lo: R2 || (Rd2 + ESL2 + C2) [|| optional Rx/Cx for 2000:1]
  lo --50R--> 50 ohm coax (LTRA) --> scope 1M || 15p
  Ground lead L_gnd between DUT ground and probe ground (node 0).
Every stage node also has stray Cg to ground and optional Ch to the tip ring.

Usage:  python tools/probe_sim.py            (nominal run, writes sim/spice/out/)
        python tools/probe_sim.py --sweep    (design sweeps)
        python tools/probe_sim.py --mc 500   (Monte Carlo)
"""
from __future__ import annotations

import argparse
import dataclasses as dc
import json
import math
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "sim" / "spice" / "out"
NGSPICE = os.environ.get("NGSPICE", r"C:\Spice64\bin\ngspice_con.exe")


@dc.dataclass
class P:
    K: float = 1000.0          # target attenuation (1000 or 2000)
    N: int = 12                # number of HV stages (Bourns CHV2512 10M 3kV + Yageo CC1812 33pF 3kV C0G)
    Rs: float = 10e6           # resistor per stage [ohm]
    Cs: float = 33e-12         # HV C0G capacitor per stage [F] -> C1 = 2.75 pF
    Rd: float = 10.0           # damping resistor per stage [ohm] (12*10 = 120 ohm)
    Ls: float = 12e-9          # trace/partial inductance per stage [H]
    esl: float = 1.0e-9        # ESL of stage capacitor [H]
    Cg: float = 0.15e-12       # stray to ground per stage node [F]
    Ch: float = 0.0            # stray to tip ring per stage node [F]
    Cring: float = 2e-12       # corona ring to ground [F]
    Rtip: float = 300.0        # series tip damping resistor [ohm] (3x 100R 2512 in series)
    Lhv: float = 100e-9        # HV input lead inductance [H]
    Lgnd: float = 100e-9       # ground lead inductance [H]
    Rsrc: float = 25.0         # test source impedance [ohm]
    esl2: float = 0.12e-9      # low-arm capacitor bank ESL [H] (4x parallel 0805 C0G)
    esr2: float = 0.05         # realistic ESR of 4x parallel 0805 C0G [ohm]
    Rterm: float = 50.0        # series termination [ohm]
    cab_len: float = 1.2       # coax length [m]
    cab_R: float = 0.5         # coax series R per m [ohm/m]
    cab_L: float = 250e-9      # [H/m]
    cab_C: float = 100e-12     # [F/m]
    Rscope: float = 1e6
    Cscope: float = 15e-12
    # calibration knobs (None -> ideal value computed from nominal parts)
    C2: float | None = None
    R2: float | None = None
    # per-stage tolerance multipliers for Monte Carlo
    rs_mult: list | None = None
    cs_mult: list | None = None

    # ---------- derived -------------------------------------------------
    def R1(self):
        m = self.rs_mult or [1.0] * self.N
        return sum(self.Rs * x for x in m)

    def C1(self):
        m = self.cs_mult or [1.0] * self.N
        return 1.0 / sum(1.0 / (self.Cs * x) for x in m)

    def R2eff(self):
        return self.R1() / (self.K - 1.0)

    def R2phys(self):
        # scope 1 Mohm is in parallel with the low arm at DC
        return 1.0 / (1.0 / self.R2eff() - 1.0 / self.Rscope)

    def C2ideal(self):
        # R1*C1 = R2eff*(C2 + Ccable + Cscope)
        return self.R1() * self.C1() / self.R2eff() - self.cab_C * self.cab_len - self.Cscope

    def Rd2(self):
        # damped capacitive divider condition: Rd1*C1 = Rd2*C2eff
        c2eff = (self.C2 or self.C2ideal()) + self.cab_C * self.cab_len + self.Cscope
        return self.Rd * self.N * self.C1() / c2eff


def netlist(p: P, analyses: str) -> str:
    rsm = p.rs_mult or [1.0] * p.N
    csm = p.cs_mult or [1.0] * p.N
    C2 = p.C2 if p.C2 is not None else p.C2ideal()
    R2 = p.R2 if p.R2 is not None else p.R2phys()
    L = [f"* HV probe model K={p.K} N={p.N}",
         "V1 sp dg DC 0 AC 1 PULSE(0 1 1n 200p 200p 1 2)",
         f"Rsrc sp dut {p.Rsrc}",
         f"Lgnd dg 0 {p.Lgnd}",
         f"Lhv dut tip {p.Lhv}",
         f"Rtip tip n0 {p.Rtip}",
         f"Cring n0 0 {p.Cring}"]
    for i in range(p.N):
        a, b = f"n{i}", (f"n{i+1}" if i < p.N - 1 else "lo")
        L += [f"Ls{i} {a} m{i} {p.Ls}",
              f"Rs{i} m{i} {b} {p.Rs * rsm[i]}",
              f"Rd{i} m{i} x{i} {p.Rd}",
              f"Le{i} x{i} y{i} {p.esl}",
              f"Cs{i} y{i} {b} {p.Cs * csm[i]}"]
        if i < p.N - 1:
            L.append(f"Cg{i} {b} 0 {p.Cg}")
            if p.Ch > 0:
                L.append(f"Ch{i} {b} n0 {p.Ch}")
    L += [f"Rlo lo 0 {R2}",
          f"Rdlo lo z1 {p.esr2}",
          f"Lelo z1 z2 {p.esl2}",
          f"Clo z2 0 {C2}",
          f"Rt lo co {p.Rterm}",
          "O1 co 0 so 0 cab",
          f".model cab ltra r={p.cab_R} l={p.cab_L} g=0 c={p.cab_C} len={p.cab_len}",
          f"Rsc so 0 {p.Rscope}",
          f"Csc so 0 {p.Cscope}",
          ".control", "set wr_singlescale", "set wr_vecnames", analyses, ".endc", ".end"]
    return "\n".join(L) + "\n"


def run(p: P, tag: str = "nom", tran_fast=True, tran_slow=False, keep=False):
    """Run AC + transients, return metrics dict."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        an = [f"ac dec 40 1 2g",
              f"let h = v(so)/(v(dut)-v(dg))*{p.K}",
              "let hm = mag(h)", "let hp = ph(h)",
              f"wrdata {td/'ac.txt'} hm hp", "reset"]
        if tran_fast:
            an += ["tran 5p 60n 0 5p",
                   f"wrdata {td/'tf.txt'} v(so) v(dut) v(dg)", "reset"]
        if tran_slow:
            # long step for low-frequency (R/C) compensation check
            an += ["alter @V1[pulse] = [ 0 1 10u 10n 10n 4m 10m ]",
                   "tran 200n 3m 0 200n",
                   f"wrdata {td/'ts.txt'} v(so) v(dut) v(dg)"]
        cir = td / "probe.cir"
        cir.write_text(netlist(p, "\n".join(an)))
        r = subprocess.run([NGSPICE, "-b", str(cir)], capture_output=True, text=True, timeout=600)
        if r.returncode != 0 or not (td / "ac.txt").exists():
            raise RuntimeError(f"ngspice failed rc={r.returncode}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
        m = metrics(p, td)
        if keep:
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / f"{tag}.cir").write_text(netlist(p, "* analyses run from tools/probe_sim.py"))
            for f in ("ac.txt", "tf.txt", "ts.txt"):
                if (td / f).exists():
                    (OUT / f"{tag}_{f}").write_text((td / f).read_text())
        return m


def _load(f):
    return np.loadtxt(f, skiprows=1)


def metrics(p: P, td: Path) -> dict:
    a = _load(td / "ac.txt")
    f, hm = a[:, 0], a[:, 1]
    ref = hm[np.argmin(abs(f - 10))]
    db = 20 * np.log10(hm / ref)
    below = np.where(db < -3.0)[0]
    f3 = float(f[below[0]]) if len(below) else float("inf")
    peak_db = float(db[f < (f3 if math.isfinite(f3) else 2e9)].max())
    flat = db[(f >= 1) & (f <= 50e6)]
    lf = hm[np.argmin(abs(f - 10))]; mf = hm[np.argmin(abs(f - 100e3))]
    out = dict(f3db_MHz=f3 / 1e6, ac_peak_dB=peak_db,
               flat_dev_dB=float(max(abs(flat.max()), abs(flat.min()))),
               lf_comp_err_pct=float((mf - lf) / lf * 100),
               ratio_10Hz=float(p.K / lf) if lf else None)
    if (td / "tf.txt").exists():
        t = _load(td / "tf.txt")
        tt, vo, vin = t[:, 0], t[:, 1] * p.K, t[:, 2] - t[:, 3]
        fin = vo[-200:].mean()
        v10, v90 = 0.1 * fin, 0.9 * fin
        i10 = np.argmax(vo >= v10); i90 = np.argmax(vo >= v90)
        out.update(rise_ns=float((tt[i90] - tt[i10]) * 1e9),
                   overshoot_pct=float((vo.max() - fin) / fin * 100),
                   tf_final=float(fin))
    if (td / "ts.txt").exists():
        t = _load(td / "ts.txt")
        tt, vo = t[:, 0], t[:, 1] * p.K
        sel = lambda a, b: vo[(tt > a) & (tt < b)].mean()
        early, late = sel(12e-6, 20e-6), sel(2.8e-3, 3.0e-3)
        out.update(lf_early=float(early), lf_late=float(late),
                   lf_comp_err_pct=float((early - late) / late * 100))
    return out


def calibrate(p: P, iters: int = 3) -> P:
    """Emulate the production compensation trim: adjust C2 until the
    mid-band (100 kHz) gain equals the DC (10 Hz) gain."""
    p = dc.replace(p)
    cext = p.cab_C * p.cab_len + p.Cscope
    for _ in range(iters):
        m = run(p, tran_fast=False)
        c2 = p.C2 if p.C2 is not None else p.C2ideal()
        c2eff = (c2 + cext) * (1 + m["lf_comp_err_pct"] / 100)
        p.C2 = c2eff - cext
    return p


def nominal(K=1000, **kw):
    p = calibrate(P(K=K, **kw))
    d = dict(params=dict(R1=p.R1(), C1=p.C1(), R2phys=p.R2phys(), C2=p.C2, C2_uncal=P(K=K, **kw).C2ideal(),
                         Rd2=p.Rd2()))
    d["metrics"] = run(p, tag=f"nominal_{int(K)}", keep=True)
    return p, d


def sweep():
    res = []
    base = calibrate(P())
    grid = dict(Rd=[15, 27, 39, 47, 56, 68], esl2=[0.08e-9, 0.12e-9, 0.25e-9, 0.5e-9],
                Lgnd=[25e-9, 50e-9, 100e-9, 200e-9],
                Lhv=[25e-9, 50e-9, 100e-9, 200e-9], Cg=[0.05e-12, 0.15e-12, 0.3e-12, 0.5e-12],
                cab_len=[0.5, 1.2, 2.0, 3.0], Cs=[22e-12, 33e-12, 47e-12])
    for k, vals in grid.items():
        for v in vals:
            p = calibrate(dc.replace(base, **{k: v}))
            m = run(p)
            res.append(dict(param=k, value=v, **m))
            print(f"{k:8s}={v:<10.3g} f3={m['f3db_MHz']:7.1f} MHz peak={m['ac_peak_dB']:5.2f} dB "
                  f"tr={m['rise_ns']:5.2f} ns OS={m['overshoot_pct']:5.1f} %", flush=True)
    return res


def monte_carlo(n, seed=1, r_tol=0.01, c_tol=0.05, pad_step=22e-12, trim_span=40e-12):
    """C0G J(5%) / R F(1%) uniform. Calibration: DC ratio trimmed by R2 pot,
    C2 = fixed bank + select-on-test padding (pad_step) + trimmer (trim_span)."""
    rng = random.Random(seed)
    base = P()
    out = []
    for k in range(n):
        rs = [1 + rng.uniform(-r_tol, r_tol) for _ in range(base.N)]
        cs = [1 + rng.uniform(-c_tol, c_tol) for _ in range(base.N)]
        cg = base.Cg * rng.uniform(0.5, 2.0)
        p = calibrate(dc.replace(base, rs_mult=rs, cs_mult=cs, Cg=cg), iters=2)
        c2i = p.C2
        # residual trimmer resolution +/-0.2%
        p.C2 = c2i * (1 + rng.uniform(-0.002, 0.002))
        m = run(p)
        m.update(C2_needed_pF=c2i * 1e12)
        out.append(m)
        if k % 20 == 0:
            print(f"MC {k}/{n}: f3={m['f3db_MHz']:.1f} MHz OS={m['overshoot_pct']:.1f}%", flush=True)
    return out


def tune():
    base = P()
    for rt in (200, 220, 246, 270, 300):
        for rd in (10, 15, 22):
            m = run(calibrate(dc.replace(base, Rtip=rt, Rd=rd), iters=2))
            print(f"Rtip={rt:3d} Rd={rd:2d} -> f3={m['f3db_MHz']:6.1f} MHz peak={m['ac_peak_dB']:4.2f} dB "
                  f"tr={m['rise_ns']:4.2f} ns OS={m['overshoot_pct']:4.1f}%", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--tune", action="store_true")
    ap.add_argument("--mc", type=int, default=0)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.tune:
        tune()
    elif a.sweep:
        (OUT / "sweep.json").write_text(json.dumps(sweep(), indent=1))
    elif a.mc:
        r = monte_carlo(a.mc)
        (OUT / "mc.json").write_text(json.dumps(r, indent=1))
        f3 = np.array([x["f3db_MHz"] for x in r]); os_ = np.array([x["overshoot_pct"] for x in r])
        c2 = np.array([x["C2_needed_pF"] for x in r])
        print(json.dumps(dict(n=len(r), f3_min=f3.min(), f3_p10=np.percentile(f3, 10), f3_med=np.median(f3),
                              os_max=os_.max(), os_p90=np.percentile(os_, 90),
                              C2_needed_min_pF=c2.min(), C2_needed_max_pF=c2.max()), indent=1))
    else:
        for K in (1000, 2000):
            # In 2000:1 mode, adding a second parallel bank of 0805 C0G caps halves esl2
            kw = dict(esl2=0.06e-9) if K == 2000 else {}
            p, d = nominal(K, **kw)
            print(json.dumps(d, indent=1))
            (OUT / f"nominal_{int(K)}.json").write_text(json.dumps(d, indent=1))
