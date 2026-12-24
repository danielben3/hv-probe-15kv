"""Parametric 3D mechanical model (build123d) for the 15 kV / >=100 MHz HV Probe.

Parts in assembly (all dimensions in mm):
  1. hv_pcb:        168 mm x 14 mm x 1.6 mm HV divider PCB (12 stages, 14 mm pitch)
  2. peek_tube:     PEEK insulating body OD 24 mm, ID 20 mm, L = 188 mm (potted with silicone)
  3. corona_ring:   Machined aluminum corona ring at tip (major R=10 mm, minor a=4 mm)
                    with HV lead strain-relief boss and M3 tip terminal
  4. comp_box:      CNC/extruded aluminum compensation box (55 mm x 32 mm x 22 mm)
                    housing the low-arm PCB, BNC bulkhead cutout, ground-lead lug,
                    and calibration access holes for RV1 & CT1
  5. comp_pcb:      48 mm x 26 mm x 1.6 mm compensation box PCB

Exports STEP + STL + 2x2 orthographic/isometric + cross-section renders.
"""
from build123d import *

# --- Key parametric dimensions (mm) ---
HV_PCB_L = 168.0
HV_PCB_W = 14.0
PCB_T = 1.6

TUBE_OD = 24.0
TUBE_ID = 20.0
TUBE_L = 188.0

RING_MAJOR_R = 10.0
RING_MINOR_R = 4.0

BOX_L = 56.0
BOX_W = 34.0
BOX_H = 24.0
WALL = 2.0

# 1. HV Divider PCB (along Z from z = 12 to z = 180)
with BuildPart() as p_hv_pcb:
    with Locations((0, 0, 12.0 + HV_PCB_L / 2)):
        Box(HV_PCB_W, PCB_T, HV_PCB_L)
    # 11 inter-stage isolation milled slots (2 mm x 10 mm)
    for i in range(1, 12):
        z_slot = 12.0 + i * 14.0
        with Locations((0, 0, z_slot)):
            Box(10.0, PCB_T + 1.0, 2.0, mode=Mode.SUBTRACT)
hv_pcb = p_hv_pcb.part
hv_pcb.label = "hv_divider_pcb"
hv_pcb.color = Color(0.1, 0.55, 0.2)

# 2. PEEK Insulating Tube (z = 10 to z = 198)
with BuildPart() as p_tube:
    with Locations((0, 0, 10.0 + TUBE_L / 2)):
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

# 4. Aluminum Compensation Box (z = 198 to z = 254)
with BuildPart() as p_box:
    with Locations((0, 0, 198.0 + BOX_L / 2)):
        Box(BOX_W, BOX_H, BOX_L)
        # Hollow interior
        Box(BOX_W - 2 * WALL, BOX_H - 2 * WALL, BOX_L - 2 * WALL, mode=Mode.SUBTRACT)
    # Front collar entry for PEEK tube (z = 198)
    with Locations((0, 0, 198.0)):
        Cylinder(radius=TUBE_OD / 2 + 0.1, height=WALL * 3, mode=Mode.SUBTRACT)
    # Rear BNC bulkhead cutout (D-hole dia 12.8 mm at z = 254)
    with Locations((0, 0, 198.0 + BOX_L)):
        Cylinder(radius=6.4, height=WALL * 3, mode=Mode.SUBTRACT)
    # Calibration access holes on +Y lid for RV1 & CT1
    with Locations((-6.0, BOX_H / 2, 218.0), (6.0, BOX_H / 2, 232.0)):
        Cylinder(radius=2.5, height=WALL * 3, rotation=(90, 0, 0), mode=Mode.SUBTRACT)
    # Short ground-lead M3 lug hole on front face (+X offset)
    with Locations((13.0, 0, 198.0)):
        Cylinder(radius=1.6, height=WALL * 3, mode=Mode.SUBTRACT)
comp_box = p_box.part
comp_box.label = "aluminum_comp_box"
comp_box.color = Color(0.60, 0.63, 0.68, 0.75)

# 5. Compensation Box PCB (inside box, z = 202 to z = 248)
with BuildPart() as p_comp_pcb:
    with Locations((0, -2.0, 202.0 + 23.0)):
        Box(26.0, PCB_T, 46.0)
comp_pcb = p_comp_pcb.part
comp_pcb.label = "comp_box_pcb"
comp_pcb.color = Color(0.1, 0.55, 0.2)

result = Compound(label="hv_probe_15kv_assembly",
                  children=[hv_pcb, peek_tube, corona_ring, comp_box, comp_pcb])
