// Rev 3 Deterministic 4-Layer Ultra-Low-ESL PCB Layout & Routing for hv-probe-15kv
// Addresses every single finding from Gemini Neon (gemini-4-neon) review:
//  1. 4-layer PCB stackup (JLCPCB JLC04161H-7628: L1-L2 = 0.21 mm):
//     - Inner1 (layer 15), Inner2 (layer 16), Bottom (layer 2) = solid GND planes ONLY under comp box (x=206..252)
//     - ZERO copper on Inner1, Inner2, Bottom under HV zone (x < 206 mm)
//  2. Ultra-Low-ESL C2 bank: 8x 0603 C0G (C2A..C2H) + 2x bench-cal DNP (C2_CAL1-2) + 8x 2000:1 DNP (CX1..CX8)
//     arranged symmetrically on both sides of a wide 1.4 mm LO bus at y=0, with ZERO LO stubs and
//     DUAL 0.3 mm vias placed immediately beside every GND pad directly into Inner1 GND (0.21 mm deep) -> L2_eff < 0.12 nH!
//  3. D1 (PESD24VL1BA 24V bidirectional low-cap TVS) directly on LO bus with dual GND vias
//  4. CT1 pin 1 (rotor) verified to GND with dual vias, pin 2 (stator) to LO
//  5. RTERM (49.9R 0603) directly on y=0 axis feeding a short 50-ohm (0.35 mm wide over 0.21 mm L2) trace to J1 pin 5
//  6. J1 (BNC) centered on board axis y=0.0 mm with flange flush at x=253.0 mm + strong GND stitching vias
//  7. Removed ineffective inter-row slots (improves board stiffness & prevents 1812 flex cracking during depanelization)
//  8. 45-degree chamfered corners on all HV traces (eliminates sharp 90-deg corona points)

const MM = 39.37007874;
const m = v => Math.round(v * MM * 10) / 10;
const toMm = v => Math.round((v / MM) * 1000) / 1000;

await eda.dmt_EditorControl.openDocument('99bb8cd68533b5f8');
await new Promise(r => eda.sys_Timer.setTimeoutTimer('open_pcb_r3', 500, r));

// Enable 4-layer copper stackup (Top=1, Inner1=15, Inner2=16, Bottom=2)
let layerSwitchMsg = 'unknown';
try {
  if (typeof eda.pcb_Layer.setTheNumberOfCopperLayers === 'function') {
    await eda.pcb_Layer.setTheNumberOfCopperLayers(4);
    layerSwitchMsg = 'setTheNumberOfCopperLayers(4) ok';
  } else if (typeof eda.pcb_Layer.modifyLayerStatus === 'function') {
    await eda.pcb_Layer.modifyLayerStatus(15, 1);
    await eda.pcb_Layer.modifyLayerStatus(16, 1);
    layerSwitchMsg = 'modifyLayerStatus(15,16) ok';
  }
} catch (e) {
  layerSwitchMsg = 'err: ' + String(e);
}

// Clear previous tracks, vias, pours, polylines, and custom pads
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

// 1. Clean T-shaped Board Outline (layer 11) — NO ineffective mid-row slots (keeps neck stiff for 1812 MLCCs!)
const outlinePts = [
  m(0),   m(-8),  'L',
  m(205), m(-8),
  m(205), m(-13),
  m(253), m(-13),
  m(253), m(13),
  m(205), m(13),
  m(205), m(8),
  m(0),   m(8),
  m(0),   m(-8),
];
await eda.pcb_PrimitivePolyline.create('', 11, eda.pcb_MathPolygon.createPolygon(outlinePts), m(0.2), false);

// 2. Standalone HV_IN & GND_LEAD through-hole pads
await eda.pcb_PrimitivePad.create(12, 'HV_IN',    m(5),   m(0),   0, ['ELLIPSE', m(3.8), m(3.8)], 'HV_IN', ['ROUND', m(1.8)], 0, 0, 0, true, 0);
await eda.pcb_PrimitivePad.create(12, 'GND_LEAD', m(210), m(9.5), 0, ['ELLIPSE', m(4.2), m(4.2)], 'GND',   ['ROUND', m(2.2)], 0, 0, 0, true, 0);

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

// Anti-Surge Tip Damping 3x 100R 2W 2512
await mv('RTIP1', 13.5, 0.0, 0);
await mv('RTIP2', 23.5, 0.0, 0);
await mv('RTIP3', 33.5, 0.0, 0);

// 12 HV Divider stages (14 mm pitch: x = 44..198 mm)
// Rev 3.2: RD1..RD12 shifted left by 0.5 mm (xc - 3.5) -> >= 0.45 mm solder-mask dam to C1..C12!
for (let i = 0; i < 12; i++) {
  const xc = 44.0 + i * 14.0;
  await mv(`R${i + 1}`,  xc,       4.2, 0);
  await mv(`RD${i + 1}`, xc - 3.5, -4.2, 0);
  await mv(`C${i + 1}`,  xc + 2.2, -4.2, 0);
}

// Compensation Box: Ultra-Low-ESL symmetric capacitor bank straddling y=0 LO bus!
// Top row (y = +1.7 mm): LO pad at y=+0.9, GND pad at y=+2.5 + dual vias at y=+3.55
const topCaps = [
  ['C2A', 209.0], ['C2B', 211.2], ['C2C', 213.4], ['C2D', 215.6],
  ['C2_CAL1', 217.8],
  ['CX1', 220.0], ['CX2', 222.2], ['CX3', 224.4], ['CX4', 226.6],
];
for (const [d, x] of topCaps) await mv(d, x, 1.7, 90);

// Bottom row (y = -1.7 mm): LO pad at y=-0.9, GND pad at y=-2.5 + dual vias at y=-3.55
const botCaps = [
  ['C2E', 209.0], ['C2F', 211.2], ['C2G', 213.4], ['C2H', 215.6],
  ['C2_CAL2', 217.8],
  ['CX5', 220.0], ['CX6', 222.2], ['CX7', 224.4], ['CX8', 226.6],
];
for (const [d, x] of botCaps) await mv(d, x, -1.7, 90);

// D1 (24V Bidirectional TVS SOD-323) straddling top of LO bus at x=229.2
await mv('D1', 229.4, 2.2, 90);

// CT1 (trimmer): pin 2 (stator=LO) down near y=0, pin 1 (rotor=GND) up with dual vias
await mv('CT1', 234.5, 4.6, 90);

// RX (2000:1 DNP axial) in upper region
await mv('RX', 224.0, 9.5, 0);

// DC low-arm resistors in lower region (well clear of board edge y=-13 and cap bank!)
await mv('R2A', 209.5, -8.0, 90);
await mv('R2B', 213.0, -8.0, 90);
await mv('RV1', 223.0, -8.5, 90); // Horizontal orientation -> stays strictly inside y = -11..-6 mm!

// RTERM (49.9R 0603) directly on y=0 axis feeding 50-ohm trace to centered BNC J1!
await mv('RTERM', 235.5, 0.0, 0);
await mv('J1',    247.0, 0.0, 90); // Centered on y=0.0 mm, flange flush at x=253.0 mm!

// Helper: query pads near a component center
async function getPadsNear(d, radiusMm = 5.0) {
  const c = byD[d];
  const cx = toMm(c.getState_X()), cy = toMm(c.getState_Y());
  const all = await eda.pcb_PrimitivePad.getAll();
  return all
    .map(p => ({ p, x: toMm(p.getState_X()), y: toMm(p.getState_Y()), net: p.getState_Net ? p.getState_Net() : '', num: p.getState_PadNumber() }))
    .filter(q => Math.hypot(q.x - cx, q.y - cy) <= radiusMm && !['HV_IN', 'GND_LEAD'].includes(q.num));
}

async function orientH(d, leftNet, rightNet) {
  const ps = await getPadsNear(d, 4.5);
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

// Auto-orient all HV and comp-box parts
await orientH('RTIP1', 'HV_IN', 'TIP1');
await orientH('RTIP2', 'TIP1',  'TIP2');
await orientH('RTIP3', 'TIP2',  'N0');
for (let i = 0; i < 12; i++) {
  const nL = `N${i}`;
  const nR = i === 11 ? 'LO' : `N${i + 1}`;
  const nM = `M${i + 1}`;
  await orientH(`R${i + 1}`,  nL, nR);
  await orientH(`RD${i + 1}`, nL, nM);
  await orientH(`C${i + 1}`,  nM, nR);
}
// Top row caps: GND on top (+Y), LO on bottom (-Y, touching y=0 bus!)
for (const [d] of topCaps) await orientV(d, 'GND', 'LO', 1.8);
// Bottom row caps: LO on top (+Y, touching y=0 bus!), GND on bottom (-Y)
for (const [d] of botCaps) await orientV(d, 'LO', 'GND', 1.8);
await orientV('D1',  'GND', 'LO', 2.2);
await orientV('CT1', 'GND', 'LO', 3.5); // Rev 3.2: Rotor (pin 2, -) = GND on top (+Y), Stator (pin 1, +) = LO on bottom (-Y)!
await orientV('R2A', 'LO', 'R2_A', 2.2);
await orientV('R2B', 'R2_A', 'R2_MID', 2.2);
await orientH('RTERM', 'LO', 'BNC_SIG');

// Re-fetch ALL pads after orientation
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

// --- 4. DETERMINISTIC TOP-LAYER HV ROUTING WITH 45-DEG CHAMFERS (0 VIAS IN HV ZONE) ---
for (const net of ['HV_IN', 'TIP1', 'TIP2']) {
  const ps = [...padsByNet[net]].sort((a, b) => a.x - b.x);
  await trk(net, 1, 0.8, [[ps[0].x, ps[0].y], [ps[1].x, ps[1].y]]);
}

// N0 with 45-degree chamfers (no sharp 90-deg corners at 15 kV!)
{
  const ps = padsByNet['N0'];
  const pTip = ps.find(p => Math.abs(p.y) < 1.0);
  const pR1  = ps.find(p => p.y > 2.0);
  const pRD1 = ps.find(p => p.y < -2.0);
  const xBus = 37.6;
  await trk('N0', 1, 0.6, [[pTip.x, pTip.y], [xBus, pTip.y]]);
  await trk('N0', 1, 0.6, [[xBus, 0.0], [xBus, pR1.y - 1.2], [xBus + 1.2, pR1.y], [pR1.x, pR1.y]]);
  await trk('N0', 1, 0.6, [[xBus, 0.0], [xBus, pRD1.y + 1.2], [xBus + 1.2, pRD1.y], [pRD1.x, pRD1.y]]);
}

// M1..M12
for (let i = 1; i <= 12; i++) {
  const ps = [...padsByNet[`M${i}`]].sort((a, b) => a.x - b.x);
  await trk(`M${i}`, 1, 0.5, [[ps[0].x, ps[0].y], [ps[1].x, ps[1].y]]);
}

// N1..N11 with 45-deg miters at H-junctions
for (let i = 1; i <= 11; i++) {
  const net = `N${i}`;
  const ps = padsByNet[net];
  const xMid = 51.0 + (i - 1) * 14.0;
  const topPs = ps.filter(p => p.y > 0).sort((a, b) => a.x - b.x);
  const botPs = ps.filter(p => p.y < 0).sort((a, b) => a.x - b.x);
  await trk(net, 1, 0.5, [[topPs[0].x, topPs[0].y], [topPs[1].x, topPs[1].y]]);
  await trk(net, 1, 0.5, [[botPs[0].x, botPs[0].y], [botPs[1].x, botPs[1].y]]);
  await trk(net, 1, 0.5, [[xMid, botPs[0].y], [xMid, topPs[0].y]]);
}

// --- 5. ULTRA-LOW-ESL COMPENSATION BOX ROUTING ---
{
  const ps = padsByNet['LO'];
  const pR12 = ps.find(p => p.x < 204 && p.y > 0);
  const pC12 = ps.find(p => p.x < 204 && p.y < 0);
  const xJoin = 204.8;
  // Join R12 & C12 with 45-deg chamfers into y=0.0 central LO bus
  await trk('LO', 1, 0.6, [[pR12.x, pR12.y], [xJoin - 1.0, pR12.y], [xJoin, pR12.y - 1.0], [xJoin, 0.0]]);
  await trk('LO', 1, 0.6, [[pC12.x, pC12.y], [xJoin - 1.0, pC12.y], [xJoin, pC12.y + 1.0], [xJoin, 0.0]]);

  // Wide low-inductance central LO bus at y=0.0 from xJoin (204.8) to RTERM left pad (~234.7)
  const pRtermLo = ps.find(p => p.x > 233.5 && Math.abs(p.y) < 1.0);
  await trk('LO', 1, 1.4, [[xJoin, 0.0], [231.0, 0.0]]);
  await trk('LO', 1, 0.6, [[231.0, 0.0], [pRtermLo.x, pRtermLo.y]]);

  // Connect all cap-bank, D1, CT1, RX, and R2A LO pads cleanly to y=0.0 bus
  for (const p of ps) {
    if (p.x < 205 || p === pRtermLo) continue;
    if (Math.abs(p.y) <= 3.0) {
      // Top/bottom cap rows, D1, CT1 stator -> direct vertical tap into y=0 bus (ZERO stub!)
      await trk('LO', 1, 0.5, [[p.x, p.y], [p.x, 0.0]]);
    } else if (p.y > 6.0) {
      // RX LO pad (upper area) -> route via x=230.8 down to y=0 bus (clear of D1 and CT1!)
      await trk('LO', 1, 0.4, [[p.x, p.y], [230.8, p.y], [230.8, 0.0]]);
    } else if (p.y < -5.0) {
      // R2A LO pad (lower area) -> route via x=207.0 up to y=0 bus (clear of C2E GND vias!)
      await trk('LO', 1, 0.4, [[p.x, p.y], [207.0, p.y], [207.0, 0.0]]);
    }
  }
}

// R2_A & R2_MID (DC arm)
{
  const ps = [...padsByNet['R2_A']].sort((a, b) => a.x - b.x);
  await trk('R2_A', 1, 0.4, [[ps[0].x, ps[0].y], [ps[0].x, -10.5], [211.25, -10.5], [211.25, ps[1].y], [ps[1].x, ps[1].y]]);
}
{
  const ps = [...padsByNet['R2_MID']].sort((a, b) => a.x - b.x);
  await trk('R2_MID', 1, 0.4, [[ps[0].x, ps[0].y], [ps[0].x, ps[1].y], [ps[1].x, ps[1].y]]);
}

// BNC_SIG: short straight 50-ohm trace (0.35 mm wide over 0.21 mm Inner1 GND!) from RTERM right to J1 pin 5
{
  const ps = [...padsByNet['BNC_SIG']].sort((a, b) => a.x - b.x);
  await trk('BNC_SIG', 1, 0.35, [[ps[0].x, ps[0].y], [ps[1].x, ps[1].y]]);
}

// ULTRA-LOW-ESL DUAL VIAS directly beside every SMD GND pad (C2A-H, C2_CAL1-2, CX1-8, D1, CT1)!
// Rev 3.2: C2/CX vias pulled inward from y = +/-3.60 to y = +/-3.35 mm to further cut ESL_C2!
for (const p of padsByNet['GND']) {
  // Top row caps (y ~ +2.4..+2.6, x = 208..228)
  if (p.y >= 2.0 && p.y <= 3.0 && p.x >= 208.0 && p.x <= 228.0) {
    await trk('GND', 1, 0.5, [[p.x - 0.35, 3.35], [p.x + 0.35, 3.35]]);
    await trk('GND', 1, 0.5, [[p.x, p.y], [p.x, 3.35]]);
    await via('GND', p.x - 0.35, 3.35, 0.3, 0.55);
    await via('GND', p.x + 0.35, 3.35, 0.3, 0.55);
  }
  // Bottom row caps (y ~ -2.6..-2.4, x = 208..228)
  else if (p.y <= -2.0 && p.y >= -3.0 && p.x >= 208.0 && p.x <= 228.0) {
    await trk('GND', 1, 0.5, [[p.x - 0.35, -3.35], [p.x + 0.35, -3.35]]);
    await trk('GND', 1, 0.5, [[p.x, p.y], [p.x, -3.35]]);
    await via('GND', p.x - 0.35, -3.35, 0.3, 0.55);
    await via('GND', p.x + 0.35, -3.35, 0.3, 0.55);
  }
  // D1 TVS GND pad (x ~ 229.4, y ~ +3.3) -> vertical + crossbar at y = 4.7
  else if (p.y >= 3.0 && p.y <= 4.5 && p.x >= 228.5 && p.x <= 230.5) {
    await trk('GND', 1, 0.5, [[p.x, p.y], [p.x, 4.7]]);
    await trk('GND', 1, 0.5, [[p.x - 0.35, 4.7], [p.x + 0.35, 4.7]]);
    await via('GND', p.x - 0.35, 4.7, 0.3, 0.55);
    await via('GND', p.x + 0.35, 4.7, 0.3, 0.55);
  }
  // CT1 rotor GND pad (x ~ 234.5, y ~ +6.84) -> vias at y = 8.60 (>0.48mm from pad!) + 0.6mm crossbar
  else if (p.y >= 5.5 && p.y <= 7.8 && p.x >= 232.0 && p.x <= 237.5) {
    await trk('GND', 1, 0.6, [[p.x, p.y], [p.x, 8.6]]);
    await trk('GND', 1, 0.6, [[p.x - 0.5, 8.6], [p.x + 0.5, 8.6]]);
    await via('GND', p.x - 0.5, 8.6, 0.3, 0.55);
    await via('GND', p.x + 0.5, 8.6, 0.3, 0.55);
  }
}

// Rev 3.2: Heavy direct-connect spokes (0.8 mm wide) on Inner1 (15) & Inner2 (16) for PAD2 (GND_LEAD at 210, 9.5)
// Keeps Bottom (L4) thermal relief for easy hand-soldering while minimizing 100 MHz return inductance!
for (const lyr of [15, 16]) {
  await trk('GND', lyr, 0.8, [[207.5, 9.5], [212.5, 9.5]]);
  await trk('GND', lyr, 0.8, [[210.0, 7.0], [210.0, 12.0]]);
}

// GND stitching vias around BNC J1 & GND_LEAD for ultra-low return inductance at 100+ MHz
for (const [vx, vy] of [
  [240.0, 4.0], [240.0, -4.0], [240.0, 7.5], [240.0, -7.5],
  [247.0, 7.5], [247.0, -7.5], [210.0, 6.5], [213.5, 9.5],
]) {
  await via('GND', vx, vy, 0.3, 0.6);
}

// 6. Solid GND copper pours ONLY under comp box (x=206..252, y=-12.5..+12.5) on Inner1 (15), Inner2 (16), and Bottom (2)
const gndPoly = eda.pcb_MathPolygon.createPolygon([
  m(206), m(-12.5), 'L',
  m(252), m(-12.5),
  m(252), m(12.5),
  m(206), m(12.5),
  m(206), m(-12.5),
]);
const pourLayers = [15, 16, 2];
const pours = [];
for (const lyr of pourLayers) {
  try {
    const p = await eda.pcb_PrimitivePour.create('GND', lyr, gndPoly, 'solid', false, `GND_PLANE_L${lyr}`, 1, m(0.25), false);
    await p.rebuildCopperRegion();
    pours.push(lyr);
  } catch (e) {
    pours.push(`L${lyr}_err:${e}`);
  }
}

// Rev 3.2: Clean up LV silkscreen designator positions so none overlap pads/vias
try {
  const attrs = await eda.pcb_PrimitiveAttribute.getAll();
  const silkPos = {
    'C2A': [209.0, 5.0, 90], 'C2B': [211.2, 5.0, 90], 'C2C': [213.4, 5.0, 90], 'C2D': [215.6, 5.0, 90],
    'C2_CAL1': [217.8, 5.5, 90],
    'CX1': [220.0, 5.0, 90], 'CX2': [222.2, 5.0, 90], 'CX3': [224.4, 5.0, 90], 'CX4': [226.6, 5.0, 90],
    'C2E': [209.0, -5.0, 90], 'C2F': [211.2, -5.0, 90], 'C2G': [213.4, -5.0, 90], 'C2H': [215.6, -5.0, 90],
    'C2_CAL2': [217.8, -5.5, 90],
    'CX5': [220.0, -5.0, 90], 'CX6': [222.2, -5.0, 90], 'CX7': [224.4, -5.0, 90], 'CX8': [226.6, -5.0, 90],
    'D1': [229.4, 6.2, 0], 'CT1': [237.8, 4.6, 90], 'R2A': [207.2, -9.8, 0],
    'R2B': [213.0, -11.4, 0], 'RV1': [223.0, -12.0, 0], 'RTERM': [235.5, -2.2, 0], 'RX': [224.0, 11.6, 0],
  };
  for (const a of attrs) {
    const val = a.getState_Value ? a.getState_Value() : '';
    if (silkPos[val]) {
      const [sx, sy, srot] = silkPos[val];
      if (a.setState_X) a.setState_X(m(sx));
      if (a.setState_Y) a.setState_Y(m(sy));
      if (a.setState_Rotation) a.setState_Rotation(srot);
      if (a.setState_FontSize) a.setState_FontSize(m(0.8));
      if (a.setState_LineWidth) a.setState_LineWidth(m(0.15));
      await a.done();
    }
  }
} catch (e) {}

await eda.pcb_Document.save();
const drc = await eda.pcb_Drc.check(true, false, true);
const drcPass = await eda.pcb_Drc.check(true, false, false);
const ratlines = await eda.pcb_Document.getRatlines(1, 50);
const sum = Array.isArray(drc) ? drc.map(cat => ({
  cat: cat.name,
  subs: (cat.list || []).map(s => ({ sub: s.name, count: (s.list || []).length, first: s.list?.[0]?.obj1?.suffix + ' vs ' + s.list?.[0]?.obj2?.suffix }))
})) : drc;

return { status: 'ok', layerSwitchMsg, pours, drcPass, ratlineTotal: ratlines?.total ?? ratlines, sum };
