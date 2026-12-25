"""Empirical FEM + Thermal + Post-Layout SPICE verification of AI Studio's Option A
compact layout (Rev 4: 188 x 16 mm straight rectangle, 9.5 mm stage pitch,
114 mm HV divider stack, 155 mm PEEK neck) vs current Rev 3 (253 x 26 mm, 14 mm pitch).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.probe_sim import P, calibrate, run, OUT as SPICE_OUT

EPS0 = 8.8541878128e-12


def solve_electrostatic_compact(pitch_mm: float = 9.5, tube_end_mm: float = 155.0,
                                V_hv: float = 15e3, V_hipot: float = 22.5e3):
    """2D axisymmetric electrostatic solver for compact Rev 4 geometry."""
    dr = 1.0e-3
    dz = 1.0e-3
    nr, nz = 100, 230  # r: 0..99 mm, z: -40..189 mm
    z0 = -40e-3
    r = np.arange(nr) * dr
    z = z0 + np.arange(nz) * dz
    R, Z = np.meshgrid(r, z, indexing="ij")

    tube_end = tube_end_mm * 1e-3
    eps_r = np.ones((nr, nz), dtype=np.float64)
    in_tube = (R <= 12e-3) & (Z >= 16e-3) & (Z <= tube_end)
    eps_r[in_tube] = 3.2

    fixed = np.zeros((nr, nz), dtype=bool)
    V = np.zeros((nr, nz), dtype=np.float64)
    fixed[-1, :] = True
    fixed[:, 0] = True
    fixed[:, -1] = True

    # Grounded aluminum comp box starting at z = tube_end (r <= 12 mm for 16 mm PCB + walls)
    gnd_box = (R <= 14e-3) & (Z >= tube_end)
    fixed[gnd_box] = True
    V[gnd_box] = 0.0

    # Corona ring at tip (z=12 mm, major R=10 mm, minor a=3 mm)
    ring = ((R - 10e-3) ** 2 + (Z - 12e-3) ** 2 <= (3.0e-3) ** 2) | ((R <= 10e-3) & (np.abs(Z - 12e-3) <= 2e-3))
    fixed[ring] = True
    V[ring] = V_hv

    # 12 HV stages at pitch_mm (z = 34, 43.5, ..., 138.5 mm; stack length = 114 mm)
    N = 12
    pitch = pitch_mm * 1e-3
    z_start = 34e-3  # after RTIP1-3 (8.5 mm pitch)
    stage_z = [z_start + i * pitch for i in range(N)]
    stage_masks = []
    for i, zs in enumerate(stage_z):
        m = (R <= 5e-3) & (np.abs(Z - zs) <= 2.5e-3)
        v_node = V_hv * (N - i) / N
        fixed[m] = True
        V[m] = v_node
        stage_masks.append((i, zs, v_node, m))

    ep_rp = 2 * eps_r[:-1, :] * eps_r[1:, :] / (eps_r[:-1, :] + eps_r[1:, :])
    ep_zp = 2 * eps_r[:, :-1] * eps_r[:, 1:] / (eps_r[:, :-1] + eps_r[:, 1:])

    ri = R[1:-1, 1:-1]
    a_rp = ep_rp[1:, 1:-1] * (ri + 0.5 * dr) / (ri * dr * dr)
    a_rm = ep_rp[:-1, 1:-1] * (ri - 0.5 * dr) / (ri * dr * dr)
    a_zp = ep_zp[1:-1, 1:] / (dz * dz)
    a_zm = ep_zp[1:-1, :-1] / (dz * dz)
    a_c = a_rp + a_rm + a_zp + a_zm

    ax_rp = 4.0 * ep_rp[0, 1:-1] / (dr * dr)
    ax_zp = ep_zp[0, 1:] / (dz * dz)
    ax_zm = ep_zp[0, :-1] / (dz * dz)
    ax_c = ax_rp + ax_zp + ax_zm

    ii, jj = np.meshgrid(np.arange(1, nr - 1), np.arange(1, nz - 1), indexing="ij")
    red = ((ii + jj) % 2 == 0) & (~fixed[1:-1, 1:-1])
    blk = ((ii + jj) % 2 == 1) & (~fixed[1:-1, 1:-1])
    jj_ax = np.arange(1, nz - 1)
    ax_red = (jj_ax % 2 == 0) & (~fixed[0, 1:-1])
    ax_blk = (jj_ax % 2 == 1) & (~fixed[0, 1:-1])

    omega = 1.65
    for _ in range(3000):
        v_ax = (ax_rp * V[1, 1:-1] + ax_zp * V[0, 2:] + ax_zm * V[0, :-2]) / ax_c
        V[0, 1:-1] = np.where(ax_red, V[0, 1:-1] + omega * (v_ax - V[0, 1:-1]), V[0, 1:-1])
        vn = (a_rp * V[2:, 1:-1] + a_rm * V[:-2, 1:-1] + a_zp * V[1:-1, 2:] + a_zm * V[1:-1, :-2]) / a_c
        V[1:-1, 1:-1] = np.where(red, V[1:-1, 1:-1] + omega * (vn - V[1:-1, 1:-1]), V[1:-1, 1:-1])

        v_ax = (ax_rp * V[1, 1:-1] + ax_zp * V[0, 2:] + ax_zm * V[0, :-2]) / ax_c
        V[0, 1:-1] = np.where(ax_blk, V[0, 1:-1] + omega * (v_ax - V[0, 1:-1]), V[0, 1:-1])
        vn = (a_rp * V[2:, 1:-1] + a_rm * V[:-2, 1:-1] + a_zp * V[1:-1, 2:] + a_zm * V[1:-1, :-2]) / a_c
        V[1:-1, 1:-1] = np.where(blk, V[1:-1, 1:-1] + omega * (vn - V[1:-1, 1:-1]), V[1:-1, 1:-1])

    assert np.isfinite(V).all() and V.max() <= V_hv * 1.001 and V.min() >= -1.0, "SOR diverged"

    Er = -np.gradient(V, dr, axis=0)
    Ez = -np.gradient(V, dz, axis=1)
    Emag = np.hypot(Er, Ez)

    air_mask = (~in_tube) & (~fixed)
    pot_mask = in_tube & (~fixed)
    e_air_15 = float(Emag[air_mask].max() / 1e6)
    e_pot_15 = float(Emag[pot_mask].max() / 1e6)

    # Per-stage Cg through r = 13 mm shell
    r_shell_idx = 13
    r_shell = r[r_shell_idx]
    half_p = pitch / 2.0
    cg_pF = []
    for i, zs, v_node, _ in stage_masks:
        j_lo = int(round((zs - half_p - z0) / dz))
        j_hi = int(round((zs + half_p - z0) / dz))
        q_i = float(np.sum(EPS0 * Er[r_shell_idx, j_lo:j_hi] * (2 * math.pi * r_shell * dz)))
        cg_pF.append(q_i / v_node * 1e12 if v_node > 0 else 0.0)

    j_ring_hi = int(round((22e-3 - z0) / dz))
    q_ring = float(np.sum(EPS0 * Er[16, :j_ring_hi] * (2 * math.pi * r[16] * dz)))
    c_ring_pF = q_ring / V_hv * 1e12

    # Thermal model for compact 114 mm stack inside 140 mm external PEEK length
    P_dc = (15e3) ** 2 / 120e6  # 1.875 W
    L_stack = 12 * pitch  # 0.114 m
    area_ext = math.pi * 24e-3 * 0.140
    Rth_conv = 1.0 / (10.0 * area_ext)
    Rth_pot = math.log(10.0 / 5.0) / (2 * math.pi * 0.8 * L_stack)
    Rth_peek = math.log(12.0 / 10.0) / (2 * math.pi * 0.25 * L_stack)
    Rth_tot = Rth_conv + Rth_pot + Rth_peek
    dT_dc = P_dc * Rth_tot

    return dict(
        max_E_air_kV_mm_at_15kV=round(e_air_15, 3),
        max_E_air_kV_mm_at_hipot=round(e_air_15 * V_hipot / V_hv, 3),
        max_E_potting_kV_mm_at_15kV=round(e_pot_15, 3),
        max_E_potting_kV_mm_at_hipot=round(e_pot_15 * V_hipot / V_hv, 3),
        extracted_Cg_per_stage_pF=[round(x, 4) for x in cg_pF],
        extracted_Cg_mean_pF=round(float(np.mean(cg_pF)), 4),
        extracted_Cring_pF=round(c_ring_pF, 3),
        Rth_total_K_per_W=round(Rth_tot, 2),
        dT_steady_DC_15kV_C=round(dT_dc, 1),
        T_internal_at_25C_amb_C=round(25.0 + dT_dc, 1),
    )


def main():
    rev3_fem = json.loads((ROOT / "sim" / "fem" / "out" / "field_summary.json").read_text())
    rev3_spice = json.loads((SPICE_OUT / "post_layout_summary.json").read_text())

    rev4_em = solve_electrostatic_compact(pitch_mm=9.5, tube_end_mm=155.0)
    cg4 = rev4_em["extracted_Cg_mean_pF"] * 1e-12
    cring4 = max(1.0e-12, rev4_em["extracted_Cring_pF"] * 1e-12)

    rev4_spice = {}
    for K in (1000, 2000):
        # Tighter 1.5mm pitch 0603 bank on 4-layer 0.21mm prepreg -> lower ESL2
        esl2 = 0.045e-9 if K == 2000 else 0.09e-9
        p = calibrate(P(K=K, Cg=cg4, Cring=cring4, esl2=esl2, Rtip=300.0, Rd=10.0), iters=3)
        m = run(p, tag=f"rev4_compact_{K}", keep=True)
        rev4_spice[f"{K}:1"] = dict(
            Cg_pF=round(cg4 * 1e12, 4),
            Cring_pF=round(cring4 * 1e12, 3),
            esl2_nH=round(esl2 * 1e9, 3),
            C2_cal_pF=round(p.C2 * 1e12, 1),
            **m,
        )

    out = dict(
        rev3_253x26=dict(
            area_mm2=253 * 26,
            fem=rev3_fem["electrostatic"],
            thermal=rev3_fem["thermal"],
            spice=rev3_spice,
        ),
        rev4_compact_188x16=dict(
            area_mm2=188 * 16,
            fem_thermal=rev4_em,
            spice=rev4_spice,
        ),
    )
    out_json = SPICE_OUT / "rev4_compact_comparison.json"
    out_json.write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))

    # Plot AC & Step comparison: Rev 3 vs Rev 4 (1000:1 and 2000:1)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8))
    for tag, label, ls, col in [
        ("post_layout_1000", "Rev 3 (253x26) 1000:1", "--", "#1f77b4"),
        ("rev4_compact_1000", "Rev 4 (188x16) 1000:1", "-", "#1f77b4"),
        ("post_layout_2000", "Rev 3 (253x26) 2000:1", "--", "#d62728"),
        ("rev4_compact_2000", "Rev 4 (188x16) 2000:1", "-", "#d62728"),
    ]:
        ac = np.loadtxt(SPICE_OUT / f"{tag}_ac.txt", skiprows=1)
        f = ac[:, 0]
        mag = np.hypot(ac[:, 1], ac[:, 2])
        db = 20 * np.log10(mag / mag[0])
        ax1.semilogx(f / 1e6, db, ls=ls, color=col, lw=1.8, label=label)

        tr = np.loadtxt(SPICE_OUT / f"{tag}_tf.txt", skiprows=1)
        t_ns = tr[:, 0] * 1e9
        v = tr[:, 1]
        v_norm = v / v[-1]
        ax2.plot(t_ns, v_norm, ls=ls, color=col, lw=1.8, label=label)

    ax1.axhline(-3.0, color="k", ls=":", lw=0.8)
    ax1.axvline(100.0, color="g", ls=":", lw=0.8)
    ax1.set_xlim(1, 500); ax1.set_ylim(-12, 3)
    ax1.set_xlabel("Frequency [MHz]"); ax1.set_ylabel("Normalized Gain [dB]")
    ax1.set_title("Post-Layout AC Response: Rev 3 vs Rev 4 Compact")
    ax1.grid(True, which="both", alpha=0.3); ax1.legend(fontsize=8)

    ax2.set_xlim(0, 25); ax2.set_ylim(-0.05, 1.15)
    ax2.set_xlabel("Time [ns]"); ax2.set_ylabel("Normalized Step Output")
    ax2.set_title("Post-Layout Step Response: Rev 3 vs Rev 4 Compact")
    ax2.grid(True, alpha=0.3); ax2.legend(fontsize=8)

    fig.tight_layout()
    fig.savefig(SPICE_OUT / "rev4_compact_compare.png", dpi=130)
    print("Saved plot:", SPICE_OUT / "rev4_compact_compare.png")


if __name__ == "__main__":
    main()
