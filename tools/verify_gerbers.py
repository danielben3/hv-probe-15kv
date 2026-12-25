"""Empirical Gerber verification & layer rendering for hv-probe-15kv.
Parses Gerber_TopLayer.GTL, Gerber_BottomLayer.GBL, Gerber_BoardOutlineLayer.GKO,
and Gerber_TopSilkscreenLayer.GTO from hv-probe-15kv_gerber.zip, checks:
  1. Connected copper islands on TopLayer (verifying NO stage shorts and NO open stage 12!)
  2. Minimum clearance between distinct copper islands in the HV zone (x = 0..205 mm)
  3. Silkscreen bounds in Y (checking RV1 / J1 overhang)
  4. Renders updated visual inspection plots to mfg/review_img/win0..win4.png
"""
import math
import re
import zipfile
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, Circle

ROOT = Path(r"C:\Repos\hv-probe-15kv")
ZIP_PATH = ROOT / "mfg" / "jlcpcb" / "hv-probe-15kv_gerber.zip"
IMG_DIR = ROOT / "mfg" / "review_img"
IMG_DIR.mkdir(parents=True, exist_ok=True)


def parse_gerber(text: str):
    """Minimal RS-274X parser supporting FS, MO, AD (C/R/O), D01/D02/D03, G36/G37."""
    unit_scale = 25.4  # default inch -> mm
    int_d, dec_d = 3, 4
    apertures = {}
    cur_ap = None
    cx, cy = 0.0, 0.0
    in_region = False
    region_pts = []

    lines = []      # (x1, y1, x2, y2, w)
    flashes = []    # (x, y, shape, w, h)
    regions = []    # list of [(x,y), ...]

    def parse_coord(s):
        val = int(s)
        return (val / (10 ** dec_d)) * unit_scale

    # Clean line breaks inside commands
    cmds = text.replace("\r", "").replace("\n", "").split("*")
    for raw in cmds:
        cmd = raw.strip()
        if not cmd:
            continue
        if cmd.startswith("%"):
            inner = cmd.strip("%")
            if inner.startswith("MOMM"):
                unit_scale = 1.0
            elif inner.startswith("MOIN"):
                unit_scale = 25.4
            elif inner.startswith("FS"):
                m = re.search(r"X(\d)(\d)", inner)
                if m:
                    int_d, dec_d = int(m.group(1)), int(m.group(2))
            elif inner.startswith("ADD"):
                m = re.match(r"ADD(\d+)([A-Za-z]+),([0-9.X]+)", inner)
                if m:
                    code = int(m.group(1))
                    shape = m.group(2)
                    nums = [float(v) * unit_scale for v in m.group(3).split("X")]
                    w = nums[0]
                    h = nums[1] if len(nums) > 1 else nums[0]
                    apertures[code] = (shape, w, h)
            continue

        if "G36" in cmd:
            in_region = True
            region_pts = []
            continue
        if "G37" in cmd:
            if len(region_pts) >= 3:
                regions.append(region_pts)
            in_region = False
            region_pts = []
            continue

        m_ap = re.match(r"^(?:G54)?D(\d+)$", cmd)
        if m_ap and int(m_ap.group(1)) >= 10:
            cur_ap = int(m_ap.group(1))
            continue

        mx = re.search(r"X([+-]?\d+)", cmd)
        my = re.search(r"Y([+-]?\d+)", cmd)
        md = re.search(r"D0([123])", cmd)
        nx = parse_coord(mx.group(1)) if mx else cx
        ny = parse_coord(my.group(1)) if my else cy
        dcode = int(md.group(1)) if md else None

        if dcode == 2:
            cx, cy = nx, ny
            if in_region:
                region_pts = [(cx, cy)]
        elif dcode == 1:
            if in_region:
                region_pts.append((nx, ny))
            else:
                w = apertures.get(cur_ap, ("C", 0.2, 0.2))[1]
                lines.append((cx, cy, nx, ny, w))
            cx, cy = nx, ny
        elif dcode == 3:
            cx, cy = nx, ny
            shape, w, h = apertures.get(cur_ap, ("C", 0.5, 0.5))
            flashes.append((cx, cy, shape, w, h))

    return lines, flashes, regions


with zipfile.ZipFile(ZIP_PATH) as zf:
    names = zf.namelist()
    def read_layer(substr):
        match = next(n for n in names if substr.lower() in n.lower())
        return parse_gerber(zf.read(match).decode("utf-8", errors="ignore"))

    top_l, top_f, top_r = read_layer(".gtl")
    bot_l, bot_f, bot_r = read_layer(".gbl")
    out_l, out_f, out_r = read_layer(".gko")
    slk_l, slk_f, slk_r = read_layer(".gto")

# Check silkscreen Y bounds
slk_ys = [y for x1, y1, x2, y2, _ in slk_l for y in (y1, y2)]
slk_xs = [x for x1, y1, x2, y2, _ in slk_l for x in (x1, x2)]
print(f"Top Silkscreen X range: {min(slk_xs):.2f} .. {max(slk_xs):.2f} mm")
print(f"Top Silkscreen Y range: {min(slk_ys):.2f} .. {max(slk_ys):.2f} mm (board Y is -13..+13 mm)")

# Check HV zone (x < 150 mm) Bottom copper: should ONLY have HV_IN pad at x=4.5!
bot_hv_lines = [l for l in bot_l if min(l[0], l[2]) < 150.0]
bot_hv_flashes = [f for f in bot_f if f[0] < 150.0]
print(f"HV zone (x<150) Bottom tracks: {len(bot_hv_lines)} (expected 0), Bottom flashes: {len(bot_hv_flashes)} (expected 1 = HV_IN)")

# Check Top copper connectivity & min clearance in HV zone using shapely if installed
try:
    from shapely.geometry import LineString, Point, box
    from shapely.ops import unary_union

    geoms = []
    for x1, y1, x2, y2, w in top_l:
        if max(x1, x2) <= 205.5:
            geoms.append(LineString([(x1, y1), (x2, y2)]).buffer(w / 2.0, cap_style=1))
    for x, y, sh, w, h in top_f:
        if x <= 205.5:
            if sh == "C":
                geoms.append(Point(x, y).buffer(w / 2.0))
            else:
                geoms.append(box(x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0))

    merged = unary_union(geoms)
    islands = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    print(f"HV zone Top copper distinct islands: {len(islands)} (expected: HV_IN + TIP1 + TIP2 + N0..N11 + M1..M12 + LO = 28)")

    # Compute min pairwise clearance between distinct HV islands
    min_d = 999.0
    min_pair = None
    for i in range(len(islands)):
        for j in range(i + 1, len(islands)):
            d = islands[i].distance(islands[j])
            if d < min_d:
                min_d = d
                min_pair = (islands[i].centroid.coords[0], islands[j].centroid.coords[0])
    print(f"Minimum clearance between ANY two distinct nets in HV zone: {min_d:.3f} mm at {min_pair}")
except ImportError:
    print("shapely not installed; skipping polygon clearance check")


def plot_window(x0, x1, fname, title):
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 6), sharex=True, sharey=True)
    for ax, cu_l, cu_f, cu_r, color, show_slk, sub in [
        (ax1, top_l, top_f, top_r, "#c64b4b", True,  f"top {title}"),
        (ax2, bot_l, bot_f, bot_r, "#4b6bc6", False, f"bot {title}"),
    ]:
        for pts in cu_r:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            ax.fill(xs, ys, color=color, alpha=0.75)
        for x1_, y1_, x2_, y2_, w in cu_l:
            ax.plot([x1_, x2_], [y1_, y2_], color=color, lw=max(w * 2.2, 1.0), solid_capstyle="round")
        for x, y, sh, w, h in cu_f:
            if sh == "C":
                ax.add_patch(Circle((x, y), w / 2.0, color=color, alpha=0.85))
            else:
                ax.add_patch(Rectangle((x - w / 2.0, y - h / 2.0), w, h, color=color, alpha=0.85))
        if show_slk:
            for x1_, y1_, x2_, y2_, w in slk_l:
                ax.plot([x1_, x2_], [y1_, y2_], color="#e5c84b", lw=0.8, alpha=0.85)
        for x1_, y1_, x2_, y2_, w in out_l:
            ax.plot([x1_, x2_], [y1_, y2_], color="black", lw=1.2)
        ax.set_xlim(x0, x1)
        ax.set_ylim(-14, 14)
        ax.set_aspect("equal")
        ax.grid(True, alpha=0.25)
        ax.set_title(sub)
    fig.tight_layout()
    fig.savefig(IMG_DIR / fname, dpi=150)
    plt.close(fig)


plot_window(0,   55,  "win0.png", "Rev4 x=0..55")
plot_window(50,  105, "win1.png", "Rev4 x=50..105")
plot_window(98,  152, "win2.png", "Rev4 x=98..152")
plot_window(145, 192, "win3.png", "Rev4 x=145..192 (Comp Box)")
plot_window(145, 195, "win4.png", "Rev4 Comp Box Zoom")
print("Rendered updated verification plots to", IMG_DIR)
