"""Stage 6: Post-Layout Re-Simulation using the real geometry-extracted
per-stage stray capacitances (Cg = 0.27 pF mean, Cring = 1.0 pF) from
sim/fem/out/field_summary.json, verifying both 1000:1 and 2000:1 modes."""
import json
from pathlib import Path

from tools.probe_sim import P, calibrate, run, OUT
from tools.plot_sim import plot

ROOT = Path(__file__).resolve().parents[1]
fem = json.loads((ROOT / "sim" / "fem" / "out" / "field_summary.json").read_text())
cg_mean = fem["electrostatic"]["extracted_Cg_mean_pF"] * 1e-12
cring = max(1.0e-12, fem["electrostatic"]["extracted_Cring_pF"] * 1e-12)

results = {}
for K in (1000, 2000):
    esl2 = 0.06e-9 if K == 2000 else 0.12e-9
    p = calibrate(P(K=K, Cg=cg_mean, Cring=cring, esl2=esl2, Rtip=300.0, Rd=10.0), iters=3)
    m = run(p, tag=f"post_layout_{K}", keep=True)
    results[f"{K}:1"] = dict(
        Cg_pF=round(cg_mean * 1e12, 4),
        Cring_pF=round(cring * 1e12, 3),
        C2_cal_pF=round(p.C2 * 1e12, 1),
        **m,
    )

(OUT / "post_layout_summary.json").write_text(json.dumps(results, indent=2))
print(json.dumps(results, indent=2))
plot(["post_layout_1000", "post_layout_2000"], name="post_layout")
