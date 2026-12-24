# HV Passive Probe 15 kV / ≥100 MHz – Specification (rev A, draft)

Status: **draft** – open questions answered by assumptions (marked *ASSUMED*).

| Parameter | Target | Notes |
|---|---|---|
| Attenuation | 1000:1 (default), 2000:1 (optional, DNP `Rx`+`Cx` populated) | 15 kV → 15 V / 7.5 V |
| Working voltage | 15 kV DC or peak, both polarities (*ASSUMED*) | |
| Hipot | 22.5 kV DC, 60 s | 1.5 × working |
| Bandwidth (-3 dB) | ≥ 100 MHz, design target 150 MHz | rise time ≤ 3.5 ns |
| Input resistance | ~100 MΩ | 150 µA @ 15 kV, 2.25 W DC dissipation |
| Input capacitance | ~5 pF | |
| DC accuracy | ±1 % after calibration | |
| Step overshoot | < 5 % | |
| Scope input | 1 MΩ ‖ 10–20 pF | 50 Ω input NOT supported |
| Output cable | 50 Ω coax, 1.2 m (*ASSUMED*), series-terminated at source | |
| Input leads | short HV lead (≥20 kV silicone wire) + ground lead ≤ 10 cm (*ASSUMED*) | |
| Output | BNC on compensation box | |
| PCB design / fab | EasyEDA Pro → JLCPCB (PCB + SMT where LCSC stock allows) | |
| Safety basis | IEC 61010-031 creepage/clearance principles, not certified | not for mains, no CAT rating |

## Architecture
Damped, RC-compensated, distributed divider (N series stages R‖(C+Rd)), low arm
R2‖C2 + trimmer in an aluminium compensation box, 50 Ω series termination into
coax, 1 MΩ scope input. See `../sim/spice/` for the model.
