// Rev 4 Compact Deterministic 4-Layer PCB Layout (188 x 16 mm straight rectangle, -54% area!)
// Implements AI Studio Option A recommendations (empirically verified in FEM + ngspice):
//  - Straight rectangle 188 x 16 mm (y = -8..+8 mm), eliminating fragile L-step
//  - 4-layer JLCPCB JLC04161H-7628 (L1-L2 = 0.21 mm): Inner1/Inner2/Bottom GND ONLY under x=151..187 mm
//  - RTIP1..3 compressed to 8.5 mm pitch (x = 12.5, 21.0, 29.5 mm)
//  - 12 HV stages at 9.5 mm pitch (x = 38.0..142.5 mm, 114 mm stack) with RD1..RD12 rotated 90 deg vertical
//    -> R1-12 internal HV gap 4.85 mm & C1-12 internal HV gap 3.10 mm UNCHANGED!
//  - Compact comp box (x = 150..188 mm, 38 x 16 mm):
//    * 0603 C2/C2_CAL/CX bank at 1.6 mm pitch straddling y=0 LO bus with dual GND vias at y=+/-3.35 mm
//    * RV1 = Bourns 3224W SMD trimmer (assembled in PCBA!), RX = 0805 DNP, RTERM -> J1 50-ohm trace ~4.5 mm
//    * J1 (BNC) centered at y=0.0 mm, flange flush at x=188.0 mm

const MM = 39.37007874;
const m = v => Math.round(v * MM * 10) / 10;
const toMm = v => Math.round((v / MM) * 1000) / 1000;

await eda.dmt_EditorControl.openDocument('99bb8cd68533b5f8');
await new Promise(r => eda.sys_Timer.setTimeoutTimer('open_pcb_r4', 500, r));

try {
  if (typeof eda.pcb_Layer.setTheNumberOfCopperLayers === 'function') {
    await eda.pcb_Layer.setTheNumberOfCopperLayers(4);
  }
} catch (e) {}

await eda.pcb_Document.clearRouting();
for (const api of [eda.pcb_PrimitivePolyline, eda.pcb_PrimitivePour, eda.pcb_PrimitiveVia, eda.pcb_PrimitiveLine]) {
  try {
    const all = await api.getAll();
    if (all && all.length) await api.delete(all);
  } catch (e) {}
}
const prevPads = await eda.pcb_PrimitivePad.getAll();
const customPads = prevPads.filter(p => ['HV_IN', 'GND_LEAD'].includes(p.getState_PadNumber()));
if (customPads.length) await eda.pcb_PrimitivePad.delete(customPads);

// 1. Clean 188 x 16 mm Straight Rectangle Board Outline (layer 11)
const outlinePts = [
  m(0),   m(-8), 'L',
  m(188), m(-8),
  m(188), m(8),
  m(0),   m(8),
  m(0),   m(-8),
];
await eda.pcb_PrimitivePolyline.create('', 11, eda.pcb_MathPolygon.createPolygon(outlinePts), m(0.2), false);

// 2. Standalone HV_IN (x=4.5) & GND_LEAD (x=162.5, y=+5.8) through-hole pads
await eda.pcb_PrimitivePad.create(12, 'HV_IN',    m(4.5),   m(0.0), 0, ['ELLIPSE', m(3.8), m(3.8)], 'HV_IN', ['ROUND', m(1.8)], 0, 0, 0, true, 0);
await eda.pcb_PrimitivePad.create(12, 'GND_LEAD', m(162.5), m(5.8), 0, ['ELLIPSE', m(3.6), m(3.6)], 'GND',   ['ROUND', m(2.2)], 0, 0, 0, true, 0);

// 3. Place all components
const comps = await eda.pcb_PrimitiveComponent.getAll();
const byD = Object.fromEntries(comps.map(c => [c.getState_Designator(), c]));
async function mv(d, x_mm, y_mm, rot = 0) {
  const c = byD[d];
  if (!c) throw new Error('Missing component ' + d);
  c.setState_X(m(x_mm));
  c.setState_Y(m(y_mm));
  c.setState_Rotation(rot);
  await c.done();
}

// Tip damping 3x 100R 2W 2512 at 8.5 mm pitch
await mv('RTIP1', 12.5, 0.0, 0);
await mv('RTIP2', 21.0, 0.0, 0);
await mv('RTIP3', 29.5, 0.0, 0);

// 12 HV Divider stages at 9.5 mm pitch (x = 38.0 .. 142.5 mm, stack = 114 mm)
// RD1..RD12 rotated 90 deg vertical at (xc - 3.3, -3.8): top pad = N_{k-1}, bottom pad = M_k
for (let i = 0; i < 12; i++) {
  const xc = 38.0 + i * 9.5;
  await mv(`R${i + 1}`,  xc,       3.8, 0);
  await mv(`RD${i + 1}`, xc - 3.3, -3.8, 90);
  await mv(`C${i + 1}`,  xc + 1.0, -3.8, 0);
}

// Compensation Box (x = 150..188 mm, y = -8..+8 mm):
// Symmetric 0603 cap bank at 1.6 mm pitch straddling y=0 LO bus
const topCaps = [
  ['C2A', 152.5], ['C2B', 154.1], ['C2C', 155.7], ['C2D', 157.3],
  ['C2_CAL1', 158.9],
  ['CX1', 160.5], ['CX2', 162.1], ['CX3', 163.7], ['CX4', 165.3],
];
for (const [d, x] of topCaps) await mv(d, x, 1.65, 90);

const botCaps = [
  ['C2E', 152.5], ['C2F', 154.1], ['C2G', 155.7], ['C2H', 157.3],
  ['C2_CAL2', 158.9],
  ['CX5', 160.5], ['CX6', 162.1], ['CX7', 163.7], ['CX8', 165.3],
];
for (const [d, x] of botCaps) await mv(d, x, -1.65, 90);

// D1 (TVS) straddling top of LO bus at x=167.8
await mv('D1', 167.8, 1.9, 90);

// RX (120k 0805 DNP) in upper left comp zone
await mv('RX', 154.0, 5.8, 0);

// CT1 (TZB4 trimmer, DNP post-wash) in upper right comp zone (pin 1 stator LO down, pin 2 rotor GND up)
await mv('CT1', 170.8, 4.1, 90);

// DC arm in lower comp zone: R2A (0805) + R2B (0805) + RV1 (Bourns 3224W SMD, y=-5.1 -> >=0.7mm from y=-8 edge!)
await mv('R2A', 153.5, -5.6, 0);
await mv('R2B', 158.0, -5.6, 0);
await mv('RV1', 165.5, -5.1, 0);

// RTERM (49.9R 0603) on y=0 axis (x=174.5 -> well right of CT1 tap at 170.8!) feeding ~4.5 mm 50-ohm trace to J1
await mv('RTERM', 174.5, 0.0, 0);
await mv('J1',    182.0, 0.0, 90); // Flange flush at x=188.0 mm, shield pins at y=+/-4.0 mm

async function getPadsNear(d, radiusMm = 4.5) {
  const c = byD[d];
  const cx = toMm(c.getState_X()), cy = toMm(c.getState_Y());
  const all = await eda.pcb_PrimitivePad.getAll();
  return all
    .map(p => ({ p, x: toMm(p.getState_X()), y: toMm(p.getState_Y()), net: p.getState_Net ? p.getState_Net() : '', num: p.getState_PadNumber() }))
    .filter(q => Math.hypot(q.x - cx, q.y - cy) <= radiusMm && !['HV_IN', 'GND_LEAD'].includes(q.num));
}

async function orientH(d, leftNet, rightNet, rad = 4.2) {
  const ps = await getPadsNear(d, rad);
  const pL = ps.find(p => p.net === leftNet);
  const pR = ps.find(p => p.net === rightNet);
  if (pL && pR && pL.x > pR.x) {
    const c = byD[d];
    c.setState_Rotation((c.getState_Rotation() + 180) % 360);
    await c.done();
  }
}

async function orientV(d, topNet, botNet, rad = 2.5) {
  const ps = await getPadsNear(d, rad);
  const pT = ps.find(p => p.net === topNet);
  const pB = ps.find(p => p.net === botNet);
  if (pT && pB && pT.y < pB.y) {
    const c = byD[d];
    c.setState_Rotation((c.getState_Rotation() + 180) % 360);
    await c.done();
  }
}

await orientH('RTIP1', 'HV_IN', 'TIP1');
await orientH('RTIP2', 'TIP1',  'TIP2');
await orientH('RTIP3', 'TIP2',  'N0');
for (let i = 0; i < 12; i++) {
  const nL = `N${i}`;
  const nR = i === 11 ? 'LO' : `N${i + 1}`;
  const nM = `M${i + 1}`;
  await orientH(`R${i + 1}`,  nL, nR, 4.0);
  await orientV(`RD${i + 1}`, nL, nM, 2.2); // Top = N_{k-1}, Bottom = M_k!
  await orientH(`C${i + 1}`,  nM, nR, 3.2);
}
for (const [d] of topCaps) await orientV(d, 'GND', 'LO', 1.5);
for (const [d] of botCaps) await orientV(d, 'LO', 'GND', 1.5);
await orientV('D1',  'GND', 'LO', 2.0);
await orientV('CT1', 'GND', 'LO', 3.5);
await orientH('RX',  'LO', 'GND', 2.0);
await orientH('R2A', 'LO', 'R2_A', 2.0);
await orientH('R2B', 'R2_A', 'R2_MID', 2.0);
await orientH('RTERM', 'LO', 'BNC_SIG', 1.5);

// Re-fetch ALL pads after auto-orientation
const allPads = (await eda.pcb_PrimitivePad.getAll()).map(p => ({
  x: toMm(p.getState_X()),
  y: toMm(p.getState_Y()),
  net: p.getState_Net ? p.getState_Net() : '',
  num: p.getState_PadNumber(),
}));
const padsByNet = {};
for (const p of allPads) {
  if (!padsByNet[p.net]) padsByNet[p.net] = [];
  padsByNet[p.net].push(p);
}

async function trk(net, layer, wMm, pts) {
  for (let i = 0; i < pts.length - 1; i++) {
    const [x1, y1] = pts[i];
    const [x2, y2] = pts[i + 1];
    if (Math.hypot(x2 - x1, y2 - y1) < 0.01) continue;
    await eda.pcb_PrimitiveLine.create(net, layer, m(x1), m(y1), m(x2), m(y2), m(wMm), false);
  }
}
async function via(net, xMm, yMm, drillMm = 0.3, diaMm = 0.55) {
  await eda.pcb_PrimitiveVia.create(net, m(xMm), m(yMm), m(drillMm), m(diaMm));
}

// --- 4. DETERMINISTIC TOP-LAYER HV ROUTING (0 VIAS IN HV ZONE) ---
for (const net of ['HV_IN', 'TIP1', 'TIP2']) {
  const ps = [...padsByNet[net]].sort((a, b) => a.x - b.x);
  await trk(net, 1, 0.7, [[ps[0].x, ps[0].y], [ps[1].x, ps[1].y]]);
}

// N0: RTIP3 right -> splits up to R1 left and down to RD1 top
{
  const ps = padsByNet['N0'];
  const pTip = ps.find(p => Math.abs(p.y) < 1.0);
  const pR1  = ps.find(p => p.y > 2.0);
  const pRD1 = ps.find(p => p.y < -1.0);
  const xBus = 34.0;
  await trk('N0', 1, 0.5, [[pTip.x, pTip.y], [xBus, pTip.y]]);
  await trk('N0', 1, 0.5, [[xBus, 0.0], [xBus, pR1.y - 0.8], [xBus + 0.8, pR1.y], [pR1.x, pR1.y]]);
  await trk('N0', 1, 0.5, [[xBus, 0.0], [xBus, pRD1.y], [pRD1.x, pRD1.y]]);
}

// M1..M12: RD_k bottom -> C_k left (short L-link on bottom side of stage)
for (let i = 1; i <= 12; i++) {
  const ps = padsByNet[`M${i}`];
  const pRD = ps.find(p => p.y < -4.5);
  const pC  = ps.find(p => p.y > -4.5);
  await trk(`M${i}`, 1, 0.45, [[pRD.x, pRD.y], [pC.x, pRD.y], [pC.x, pC.y]]);
}

// N1..N11: R_k right -> R_{k+1} left, and vertical drop at xMid = 42.75 + (i-1)*9.5 to C_k right & RD_{k+1} top
for (let i = 1; i <= 11; i++) {
  const net = `N${i}`;
  const ps = padsByNet[net];
  const topPs = ps.filter(p => p.y > 1.0).sort((a, b) => a.x - b.x);
  const pC  = ps.find(p => p.y < -3.0);
  const pRD = ps.find(p => p.y >= -3.0 && p.y < 0.0);
  const xMid = (topPs[0].x + topPs[1].x) / 2.0;
  await trk(net, 1, 0.45, [[topPs[0].x, topPs[0].y], [topPs[1].x, topPs[1].y]]);
  await trk(net, 1, 0.45, [[xMid, topPs[0].y], [xMid, pRD.y], [pRD.x, pRD.y]]);
  await trk(net, 1, 0.45, [[pC.x, pC.y], [xMid, pC.y], [xMid, pRD.y]]);
}

// --- 5. COMPACT ULTRA-LOW-ESL COMPENSATION BOX ROUTING ---
{
  const ps = padsByNet['LO'];
  const pR12 = ps.find(p => p.x < 149 && p.y > 0);
  const pC12 = ps.find(p => p.x < 149 && p.y < 0);
  const xJoin = 149.2;
  await trk('LO', 1, 0.5, [[pR12.x, pR12.y], [xJoin - 0.8, pR12.y], [xJoin, pR12.y - 0.8], [xJoin, 0.0]]);
  await trk('LO', 1, 0.5, [[pC12.x, pC12.y], [xJoin - 0.8, pC12.y], [xJoin, pC12.y + 0.8], [xJoin, 0.0]]);

  // Wide central LO bus at y=0.0 from xJoin (149.2) to RTERM left pad (~173.7)
  const pRtermLo = ps.find(p => p.x > 172.5 && Math.abs(p.y) < 1.0);
  await trk('LO', 1, 1.3, [[xJoin, 0.0], [169.0, 0.0]]);
  await trk('LO', 1, 0.5, [[169.0, 0.0], [pRtermLo.x, pRtermLo.y]]);

  for (const p of ps) {
    if (p.x < 150 || p === pRtermLo) continue;
    if (Math.abs(p.y) <= 2.8) {
      await trk('LO', 1, 0.45, [[p.x, p.y], [p.x, 0.0]]);
    } else if (p.y > 4.0) {
      // RX LO pad -> route left of C2A via x=150.8 down to y=0
      await trk('LO', 1, 0.35, [[p.x, p.y], [150.8, p.y], [150.8, 0.0]]);
    } else if (p.y < -4.0) {
      // R2A LO pad -> route left of C2E via x=150.8 up to y=0
      await trk('LO', 1, 0.35, [[p.x, p.y], [150.8, p.y], [150.8, 0.0]]);
    }
  }
}

// R2_A & R2_MID
for (const net of ['R2_A', 'R2_MID']) {
  const ps = [...padsByNet[net]].sort((a, b) => a.x - b.x);
  await trk(net, 1, 0.35, [[ps[0].x, ps[0].y], [ps[1].x, ps[0].y], [ps[1].x, ps[1].y]]);
}

// BNC_SIG: ultra-short ~4.5 mm 50-ohm microstrip (0.35 mm over 0.21 mm Inner1 GND!)
{
  const ps = [...padsByNet['BNC_SIG']].sort((a, b) => a.x - b.x);
  await trk('BNC_SIG', 1, 0.35, [[ps[0].x, ps[0].y], [ps[1].x, ps[1].y]]);
}

// GND: low-ESL vias directly to Inner1 GND (0.21 mm deep!) for every SMD GND pad
for (const p of padsByNet['GND']) {
  // Top row caps (y ~ +2.35, x = 152..166): single-inline staggered/tight vias at y = +3.35
  if (p.y >= 1.8 && p.y <= 2.9 && p.x >= 151.5 && p.x <= 166.5) {
    await trk('GND', 1, 0.45, [[p.x, p.y], [p.x, 3.35]]);
    await via('GND', p.x, 3.35, 0.3, 0.55);
  }
  // Bottom row caps (y ~ -2.35, x = 152..166)
  else if (p.y <= -1.8 && p.y >= -2.9 && p.x >= 151.5 && p.x <= 166.5) {
    await trk('GND', 1, 0.45, [[p.x, p.y], [p.x, -3.35]]);
    await via('GND', p.x, -3.35, 0.3, 0.55);
  }
  // D1 GND pad (top ~ +3.0, x ~ 167.8)
  else if (p.x >= 167.0 && p.x <= 168.8 && p.y > 2.0) {
    await trk('GND', 1, 0.45, [[p.x, p.y], [p.x, 4.1]]);
    await via('GND', p.x, 4.1, 0.3, 0.55);
  }
  // CT1 rotor GND pad (top ~ +6.7, x ~ 170.8)
  else if (p.x >= 169.5 && p.x <= 172.5 && p.y > 5.0) {
    await trk('GND', 1, 0.5, [[p.x - 0.6, p.y], [p.x + 0.6, p.y]]);
    await via('GND', p.x - 0.8, p.y, 0.3, 0.55);
    await via('GND', p.x + 0.8, p.y, 0.3, 0.55);
  }
  // RX GND pad (x ~ 155, y ~ +5.8) & RV1 GND pads (x ~ 162..170, y < -3.5)
  else if ((p.x >= 153.0 && p.x <= 157.0 && p.y > 4.5) || (p.x >= 161.0 && p.x <= 170.0 && p.y < -3.5)) {
    const vy = p.y > 0 ? p.y + 0.9 : p.y - 0.9;
    const clampedY = Math.max(-6.9, Math.min(6.9, vy));
    await trk('GND', 1, 0.4, [[p.x, p.y], [p.x, clampedY]]);
    await via('GND', p.x, clampedY, 0.3, 0.55);
  }
}

// 6. Solid 4-layer GND planes ONLY under Comp Box (x=150.5..187.2, y=-7.5..+7.5)
const gndPoly = eda.pcb_MathPolygon.createPolygon([
  m(150.5), m(-7.5), 'L',
  m(187.2), m(-7.5),
  m(187.2), m(7.5),
  m(150.5), m(7.5),
  m(150.5), m(-7.5),
]);
for (const [layerId, name] of [[15, 'GND_INNER1'], [16, 'GND_INNER2'], [2, 'GND_BOT']]) {
  try {
    const pour = await eda.pcb_PrimitivePour.create('GND', layerId, gndPoly, 'solid', false, name, 1, m(0.25), false);
    await pour.rebuildCopperRegion();
  } catch (e) {}
}

await eda.pcb_Document.save();
const drc = await eda.pcb_Drc.check(true, false, true);
const drcPass = await eda.pcb_Drc.check(true, false, false);
const ratlines = await eda.pcb_Document.getRatlines(1, 50);
const sum = Array.isArray(drc) ? drc.map(cat => ({
  cat: cat.name,
  subs: (cat.list || []).map(s => ({ sub: s.name, count: (s.list || []).length, first: s.list?.[0]?.obj1?.suffix + ' vs ' + s.list?.[0]?.obj2?.suffix }))
})) : drc;

return { status: 'ok', drcPass, ratlineTotal: ratlines?.total ?? ratlines, sum };
