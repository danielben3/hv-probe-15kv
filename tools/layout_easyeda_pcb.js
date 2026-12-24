// Complete PCB layout, milled HV isolation slots, routing, GND pour (comp box only), and DRC
// Units in EasyEDA Pro PCB canvas: 1 mil = 0.0254 mm -> MM = 39.37007874 mil
const MM = 39.37007874;
const m = v => Math.round(v * MM * 10) / 10;

await eda.dmt_EditorControl.openDocument('99bb8cd68533b5f8');
await new Promise(r => eda.sys_Timer.setTimeoutTimer('open_pcb', 600, r));

// 1. Draw T-shaped Board Outline on layer 11 (BOARD_OUTLINE)
// HV neck: x = 0..180mm, y = -7..+7mm; Comp box: x = 180..228mm, y = -13..+13mm
const outlinePts = [
  m(0),   m(-7), 'L',
  m(180), m(-7),
  m(180), m(-13),
  m(228), m(-13),
  m(228), m(13),
  m(180), m(13),
  m(180), m(7),
  m(0),   m(7),
  m(0),   m(-7),
];
await eda.pcb_PrimitivePolyline.create('', 11, eda.pcb_MathPolygon.createPolygon(outlinePts), m(0.2), false);

// 2. Add 11 inter-stage milled isolation slots (1.6mm wide x 9.0mm tall) on BOARD_OUTLINE
// Stages centered at x = 44.5 + i*11 mm (i=0..11), slots at midpoints x = 50 + i*11 mm (i=0..10)
for (let i = 0; i < 11; i++) {
  const xs = 50.0 + i * 11.0;
  const hw = 0.8, hh = 4.5;
  const slot = [
    m(xs - hw), m(-hh), 'L',
    m(xs + hw), m(-hh),
    m(xs + hw), m(hh),
    m(xs - hw), m(hh),
    m(xs - hw), m(-hh),
  ];
  await eda.pcb_PrimitivePolyline.create('', 11, eda.pcb_MathPolygon.createPolygon(slot), m(0.2), false);
}

// 3. Add HV_IN solder pad (for short 20kV HV lead) & GND_LEAD lug pad (for short ground lead)
await eda.pcb_PrimitivePad.create(12, 'HV_IN', m(5), m(0), 0, ['ELLIPSE', m(3.8), m(3.8)], 'HV_IN', ['ROUND', m(1.8)], 0, 0, 0, true, 0);
await eda.pcb_PrimitivePad.create(12, 'GND_LEAD', m(185), m(9.5), 0, ['ELLIPSE', m(4.2), m(4.2)], 'GND', ['ROUND', m(2.2)], 0, 0, 0, true, 0);

// 4. Place all 53 components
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

// Tip damping resistors
await mv('RTIP1', 14.0, 0.0, 0);
await mv('RTIP2', 24.0, 0.0, 0);
await mv('RTIP3', 34.0, 0.0, 0);

// 12 HV Divider stages (linear, 11 mm pitch)
for (let i = 0; i < 12; i++) {
  const xc = 44.5 + i * 11.0;
  await mv(`R${i + 1}`,  xc,       3.3, 0);
  await mv(`RD${i + 1}`, xc - 2.6, -3.2, 0);
  await mv(`C${i + 1}`,  xc + 2.4, -3.2, 0);
}

// Compensation Box components (x = 180..228 mm, y = -13..+13 mm)
await mv('C2A',   186.0,  2.5, 90);
await mv('C2B',   189.0,  2.5, 90);
await mv('C2C',   192.0,  2.5, 90);
await mv('C2D',   195.0,  2.5, 90);
await mv('CT1',   201.5,  3.0, 0);

await mv('R2A',   186.0, -4.5, 90);
await mv('RV1',   195.0, -8.5, 0);

// Optional 2000:1 DNP parts (RX THT axial + CX1..CX4 low-ESL 0805 bank)
await mv('RX',    207.0,  9.5, 0);
await mv('CX1',   208.0,  2.5, 90);
await mv('CX2',   211.0,  2.5, 90);
await mv('CX3',   214.0,  2.5, 90);
await mv('CX4',   217.0,  2.5, 90);

// 50R series termination & right-angle BNC output
await mv('RTERM', 210.0, -4.5, 0);
await mv('J1',    221.0, -4.5, 0);

// 5. Bottom-layer GND copper pour ONLY under compensation box (x=181..227mm, NEVER under HV stack!)
const gndPoly = eda.pcb_MathPolygon.createPolygon(['R', m(181), m(-12.5), m(46), m(25), 0, 0]);
const pour = await eda.pcb_PrimitivePour.create('GND', 2, gndPoly, 'solid', false, 'GND_COMP_PLANE', 1, m(0.25), false);
await pour.rebuildCopperRegion();

// 6. Auto-route cleanly or route every net by connecting pads on each net
const pads = await eda.pcb_PrimitivePad.getAll();
const netPads = {};
for (const p of pads) {
  const n = p.getState_Net();
  if (!n) continue;
  (netPads[n] ||= []).push({ x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer() });
}

// Route each non-GND net via Minimum Spanning Tree of orthogonal Manhattan traces on Top layer (1)
let tracksCreated = 0;
for (const [net, pts] of Object.entries(netPads)) {
  if (net === 'GND' || pts.length < 2) continue;
  const w = (net.startsWith('N') || net.startsWith('M') || net.startsWith('TIP') || net === 'HV_IN') ? m(0.5) : m(0.35);
  // Sort left-to-right for linear daisy-chain without crossing slots
  const sorted = [...pts].sort((a, b) => a.x - b.x || a.y - b.y);
  for (let i = 0; i < sorted.length - 1; i++) {
    const a = sorted[i], b = sorted[i + 1];
    if (Math.abs(a.x - b.x) < 1 && Math.abs(a.y - b.y) < 1) continue;
    if (Math.abs(a.x - b.x) < 1 || Math.abs(a.y - b.y) < 1) {
      await eda.pcb_PrimitiveLine.create(net, 1, a.x, a.y, b.x, b.y, w, false);
      tracksCreated++;
    } else {
      await eda.pcb_PrimitiveLine.create(net, 1, a.x, a.y, b.x, a.y, w, false);
      await eda.pcb_PrimitiveLine.create(net, 1, b.x, a.y, b.x, b.y, w, false);
      tracksCreated += 2;
    }
  }
}

// Drop low-inductance GND vias right next to every SMD GND pad in the compensation box
let viasCreated = 0;
for (const p of (netPads['GND'] || [])) {
  if (p.layer === 1) { // Top SMD GND pad -> via to Bottom GND plane
    await eda.pcb_PrimitiveVia.create('GND', p.x, p.y, m(0.3), m(0.6), undefined, false);
    viasCreated++;
  }
}

await pour.rebuildCopperRegion();
await eda.pcb_Document.save();
const drc = await eda.pcb_Drc.check(true, false, true);
const ratlines = await eda.pcb_Document.getRatlines(1, 50);
return {
  status: 'ok',
  compsPlaced: comps.length,
  tracksCreated,
  viasCreated,
  ratlineCount: Array.isArray(ratlines) ? ratlines.length : ratlines,
  drcCategories: Array.isArray(drc) ? drc.length : drc,
  drcSummary: Array.isArray(drc) ? drc.slice(0, 6) : drc,
};
