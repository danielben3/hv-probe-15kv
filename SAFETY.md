# Safety, Liability & Experimental Status Notice

> **THIS IS AN EXPERIMENTAL, EDUCATIONAL REFERENCE DESIGN — NOT A CERTIFIED PRODUCT.**

## 1. Lethal High-Voltage Hazard
This repository describes a passive high-voltage divider probe **designed in simulation only** for experimental laboratory use up to a nominal target of `15 kV` DC/peak (`22.5 kV` target Hipot). **High voltage can cause severe injury, electrocution, fire, arc flash, or death.**

## 2. Explicit Prohibitions
Do **NOT** build, modify, or use this design for:
- **AC mains power**, utility distribution, or unisolated line-voltage measurements
- **Medical, clinical, or life-safety** applications
- **Commercial, consumer, or industrial** deployment requiring regulatory compliance
- **Any environment without proper high-voltage laboratory controls** (current-limited supply, isolation barrier, emergency shutoff, PPE)

## 3. No Certification & No Performance Guarantee
- This design has **no safety certification** of any kind (no `UL`, `CE`, `CSA`, `IEC 61010`, `CAT I / II / III / IV` rating).
- All bandwidth, rise-time, overshoot, field-strength, and thermal values in this repository are **simulation targets and modeling estimates only** (`ngspice` and 2D axisymmetric FEM). They are **not** guaranteed ratings and have **not yet been verified on a physical prototype**.
- Nothing in this repository constitutes engineering sign-off, professional advice, or assurance of safe operation.

## 4. Full Builder Responsibility & Assumption of Risk
By downloading, fabricating, assembling, modifying, or using any file from this repository, **you assume 100% of the risk and sole legal responsibility** for:
1. Verifying every schematic, PCB, Gerber, BOM, and mechanical file independently before fabrication.
2. Sourcing authentic, properly rated components (never substituting unrated parts in the HV divider chain).
3. Performing clean ultrasonic cleaning and **void-free vacuum silicone potting** before applying high voltage.
4. Conducting **Hipot / dielectric withstand testing** behind a protective barrier with a current-limited tester prior to energized use.
5. Operating the probe only with appropriate PPE, short grounded lead discipline, and qualified high-voltage supervision.

## 5. Recommended Physical Marking
Before energizing any prototype built from these files, permanently mark the probe body and/or PCB silkscreen with:
```text
DANGER: 15 kV — EXPERIMENTAL / UNCERTIFIED — LAB USE ONLY
```

## 6. No Warranty / Limitation of Liability
All files are provided **"AS IS"**, without warranty of any kind, express or implied, including but not limited to merchantability, fitness for a particular purpose, safety, accuracy, or non-infringement. In no event shall the authors or contributors be liable for any claim, injury, death, equipment damage, or other liability arising from the use of this repository.

---

<div dir="rtl" style="direction: rtl; text-align: right;">

### הודעת בטיחות והסרת אחריות (עברית)

- **תכנון ניסיוני בלבד:** זהו תכנון ייחוס (Reference Design) לימודי/ניסיוני בקוד פתוח המבוסס על **סימולציות בלבד** — הוא **אינו מוצר מסחרי, אינו מאושר בתקן כלשהו (`UL`/`CE`/`IEC 61010`/`CAT`) וטרם נמדד על אב-טיפוס פיזי**.
- **איסור שימוש:** אין להשתמש בפרוב למדידות **רשת חשמל (`AC Mains`)**, ציוד רפואי, בטיחות חיים או שימוש מסחרי/תעשייתי הדורש תקינה.
- **אחריות מלאה של הבונה:** כל אדם המזמין, מרכיב, יוצק או מפעיל את הפרוב נושא באחריות הבלעדית והמלאה לבדיקת הקבצים, בחירת רכיבים מקוריים ומדורגים, ביצוע פוטינג תקין בוואקום, בדיקת בידוד (`Hipot`) מאחורי מחיצה, ושימוש בציוד מגן אישי (`PPE`).
- **ללא אחריות (`AS IS`):** כל החומרים מסופקים כפי שהם (`AS IS`), ללא כל הבטחת ביצועים, דיוק או בטיחות, וללא חבות של היוצר או התורמים לכל נזק גוף, מוות או נזק לציוד.

</div>
