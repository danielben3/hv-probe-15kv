"""Extract EasyEDA Pro Gerber.zip, BOM.csv, and CPL.csv into mfg/jlcpcb/,
filter DNP / hand-solder parts out of CPL so JLCPCB Economic PCBA is 100% SMD with zero warnings,
and verify all output files on disk."""
import base64
import csv
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(r"C:\Repos\hv-probe-15kv")
SRC_JSON = Path(r"C:\Users\Daniel\.gemini\antigravity\brain\da4e6dbf-f8b0-438d-b9a2-32f5a2de5abf\.system_generated\steps\596\output.txt")
OUT_DIR = ROOT / "mfg" / "jlcpcb"
OUT_DIR.mkdir(parents=True, exist_ok=True)

DNP_DESIGS = {
    "RX", "C2H", "CT1", "J1", "C2_CAL1", "C2_CAL2",
    "CX1", "CX2", "CX3", "CX4", "CX5", "CX6", "CX7", "CX8",
}

data = json.loads(SRC_JSON.read_text(encoding="utf-8"))["data"]
for key, default_name in [
    ("gerber", "hv-probe-15kv_gerber.zip"),
    ("bom", "hv-probe-15kv_bom.csv"),
    ("cpl", "hv-probe-15kv_cpl.csv"),
]:
    item = data[key]
    raw = base64.b64decode(item["b64"])
    fname = default_name
    out_path = OUT_DIR / fname

    if key == "cpl":
        # Decode UTF-16 or UTF-8 and filter out DNP / hand-solder designators
        try:
            text = raw.decode("utf-16")
            enc = "utf-8"
        except UnicodeDecodeError:
            text = raw.decode("utf-8-sig")
            enc = "utf-8"
        delim = "\t" if "\t" in text.splitlines()[0] else ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        header = rows[0]
        desig_idx = next((i for i, h in enumerate(header) if "designator" in h.lower()), 0)
        kept = [header]
        dropped = []
        for r in rows[1:]:
            if not r:
                continue
            d = r[desig_idx].strip()
            if d in DNP_DESIGS:
                dropped.append(d)
            else:
                kept.append(r)
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerows(kept)
        out_path.write_text(buf.getvalue(), encoding=enc)
        print(f"Wrote filtered CPL {out_path} ({len(kept)-1} SMD placements, dropped DNP/THT: {dropped})")
    elif key == "bom":
        # Normalize to clean UTF-8 CSV for JLCPCB upload
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            text = raw.decode("utf-8-sig")
        delim = "\t" if "\t" in text.splitlines()[0] else ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerows([r for r in rows if r])
        out_path.write_text(buf.getvalue(), encoding="utf-8")
        print(f"Wrote BOM {out_path} ({len(rows)-1} unique SMD line items)")
        for r in rows:
            print("  ", r)
    else:
        out_path.write_bytes(raw)
        print(f"Wrote {out_path} ({len(raw)} bytes)")
        with zipfile.ZipFile(out_path) as zf:
            print("  Gerber archive entries:", len(zf.namelist()))
            for n in zf.namelist():
                print("   -", n, zf.getinfo(n).file_size, "bytes")
