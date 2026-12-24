"""Stage 3: 2D Axisymmetric Electrostatic Solver (Laplace/Gauss) + Thermal &
Voltage-vs-Frequency Derating Analysis for the 15 kV / >=100 MHz HV Probe.

Geometry (axisymmetric r-z):
  - 12 HV stages distributed linearly along z = 20..188 mm (pitch = 14 mm,
    stack length = 168 mm) on a narrow PCB (effective radius r_pcb = 5 mm)
  - Corona ring / torus at tip (z = 12 mm, major R = 10 mm, minor a = 3 mm) at V = 15 kV
  - Silicone potting (eps_r = 3.2) inside PEEK tube (OD 24 mm, ID 20 mm, eps_r = 3.2)
  - Outer grounded shield / compensation box base at z >= 198 mm (V = 0)
  - Far-field grounded boundary at r = 120 mm, z = -60..240 mm

Outputs (in sim/fem/out/):
  - field_summary.json: max E in air, max E in potting, extracted per-stage Cg [pF],
    Cring [pF], thermal steady-state delta-T, and V_rms(f) derating table.
  - field_map.png: 2D potential & |E| field heatmap + axial profile.
  - derating_curve.png: safe working voltage (V_rms / V_pk) vs frequency (DC to 100 MHz).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "sim" / "fem" / "out"
EPS0 = 8.8541878128e-12


def solve_electrostatic(V_hv: float = 15e3, V_hipot: float = 22.5e3):
    """2D axisymmetric finite-difference solver with spatially varying eps_r
    using vectorized red-black SOR (fast in pure NumPy, ~2s)."""
    dr = 1.0e-3   # 1 mm grid
    dz = 1.0e-3
    nr, nz = 100, 260  # r: 0..99 mm, z: -40..219 mm
    z0 = -40e-3
    r = np.arange(nr) * dr
    z = z0 + np.arange(nz) * dz
    R, Z = np.meshgrid(r, z, indexing="ij")

    # Dielectric map: potting + PEEK tube (r <= 12 mm, 16 mm <= z <= 198 mm)
    eps_r = np.ones((nr, nz), dtype=np.float64)
    in_tube = (R <= 12e-3) & (Z >= 16e-3) & (Z <= 198e-3)
    eps_r[in_tube] = 3.2

    # Dirichlet electrodes mask & potential
    fixed = np.zeros((nr, nz), dtype=bool)
    V = np.zeros((nr, nz), dtype=np.float64)

    # Outer box boundary = 0 V (except r=0 which is symmetry axis dV/dr=0)
    fixed[-1, :] = True
    fixed[:, 0] = True
    fixed[:, -1] = True

    # Grounded aluminium compensation box at z >= 198 mm, r <= 18 mm
    gnd_box = (R <= 18e-3) & (Z >= 198e-3)
    fixed[gnd_box] = True
    V[gnd_box] = 0.0

    # Corona ring (torus centered at z=12mm, major R=10mm, minor a=3mm) + tip stem
    ring = ((R - 10e-3) ** 2 + (Z - 12e-3) ** 2 <= (3.0e-3) ** 2) | ((R <= 10e-3) & (np.abs(Z - 12e-3) <= 2e-3))
    fixed[ring] = True
    V[ring] = V_hv

    # 12 HV stage nodes along z = 24, 38, ..., 178 mm (pitch 14 mm), width 6 mm, r <= 5 mm
    N = 12
    stage_z = [24e-3 + i * 14e-3 for i in range(N)]
    stage_masks = []
    for i, zs in enumerate(stage_z):
        m = (R <= 5e-3) & (np.abs(Z - zs) <= 3e-3)
        # Linear voltage grading across 12 equal stages
        v_node = V_hv * (N - i) / N
        fixed[m] = True
        V[m] = v_node
        stage_masks.append((i, zs, v_node, m))

    # Precompute harmonic-averaged face permittivities for div(eps grad V) = 0
    ep_rp = 2 * eps_r[:-1, :] * eps_r[1:, :] / (eps_r[:-1, :] + eps_r[1:, :])  # (nr-1, nz)
    ep_zp = 2 * eps_r[:, :-1] * eps_r[:, 1:] / (eps_r[:, :-1] + eps_r[:, 1:])  # (nr, nz-1)

    # Interior coefficients for i = 1..nr-2, j = 1..nz-2
    ri = R[1:-1, 1:-1]
    a_rp = ep_rp[1:, 1:-1] * (ri + 0.5 * dr) / (ri * dr * dr)
    a_rm = ep_rp[:-1, 1:-1] * (ri - 0.5 * dr) / (ri * dr * dr)
    a_zp = ep_zp[1:-1, 1:] / (dz * dz)
    a_zm = ep_zp[1:-1, :-1] / (dz * dz)
    a_c = a_rp + a_rm + a_zp + a_zm

    # Axis r=0 (i=0, j=1..nz-2): cylindrical Gauss law -> 4*ep_rp[0]/dr^2
    ax_rp = 4.0 * ep_rp[0, 1:-1] / (dr * dr)
    ax_zp = ep_zp[0, 1:] / (dz * dz)
    ax_zm = ep_zp[0, :-1] / (dz * dz)
    ax_c = ax_rp + ax_zp + ax_zm

    # Red-black masks including r=0 axis (safe omega = 1.65 for discontinuous eps_r)
    ii, jj = np.meshgrid(np.arange(1, nr - 1), np.arange(1, nz - 1), indexing="ij")
    red = ((ii + jj) % 2 == 0) & (~fixed[1:-1, 1:-1])
    blk = ((ii + jj) % 2 == 1) & (~fixed[1:-1, 1:-1])
    jj_ax = np.arange(1, nz - 1)
    ax_red = (jj_ax % 2 == 0) & (~fixed[0, 1:-1])
    ax_blk = (jj_ax % 2 == 1) & (~fixed[0, 1:-1])

    omega = 1.65
    for it in range(3000):
        # Red pass (axis + interior)
        v_ax = (ax_rp * V[1, 1:-1] + ax_zp * V[0, 2:] + ax_zm * V[0, :-2]) / ax_c
        V[0, 1:-1] = np.where(ax_red, V[0, 1:-1] + omega * (v_ax - V[0, 1:-1]), V[0, 1:-1])
        vn = (a_rp * V[2:, 1:-1] + a_rm * V[:-2, 1:-1] + a_zp * V[1:-1, 2:] + a_zm * V[1:-1, :-2]) / a_c
        V[1:-1, 1:-1] = np.where(red, V[1:-1, 1:-1] + omega * (vn - V[1:-1, 1:-1]), V[1:-1, 1:-1])
        # Black pass (axis + interior)
        v_ax = (ax_rp * V[1, 1:-1] + ax_zp * V[0, 2:] + ax_zm * V[0, :-2]) / ax_c
        V[0, 1:-1] = np.where(ax_blk, V[0, 1:-1] + omega * (v_ax - V[0, 1:-1]), V[0, 1:-1])
        vn = (a_rp * V[2:, 1:-1] + a_rm * V[:-2, 1:-1] + a_zp * V[1:-1, 2:] + a_zm * V[1:-1, :-2]) / a_c
        V[1:-1, 1:-1] = np.where(blk, V[1:-1, 1:-1] + omega * (vn - V[1:-1, 1:-1]), V[1:-1, 1:-1])
    assert np.isfinite(V).all() and V.max() <= V_hv * 1.001 and V.min() >= -1.0, "SOR diverged"

    # Compute electric field |E| [V/m]
    Er = -np.gradient(V, dr, axis=0)
    Ez = -np.gradient(V, dz, axis=1)
    Emag = np.hypot(Er, Ez)

    # Mask out interior of conductors for peak E-field check
    air_mask = (~in_tube) & (~fixed)
    pot_mask = in_tube & (~fixed)

    e_air_max_kv_mm = float(Emag[air_mask].max() / 1e6)
    e_pot_max_kv_mm = float(Emag[pot_mask].max() / 1e6)

    # Extract approximate stray capacitance to ground per stage via Gauss flux
    # through cylindrical shell at r = 13 mm (just outside PEEK tube) per stage slice
    r_shell_idx = 13  # r = 13 mm (in air, eps_r = 1)
    r_shell = r[r_shell_idx]
    cg_stages_pF = []
    for i, zs, v_node, _ in stage_masks:
        j_lo = int(round((zs - 7e-3 - z0) / dz))
        j_hi = int(round((zs + 7e-3 - z0) / dz))
        q_i = float(np.sum(EPS0 * Er[r_shell_idx, j_lo:j_hi] * (2 * math.pi * r_shell * dz)))
        cg_stages_pF.append(q_i / v_node * 1e12 if v_node > 0 else 0.0)

    # Corona ring stray capacitance (flux in z = -30..18 mm at r = 16 mm + z = 5 mm cap)
    j_ring_hi = int(round((18e-3 - z0) / dz))
    q_ring = float(np.sum(EPS0 * Er[16, :j_ring_hi] * (2 * math.pi * r[16] * dz)))
    c_ring_pF = q_ring / V_hv * 1e12

    return dict(
        V_hv_kV=V_hv / 1e3,
        V_hipot_kV=V_hipot / 1e3,
        max_E_air_kV_mm_at_15kV=round(e_air_max_kv_mm, 3),
        max_E_air_kV_mm_at_hipot=round(e_air_max_kv_mm * V_hipot / V_hv, 3),
        max_E_potting_kV_mm_at_15kV=round(e_pot_max_kv_mm, 3),
        max_E_potting_kV_mm_at_hipot=round(e_pot_max_kv_mm * V_hipot / V_hv, 3),
        air_breakdown_kV_mm=3.0,
        silicone_breakdown_kV_mm=18.0,
        extracted_Cg_per_stage_pF=[round(x, 4) for x in cg_stages_pF],
        extracted_Cg_mean_pF=round(float(np.mean(cg_stages_pF)), 4),
        extracted_Cring_pF=round(c_ring_pF, 3),
    ), (r, z, V, Emag)


def thermal_and_derating():
    """DC thermal rise + safe voltage-vs-frequency derating curve (DC to 100 MHz)."""
    R1 = 120e6
    C1 = 2.75e-12
    Cring = 2.0e-12
    Rtip = 300.0
    P_rtip_max = 1.5     # 3x 1W 2512 derated 50%
    Rd_tot = 120.0       # 12x 10 ohm
    P_rd_max = 1.5       # 12x 0.25W derated 50%
    tan_d = 1e-3         # C0G dielectric loss tangent
    P_cap_max = 1.0      # conservative thermal limit for 12 potted 1812 caps
    V_dc_max = 15e3      # DC/peak working rating

    # DC dissipation at 15 kV
    P_dc = V_dc_max ** 2 / R1  # 1.875 W
    # Cylindrical thermal model of potted PEEK tube (OD 24 mm, L = 180 mm, natural convection h ~ 10 W/m^2K)
    area_ext = math.pi * 24e-3 * 180e-3  # 0.01357 m^2
    Rth_conv = 1.0 / (10.0 * area_ext)   # ~7.37 K/W
    # Radial conduction through silicone potting (k ~ 0.8 W/mK) + PEEK wall (2 mm, k ~ 0.25 W/mK)
    Rth_pot = math.log(10.0 / 5.0) / (2 * math.pi * 0.8 * 0.168)
    Rth_peek = math.log(12.0 / 10.0) / (2 * math.pi * 0.25 * 0.168)
    Rth_tot = Rth_conv + Rth_pot + Rth_peek
    dT_dc = P_dc * Rth_tot

    freqs = np.logspace(1, 8, 200)  # 10 Hz to 100 MHz
    v_lim_dc = np.full_like(freqs, V_dc_max / math.sqrt(2))  # RMS limit for 15 kV peak sine
    # Current through Rtip drives C_in = C1 + Cring
    w = 2 * math.pi * freqs
    I_rtip_max = math.sqrt(P_rtip_max / Rtip)
    Z_in = np.hypot(Rtip, 1.0 / (w * (C1 + Cring)))
    v_lim_rtip = I_rtip_max * Z_in

    # Current through Rd_tot drives C1
    I_rd_max = math.sqrt(P_rd_max / Rd_tot)
    Z_c1 = np.hypot(Rd_tot, 1.0 / (w * C1))
    v_lim_rd = I_rd_max * Z_c1

    # Dielectric loss in C1: P = w * C1 * V^2 * tan_d
    v_lim_cap = np.sqrt(P_cap_max / (w * C1 * tan_d))

    v_rms_safe = np.minimum.reduce([v_lim_dc, v_lim_rtip, v_lim_rd, v_lim_cap])
    v_pk_safe = np.minimum(V_dc_max, v_rms_safe * math.sqrt(2))

    # Key frequency checkpoints
    pts = {}
    for fq in (1e3, 10e3, 100e3, 1e6, 10e6, 50e6, 100e6):
        idx = int(np.argmin(np.abs(freqs - fq)))
        pts[f"{fq/1e6:g}MHz" if fq >= 1e6 else f"{fq/1e3:g}kHz"] = dict(
            V_rms_V=round(float(v_rms_safe[idx]), 1),
            V_pk_V=round(float(v_pk_safe[idx]), 1),
        )

    return dict(
        P_dc_at_15kV_W=round(P_dc, 3),
        P_per_resistor_W=round(P_dc / 12, 4),
        Rth_total_K_per_W=round(Rth_tot, 2),
        dT_steady_DC_15kV_C=round(dT_dc, 1),
        T_internal_at_25C_amb_C=round(25.0 + dT_dc, 1),
        derating_table=pts,
    ), (freqs, v_rms_safe, v_pk_safe)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    em, (r, z, V, Emag) = solve_electrostatic()
    th, (freqs, v_rms, v_pk) = thermal_and_derating()
    summary = dict(electrostatic=em, thermal=th)
    (OUT / "field_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))

    # Plot 1: 2D potential & |E| heatmap
    fig, ax = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True)
    im0 = ax[0].imshow(V / 1e3, origin="lower", aspect="auto",
                       extent=[z[0]*1e3, z[-1]*1e3, r[0]*1e3, r[-1]*1e3], cmap="inferno")
    ax[0].set_ylim(0, 45); ax[0].set_ylabel("r [mm]"); ax[0].set_title("Electrostatic Potential V [kV] @ 15 kV DC")
    fig.colorbar(im0, ax=ax[0], label="kV")

    im1 = ax[1].imshow(Emag / 1e6, origin="lower", aspect="auto",
                       extent=[z[0]*1e3, z[-1]*1e3, r[0]*1e3, r[-1]*1e3], cmap="viridis", vmin=0, vmax=2.5)
    ax[1].set_ylim(0, 45); ax[1].set_xlabel("z [mm]"); ax[1].set_ylabel("r [mm]")
    ax[1].set_title("Electric Field |E| [kV/mm] @ 15 kV DC (air breakdown ~3 kV/mm)")
    fig.colorbar(im1, ax=ax[1], label="kV/mm")
    fig.tight_layout()
    fig.savefig(OUT / "field_map.png", dpi=110)

    # Plot 2: Voltage derating vs frequency
    fig2, ax2 = plt.subplots(figsize=(8, 4.5))
    ax2.loglog(freqs, v_rms, label="Max Continuous Sine V_rms [V]")
    ax2.loglog(freqs, v_pk, "--", label="Max Continuous Sine V_peak [V]")
    ax2.axhline(15e3, color="r", lw=0.7, ls=":", label="15 kV DC/Pulse Working Limit")
    ax2.set_xlabel("Frequency [Hz]"); ax2.set_ylabel("Safe Voltage [V]")
    ax2.set_title("HV Probe Voltage-vs-Frequency Derating (Continuous CW)")
    ax2.grid(True, which="both", alpha=0.3); ax2.legend()
    fig2.tight_layout()
    fig2.savefig(OUT / "derating_curve.png", dpi=110)


if __name__ == "__main__":
    main()
