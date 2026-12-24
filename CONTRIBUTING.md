# Contributing to hv-probe-15kv

Thank you for helping improve this open-source 15 kV passive oscilloscope probe!

## How to Contribute
- **Issues:** Report stockouts of LCSC parts, mechanical fit issues, simulation findings, or bench test results (include scope bandwidth, pulse generator rise time, and grounding setup).
- **Pull Requests:**
  - Any schematic/PCB change must pass **Schematic DRC**, **PCB DRC (0 errors, 0 ratlines)**, and a fresh Gerber verification (`py tools/verify_gerbers.py`).
  - Document any LCSC part substitutions with voltage rating, package, and tolerance verification.
  - Do **not** reduce inter-stage clearances or remove isolation slots without updated electrostatic field analysis (`tools/field_thermal.py`).

## Safety Notice
Please include clear high-voltage test conditions and safety notes in any bench verification PR or issue.
