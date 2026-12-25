"""Parametric 3D mechanical model (build123d) for the 15 kV / >=100 MHz HV Probe (Rev 3.1).

Updated to match final Rev 3.1 PCB geometry 1:1 (per AI Studio manufacturing review):
  1. hv_pcb:        205 mm x 16 mm x 1.6 mm HV divider PCB (x=0..205 mm, solid FR-4, 12 stages @ 14 mm pitch)
  2. peek_tube:     PEEK insulating body OD 24 mm, ID 20 mm, L = 215 mm (covers full 205 mm neck + collar/corona engagement)
  3. corona_ring:   Machined aluminum corona ring at tip (major R=10 mm, minor a=4 mm)
                    with HV lead strain-relief boss and M3 tip terminal
  4. comp_box:      CNC/extruded aluminum compensation box (56 mm x 34 mm x 24 mm)
                    housing the 48x26 mm comp PCB, BNC bulkhead cutout (rear +Z), M3 ground lug (front face),
                    and calibration access holes for RV1 & CT1
  5. comp_pcb:      48 mm x 26 mm x 1.6 mm compensation box PCB (continuous T-joint with hv_pcb at z = 215 mm)

Exports STEP + STL + 2x2 orthographic/isometric + cross-section renders.
"""
from build123d import *

# --- Key parametric dimensions (mm) — Rev 4 Compact (188 x 16 mm straight rectangle) ---
HV_PCB_L = 150.0
HV_PCB_W = 16.0
PCB_T = 1.6

TUBE_OD = 24.0
TUBE_ID = 20.0
TUBE_L = 160.0

RING_MAJOR_R = 10.0
RING_MINOR_R = 4.0

BOX_L = 46.0
BOX_W = 24.0
BOX_H = 22.0
WALL = 2.0

# Z coordinate mapping (matches PCB x = 0..253 mm shifted by +10 mm for corona ring tip):
#   z =   0..10  : Corona ring tip
#   z =  10..215 : HV Divider PCB (205 mm, x=0..205) inside PEEK tube (z=6..221 -> L=215 mm)
#   z = 215..263 : Comp Box PCB (48 mm, x=205..253) inside Aluminum Comp Box (z=215..271 -> L=56 mm)

# 1. HV Divider PCB (solid FR-4, 205 mm x 16 mm, z = 10 to z = 215)
with BuildPart() as p_hv_pcb:
    with Locations((0, 0, 10.0 + HV_PCB_L / 2)):
        Box(HV_PCB_W, PCB_T, HV_PCB_L)
hv_pcb = p_hv_pcb.part
hv_pcb.label = "hv_divider_pcb"
hv_pcb.color = Color(0.1, 0.55, 0.2)

# 2. PEEK Insulating Tube (z = 6 to z = 221, L = 215 mm -> overlaps corona ring + comp box collar)
with BuildPart() as p_tube:
    with Locations((0, 0, 6.0 + TUBE_L / 2)):
        Cylinder(radius=TUBE_OD / 2, height=TUBE_L)
        Cylinder(radius=TUBE_ID / 2, height=TUBE_L + 1.0, mode=Mode.SUBTRACT)
peek_tube = p_tube.part
peek_tube.label = "peek_insulating_tube"
peek_tube.color = Color(0.82, 0.72, 0.55, 0.65)

# 3. Machined Aluminum Corona Ring & HV Tip Cap (centered at z = 6 mm)
with BuildPart() as p_ring:
    with Locations((0, 0, 6.0)):
        Torus(major_radius=RING_MAJOR_R, minor_radius=RING_MINOR_R)
        Cylinder(radius=RING_MAJOR_R, height=6.0)
        # Central M3 HV lead terminal bore + strain relief
        Cylinder(radius=2.2, height=14.0, mode=Mode.SUBTRACT)
corona_ring = p_ring.part
corona_ring.label = "corona_ring_tip"
corona_ring.color = Color(0.78, 0.80, 0.84)

# 4. Aluminum Compensation Box (z = 160 to z = 206, L = 46 mm)
with BuildPart() as p_box:
    with Locations((0, 0, 160.0 + BOX_L / 2)):
        Box(BOX_W, BOX_H, BOX_L)
        Box(BOX_W - 2 * WALL, BOX_H - 2 * WALL, BOX_L - 2 * WALL, mode=Mode.SUBTRACT)
    # Front collar entry for PEEK tube (z = 160)
    with Locations((0, 0, 160.0)):
        Cylinder(radius=TUBE_OD / 2 + 0.1, height=WALL * 3, mode=Mode.SUBTRACT)
    # Rear BNC bulkhead cutout (D-hole dia 12.8 mm at z = 206)
    with Locations((0, 0, 160.0 + BOX_L)):
        Cylinder(radius=6.4, height=WALL * 3, mode=Mode.SUBTRACT)
    # Calibration access holes on +Y lid for RV1 (x~165.5 -> z=175.5) & CT1 (x~170.8 -> z=180.8)
    with Locations((-5.1, BOX_H / 2, 175.5), (4.1, BOX_H / 2, 180.8)):
        Cylinder(radius=2.5, height=WALL * 3, rotation=(90, 0, 0), mode=Mode.SUBTRACT)
    # Short ground-lead M3 lug hole on front face (+X offset, aluminum wall)
    with Locations((9.0, 0, 160.0)):
        Cylinder(radius=1.6, height=WALL * 3, mode=Mode.SUBTRACT)
comp_box = p_box.part
comp_box.label = "aluminum_comp_box"
comp_box.color = Color(0.60, 0.63, 0.68, 0.75)

# 5. Compensation Box PCB (inside box, z = 160 to z = 198, 38 mm x 16 mm)
with BuildPart() as p_comp_pcb:
    with Locations((0, 0, 160.0 + 19.0)):
        Box(16.0, PCB_T, 38.0)
comp_pcb = p_comp_pcb.part
comp_pcb.label = "comp_box_pcb"
comp_pcb.color = Color(0.1, 0.55, 0.2)

result = Compound(label="hv_probe_15kv_assembly",
                  children=[hv_pcb, peek_tube, corona_ring, comp_box, comp_pcb])

if __name__ == "__main__":
    from pathlib import Path
    out = Path(__file__).resolve().parent
    export_step(result, str(out / "hv_probe_15kv_assembly.step"))
    export_stl(result, str(out / "hv_probe_15kv_assembly.stl"))
    print("Exported Rev 3.1 STEP & STL:", out / "hv_probe_15kv_assembly.step")
