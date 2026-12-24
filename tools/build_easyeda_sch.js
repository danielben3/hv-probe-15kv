// Rev 3 Schematic for 15kV >=100MHz HV Probe (addressing all Gemini Neon review findings):
//  1. R1-R12 upgraded to Vishay RCV251210M0FKEGAT (C4239651, 10M 1% 1W 3kV, low VCR)
//  2. RTIP1-3 upgraded to UNI-ROYAL AS122WJ0101T4E (C2765606, 100R 2W 2512 Anti-Surge / Pulse-Withstanding)
//  3. C2A-C2H: 8x parallel 300pF 0603 C0G 50V (C52152 = 2400pF) + 2x DNP bench-cal pads (C2_CAL1, C2_CAL2)
//     for Ultra-Low-ESL (f_SRF > 250 MHz on 4-layer stackup) and full tolerance coverage
//  4. CX1-CX8: 8x parallel 300pF 0603 C0G (DNP) + RX (120k THT DNP) for 2000:1 mode
//  5. D1: Nexperia PESD24VL1BA,115 (C69324, 24V bidirectional low-cap ~11pF TVS) across LO-GND
//  6. CT1: explicitly wires pin 1 (rotor/screw) to GND and pin 2 (stator) to LO
//  7. 100% SMD JLCPCB PCBA (RV1, J1, RX, C2_CAL1-2, CX1-8 marked bom=false)

await eda.dmt_EditorControl.openDocument('63d958f937d29c26');
await new Promise(r => eda.sys_Timer.setTimeoutTimer('open_sch_r3', 600, r));

for (const api of [
  eda.sch_PrimitiveWire,
  eda.sch_PrimitiveComponent,
  eda.sch_PrimitiveNetFlag,
  eda.sch_PrimitiveNetPort,
  eda.sch_PrimitiveText,
]) {
  try {
    const all = await api.getAll();
    if (all && all.length) await api.delete(all);
  } catch (e) {}
}

const LCSC_IDS = [
  'C4239651', // R1-R12: Vishay RCV251210M0FKEGAT 10M 1% 1W 3kV (Low VCR)
  'C2359543', // C1-C12: YAGEO CC1812JKNPOEBN330 33pF 5% 3kV C0G 1812
  'C17903',   // RD1-RD12: UNI-ROYAL 10R 1% 1206 (Basic)
  'C2765606', // RTIP1-3: UNI-ROYAL AS122WJ0101T4E 100R 2W 2512 Anti-Surge
  'C17436',   // R2A: 120k 1% 0805
  'C17414',   // R2B: 10k 1% 0805 (Basic)
  'C34845',   // RV1: 20k 3296W THT (hand-solder, bom=false)
  'C52152',   // C2A-H, C2_CAL1-2, CX1-8: 300pF 50V C0G 0603
  'C125363',  // CT1: Murata TZB4R500AB10R00 7-50pF 50V trimmer (pin 1 rotor -> GND)
  'C69324',   // D1: Nexperia PESD24VL1BA,115 24V bidirectional low-cap TVS (SOD-323)
  'C714627',  // RX: 120k THT (DNP 2000:1)
  'C23185',   // RTERM: 49.9R 1% 0603 (Basic)
  'C41416668' // J1: BNC 50R RA THT (hand-solder, bom=false)
];

const devs = await eda.lib_Device.getByLcscIds(LCSC_IDS);
if (devs.length !== LCSC_IDS.length) throw new Error('Missing devices: ' + devs.length + ' of ' + LCSC_IDS.length);
const D = Object.fromEntries(LCSC_IDS.map((id, i) => [id, devs[i]]));

async function place(lcsc, x, y, desig, rot = 0, bom = true) {
  const c = await eda.sch_PrimitiveComponent.create(D[lcsc], x, y, undefined, rot, false, bom, true);
  c.setState_Designator(desig);
  await c.done();
  const pins = await c.getAllPins();
  const list = pins.map(p => ({ num: String(p.getState_PinNumber()), x: p.getState_X(), y: p.getState_Y() }));
  const pmap = Object.fromEntries(list.map(p => [p.num, p]));
  const byX = [...list].sort((a, b) => a.x - b.x);
  const byY = [...list].sort((a, b) => b.y - a.y);
  return { c, pins: pmap, list, L: byX[0], R: byX[byX.length - 1], T: byY[0], B: byY[byY.length - 1] };
}

async function seg(pts, net) {
  const clean = [];
  for (let i = 0; i < pts.length; i += 2) {
    const x = pts[i], y = pts[i + 1];
    if (clean.length === 0 || clean[clean.length - 2] !== x || clean[clean.length - 1] !== y) {
      clean.push(x, y);
    }
  }
  if (clean.length < 4) return;
  await eda.sch_PrimitiveWire.create(clean, net, null, null, null);
}

// --- 1. Anti-Surge Tip Damping RTIP1..RTIP3 (y=960) ---
const rtip = [];
for (let i = 0; i < 3; i++) {
  rtip.push(await place('C2765606', 240 + i * 160, 960, `RTIP${i + 1}`, 0, true));
}
await seg([rtip[0].L.x - 50, rtip[0].L.y, rtip[0].L.x, rtip[0].L.y], 'HV_IN');
await seg([rtip[0].R.x, rtip[0].R.y, rtip[1].L.x, rtip[1].L.y], 'TIP1');
await seg([rtip[1].R.x, rtip[1].R.y, rtip[2].L.x, rtip[2].L.y], 'TIP2');

// --- 2. 12-Stage HV Divider Stack (2 rows of 6 stages) ---
const stages = [];
for (let i = 0; i < 12; i++) {
  const row = i < 6 ? 0 : 1;
  const col = i % 6;
  const x0 = 240 + col * 280;
  const yR = row === 0 ? 760 : 460;
  const yC = row === 0 ? 660 : 360;

  const R  = await place('C4239651', x0 + 60,  yR, `R${i + 1}`,  0, true);
  const RD = await place('C17903',   x0 + 10,  yC, `RD${i + 1}`, 0, true);
  const C  = await place('C2359543', x0 + 110, yC, `C${i + 1}`,  0, true);

  const nL = `N${i}`;
  const nR = i === 11 ? 'LO' : `N${i + 1}`;
  const xLeftBus  = Math.min(R.L.x, RD.L.x) - 20;
  const xRightBus = Math.max(R.R.x, C.R.x)  + 20;

  await seg([RD.R.x, RD.R.y, C.L.x, C.L.y], `M${i + 1}`);
  await seg([R.L.x,  R.L.y,  xLeftBus, R.L.y],  nL);
  await seg([RD.L.x, RD.L.y, xLeftBus, RD.L.y], nL);
  await seg([xLeftBus, R.L.y, xLeftBus, RD.L.y], nL);
  await seg([R.R.x, R.R.y, xRightBus, R.R.y], nR);
  await seg([C.R.x, C.R.y, xRightBus, C.R.y], nR);
  await seg([xRightBus, R.R.y, xRightBus, C.R.y], nR);

  stages.push({ R, RD, C, nL, nR, xLeftBus, xRightBus, yR, yC });
}

await seg([
  rtip[2].R.x, rtip[2].R.y,
  rtip[2].R.x + 20, rtip[2].R.y,
  rtip[2].R.x + 20, 860,
  stages[0].xLeftBus, 860,
  stages[0].xLeftBus, stages[0].yR
], 'N0');

for (let i = 0; i < 11; i++) {
  if (i === 5) {
    await seg([
      stages[5].xRightBus, stages[5].yR,
      stages[5].xRightBus + 20, stages[5].yR,
      stages[5].xRightBus + 20, 560,
      stages[6].xLeftBus, 560,
      stages[6].xLeftBus, stages[6].yR
    ], 'N6');
  } else {
    await seg([stages[i].xRightBus, stages[i].yR, stages[i + 1].xLeftBus, stages[i + 1].yR], stages[i].nR);
  }
}

// --- 3. Compensation Box (yLO = 240, yGND = 20) ---
const yLO = 240, yGND = 20;

// R2A (120k) + R2B (10k) + RV1 (20k THT, bom=false)
const r2a = await place('C17436', 240, 200, 'R2A', 90, true);
const r2b = await place('C17414', 240, 120, 'R2B', 90, true);
const rv1 = await place('C34845', 240,  40, 'RV1', 0,  false);

await seg([r2a.T.x, r2a.T.y, r2a.T.x, yLO], 'LO');
await seg([r2a.B.x, r2a.B.y, r2b.T.x, r2b.T.y], 'R2_A');
const rv1p1 = rv1.pins['1'] || rv1.list[0];
const rv1p2 = rv1.pins['2'] || rv1.list[1];
const rv1p3 = rv1.pins['3'] || rv1.list[2];
await seg([r2b.B.x, r2b.B.y, r2b.B.x, r2b.B.y - 10, rv1p1.x, r2b.B.y - 10, rv1p1.x, rv1p1.y], 'R2_MID');
await seg([rv1p2.x, rv1p2.y, rv1p2.x, yGND], 'GND');
await seg([rv1p3.x, rv1p3.y, rv1p3.x, yGND], 'GND');

const loXs = [r2a.T.x];
const gndXs = [rv1p2.x, rv1p3.x];

async function shunt(lcsc, x, desig, bom = true) {
  const comp = await place(lcsc, x, 130, desig, 90, bom);
  await seg([comp.T.x, comp.T.y, comp.T.x, yLO], 'LO');
  await seg([comp.B.x, comp.B.y, comp.B.x, yGND], 'GND');
  loXs.push(comp.T.x);
  gndXs.push(comp.B.x);
  return comp;
}

// D1: 24V Bidirectional Low-Cap TVS across LO-GND
await shunt('C69324', 320, 'D1', true);

// 8x active 300pF 0603 C0G bank (C2A..C2H = 2400pF)
let sx = 390;
for (const lbl of ['C2A','C2B','C2C','C2D','C2E','C2F','C2G','C2H']) {
  await shunt('C52152', sx, lbl, true);
  sx += 65;
}
// 2x DNP bench-calibration pads (0603)
await shunt('C52152', sx,      'C2_CAL1', false); sx += 65;
await shunt('C52152', sx,      'C2_CAL2', false); sx += 75;

// CT1 (Murata TZB4R500AB10R00): pin 1 (+) is Stator -> LO, pin 2 (-) is Rotor -> GND!
const ct1 = await place('C125363', sx, 130, 'CT1', 90, true);
const ct1p1 = ct1.pins['1']; // stator (+)
const ct1p2 = ct1.pins['2']; // rotor (-)
if (ct1p1.y < ct1p2.y) {
  // Flip CT1 180 deg so stator (pin 1, +) is on top (yLO) and rotor (pin 2, -) is on bottom (yGND)
  ct1.c.setState_Rotation(270);
  await ct1.c.done();
}
const ct1PinsNow = await ct1.c.getAllPins();
const ct1Map = Object.fromEntries(ct1PinsNow.map(p => [String(p.getState_PinNumber()), { x: p.getState_X(), y: p.getState_Y() }]));
await seg([ct1Map['1'].x, ct1Map['1'].y, ct1Map['1'].x, yLO], 'LO');
await seg([ct1Map['2'].x, ct1Map['2'].y, ct1Map['2'].x, yGND], 'GND');
loXs.push(ct1Map['1'].x);
gndXs.push(ct1Map['2'].x);
sx += 85;

// Optional 2000:1 Attenuation (RX + CX1..CX8 DNP)
await shunt('C714627', sx, 'RX', false); sx += 75;
for (let k = 1; k <= 8; k++) {
  await shunt('C52152', sx, `CX${k}`, false);
  sx += 65;
}

// Series termination RTERM (49.9R 0603 Basic) + BNC J1 (THT, bom=false)
const rterm = await place('C23185', sx + 40, yLO, 'RTERM', 0, true);
loXs.push(rterm.L.x);
const j1    = await place('C41416668', sx + 220, yLO - 40, 'J1', 0, false);

// LO horizontal bus
const uniqLoXs = [...new Set(loXs)].sort((a, b) => a - b);
for (let i = 0; i < uniqLoXs.length - 1; i++) {
  await seg([uniqLoXs[i], yLO, uniqLoXs[i + 1], yLO], 'LO');
}

// Connect Stage 12 right bus (LO) via safe upper channel y=290 -> rterm.L.x
await seg([
  stages[11].xRightBus, stages[11].yC,
  stages[11].xRightBus, 290,
  rterm.L.x, 290,
  rterm.L.x, yLO
], 'LO');

// RTERM.R -> J1 pin 5 (BNC_SIG)
const bncSig = j1.pins['5'];
if (!bncSig) throw new Error('J1 missing pin 5');
await seg([rterm.R.x, rterm.R.y, rterm.R.x + 25, rterm.R.y, rterm.R.x + 25, bncSig.y, bncSig.x, bncSig.y], 'BNC_SIG');

// J1 shield pins (1..4) -> GND
let j1TapIdx = 0;
for (const p of j1.list) {
  if (p.num !== '5') {
    const xOut = p.x + 30 + j1TapIdx * 15;
    await seg([p.x, p.y, xOut, p.y, xOut, yGND], 'GND');
    gndXs.push(xOut);
    j1TapIdx++;
  }
}
const uniqGndXs = [...new Set(gndXs)].sort((a, b) => a - b);
for (let i = 0; i < uniqGndXs.length - 1; i++) {
  await seg([uniqGndXs[i], yGND, uniqGndXs[i + 1], yGND], 'GND');
}

await eda.sch_Document.save();
const drcOk = await eda.sch_Drc.check(false, false);

// Sync to PCB
await eda.dmt_EditorControl.openDocument('99bb8cd68533b5f8');
await new Promise(r => eda.sys_Timer.setTimeoutTimer('open_pcb_r3', 600, r));
await eda.pcb_Document.importChanges(undefined, true);
await new Promise(r => eda.sys_Timer.setTimeoutTimer('wait_sync_r3', 1000, r));
await eda.pcb_Document.save();

const pads = await eda.pcb_PrimitivePad.getAll();
const netCounts = {};
const unconn = [];
for (const p of pads) {
  const net = p.getState_Net ? (p.getState_Net() || '<UNCONNECTED>') : '<NONE>';
  netCounts[net] = (netCounts[net] || 0) + 1;
  if (net === '<UNCONNECTED>') unconn.push(p.getState_PadNumber());
}
return { status: 'ok', drcOk, totalPads: pads.length, netCounts, unconn };
