<div dir="rtl" style="direction: rtl; text-align: right;">

# פרוב מתח גבוה פסיבי `15 kV / ≥100 MHz` (`1000:1` + אופציית `2000:1`)

תיקייה זו מרכזת את כל קבצי התכנון, הסימולציות, המכניקה והייצור (`JLCPCB`) של הפרוב הפסיבי למתח גבוה עד `15 kV` (`22.5 kV` Hipot) ברוחב סרט `≥ 100 MHz`.

---

## מבנה התיקייה

| תיקייה | תוכן |
| :--- | :--- |
| `docs/` | מפרט טכני (`spec.md`) ותוכנית העבודה המאושרת (`implementation_plan.md`) |
| `hw/easyeda/hv-probe-15kv/` | פרויקט `EasyEDA Pro` המלא (`.eprj3`, סכמה `Schematic1`, PCB `PCB1`, פאנל `Panel1`) |
| `mfg/jlcpcb/` | חבילת ההזמנה המוכנה ל-`JLCPCB` (`hv-probe-15kv_gerber.zip`, `hv-probe-15kv_bom.csv`, `hv-probe-15kv_cpl.csv`) — **100% SMD Economic PCBA** |
| `mfg/` | טבלת `bom_draft.csv`, סקירת מוכנות לייצור (`manufacturing_review.md`), נהלי פוטינג (`potting_procedure.md`) ובדיקות (`test_procedure.md`) |
| `mfg/review_img/` | רינדורים ויזואליים מאומתים של שכבות ה-Gerber (`win0.png`–`win4.png`) |
| `mech/` | מודל מכני פרמטרי (`probe_enclosure.py`), קבצי `STEP`/`STL`/`SVG` ותמונות חתך של ההרכבה |
| `sim/spice/out/` | קבצי SPICE (`ngspice`), תוצאות AC/Transient, מונטה-קרלו ו-post-layout |
| `sim/fem/out/` | תוצאות סימולציית שדה אלקטרוסטטי (`field_map.png`), עקומת derating תרמית (`derating_curve.png`) ו-`field_summary.json` |
| `tools/` | סקריפטי אוטומציה לבניית הסכמה/PCB ב-`EasyEDA Pro`, חילוץ ואימות Gerbers, והרצת הסימולציות |

---

## קישורים מהירים לייצור (`JLCPCB`)

- `mfg/jlcpcb/hv-probe-15kv_gerber.zip` — 14 קבצי Gerber/Drill
- `mfg/jlcpcb/hv-probe-15kv_bom.csv` — 10 שורות SMD (4 `Basic` + 6 `Extended`)
- `mfg/jlcpcb/hv-probe-15kv_cpl.csv` — 47 השמות SMD נקיות (ללא רכיבי `DNP`/`THT`)
- `mfg/manufacturing_review.md` — דוח סקירת מוכנות לייצור (`✅ מוכן לייצור`)

</div>
