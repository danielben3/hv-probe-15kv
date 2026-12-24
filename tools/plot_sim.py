"""Plot AC + step response from sim/spice/out/<tag>_ac.txt / _tf.txt."""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

OUT = Path(__file__).resolve().parents[1] / "sim" / "spice" / "out"


def plot(tags, K=None, name="plot"):
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.8))
    for tag in tags:
        a = np.loadtxt(OUT / f"{tag}_ac.txt", skiprows=1)
        ref = a[np.argmin(abs(a[:, 0] - 10)), 1]
        ax[0].semilogx(a[:, 0], 20 * np.log10(a[:, 1] / ref), label=tag)
        t = np.loadtxt(OUT / f"{tag}_tf.txt", skiprows=1)
        k = 2000 if "2000" in tag else 1000
        ax[1].plot(t[:, 0] * 1e9, t[:, 1] * k, label=f"{tag} out x{k}")
        ax[1].plot(t[:, 0] * 1e9, t[:, 2] - t[:, 3], "--", lw=0.8, label=f"{tag} V(DUT)")
    ax[0].axhline(-3, color="r", lw=0.6); ax[0].set_xlim(1, 2e9); ax[0].set_ylim(-12, 6)
    ax[0].set_xlabel("f [Hz]"); ax[0].set_ylabel("gain rel. 10 Hz [dB]"); ax[0].grid(True, which="both", alpha=.3)
    ax[0].legend(fontsize=7)
    ax[1].set_xlabel("t [ns]"); ax[1].set_ylabel("normalized"); ax[1].grid(True, alpha=.3); ax[1].legend(fontsize=7)
    fig.tight_layout()
    f = OUT / f"{name}.png"
    fig.savefig(f, dpi=110)
    print(f)


if __name__ == "__main__":
    plot(sys.argv[2:], name=sys.argv[1])
