// @eda-invoke pcb
// PulseLab Rev A only. Read-only unless the caller supplies the freshly previewed
// project and PCB UUIDs AND explicitly chooses apply. Coordinates and widths are mil.
const cfg = globalThis.__PULSELAB__ || {};
if (!['preview', 'apply'].includes(cfg.action ?? 'preview')) throw new Error('Use preview or apply');
const active = await requirePcb(cfg);
const expected = {"C1": ["C54119025", 705, 515, 0], "C2": ["C57112", 760, 380, 0], "C3": ["C14663", 420, 396.5, 270], "C4": ["C4747972", 255, 415, 180], "J1": ["C49257", 80, 320, 270], "R1": ["C25804", 515, 590, 0], "R2": ["C23231", 570, 515, 0], "R3": ["C21190", 555, 100, 180], "U1": ["C6986", 560, 320, 0]};
const pinNets = {"V3V3": ["J1-1", "U1-4", "U1-8", "R1-1", "C3-1", "C4-1"], "GND": ["J1-2", "U1-1", "C1-2", "C2-2", "C3-2", "C4-2"], "TIME": ["U1-2", "U1-6", "R2-2", "C1-1"], "DIS": ["U1-7", "R1-2", "R2-1"], "CV": ["U1-5", "C2-1"], "DRV": ["U1-3", "R3-1"], "FOUT": ["J1-3", "R3-2"]};
const paths = [
  ["V3V3",16,"J1-1",[168,508],[296.4,508],[320.4,484],"C4-1"],
  ["V3V3",16,"C4-1",[329.5,424.1],"C3-1",[482.6,424.1],"U1-8"],
  ["V3V3",12,"U1-8",[485.3,426.8],"R1-1"],
  ["V3V3",10,"U1-4",[635,268],[620,283],[574,283],[560,269],[560,168],[550,158],[520,158],[510,168],[510,269],[485,294],"U1-8"],
  ["TIME",10,"U1-2",[535,292],[585,342],"U1-6",[585,500.3],"R2-2","C1-1"],
  ["DIS",10,"U1-7",[535,509.7],"R2-1",[540.3,585.6],"R1-2"],
  ["CV",10,"U1-5",[685.9,426.5],"C2-1"],
  ["DRV",10,"U1-3",[584.7,213.2],"R3-1"],
  ["FOUT",10,"R3-2",[200,100],"J1-3"],
  ["GND",16,"C4-2",[189.6,352]],
  ["GND",16,"C3-2",[420,325]],
  ["GND",16,"U1-1",[440,213.5]],
  ["GND",16,"C1-2",[780,515]],
  ["GND",16,"C2-2",[833,380]],
];
const labels = {"J1":[55,112],"C1":[680,560],"C2":[735,426],"C3":[394,472],"C4":[250,279],"R1":[489,636],"R2":[609,570],"R3":[629,87],"U1":[380,263]};
const marks = [[44,495,"3V3",39],[148,286,"GND",36],[148,204,"OUT",36],[730,177,"PULSE",58],[730,118,"988 Hz",40],[730,65,"REV A",36]];
const near = (a, b) => Number.isFinite(a) && Math.abs(a - b) < 0.001;
const bound = [0,0,'L',0,700,1000,700,1000,0,0,0];
const outline = await eda.pcb_PrimitivePolyline.getAll(undefined, 11);
const stack = (await eda.pcb_Layer.getStackup()).layers.filter(l => l.kind === 'copper');
if (stack.length !== 2 || stack[0].layerId !== 1 || stack[1].layerId !== 2 ||
    outline.length !== 1 || JSON.stringify(outline[0].getState_Polygon().getSource()) !== JSON.stringify(bound))
  throw new Error('Expected the unmodified PulseLab 1000 × 700 mil two-layer outline');
const parts = await eda.pcb_PrimitiveComponent.getAll();
const count = async kind => (await eda['pcb_Primitive' + kind].getAll()).length;
if (parts.length !== 9 || await count('Line') || await count('Via') || await count('Pour') ||
    await count('String') || (await readRatlines()).length !== 18)
  throw new Error('Use a fresh, placed PulseLab copy before routing');
const attrs = (await eda.pcb_PrimitiveAttribute.getAll()).filter(a => a.getState_Key() === 'Designator');
if (attrs.length !== 9 || new Set(attrs.map(a => a.getState_Value())).size !== 9 ||
    attrs.some(a => !Object.hasOwn(labels, a.getState_Value()))) throw new Error('Review designators');
const endpoints = new Map();
for (const c of parts) {
  const ref = c.getState_Designator();
  const [lcsc,x,y,angle] = expected[ref] || [];
  if (!lcsc || c.getState_SupplierId() !== lcsc || c.getState_Layer() !== 1 ||
      !near(c.getState_X(), x) || !near(c.getState_Y(), y) ||
      !near((c.getState_Rotation() + 360) % 360, angle) || c.getState_PrimitiveLock() !== (ref === 'J1'))
    throw new Error('Placement, lock or device mismatch on ' + ref);
  for (const pad of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) {
    const key = ref + '-' + pad.getState_PadNumber(), net = pad.getState_Net();
    if (endpoints.has(key) || !pinNets[net]?.includes(key) || pad.getState_Layer() !== (ref === 'J1' ? 12 : 1))
      throw new Error('Verify pad ' + key);
    endpoints.set(key, { net, point: [pad.getState_X(), pad.getState_Y()] });
  }
}
const vias = [], segments = [], covered = new Set();
for (const [net,width,...points] of paths) {
  const p = points.map(key => {
    if (Array.isArray(key)) return key;
    const end = endpoints.get(key);
    if (!end || end.net !== net) throw new Error('Network mismatch ' + key);
    covered.add(key);
    return end.point;
  });
  if (net === 'GND') vias.push(p[p.length - 1]);
  for (let i = 1; i < p.length; i++) {
    const [x1,y1] = p[i-1], [x2,y2] = p[i];
    const dx = Math.abs(x1-x2), dy = Math.abs(y1-y2);
    if (![x1,x2,y1,y2].every(Number.isFinite) || Math.max(dx, dy) < 0.05 ||
        Math.min(dx,dy,Math.abs(dx-dy)) > 0.001)
      throw new Error('Check footprint and bend on ' + net);
    segments.push([net,1,x1,y1,x2,y2,width,true]);
  }
}
// J1.2 is plated through and connects directly to the bottom ground pour.
if (covered.size !== 24 || endpoints.size !== 25 || covered.has('J1-2') ||
    endpoints.get('J1-2')?.net !== 'GND' || vias.length !== 5) throw new Error('Verify pin coverage');
const preview = { projectId: active.parentProjectUuid, pcbUuid: active.uuid,
  segments: segments.length, vias: vias.length, pins: endpoints.size, netCount: Object.keys(pinNets).length };
if (cfg.action !== 'apply') return { ok: true, preview: true, ...preview };
if (cfg.projectId !== preview.projectId || cfg.pcbUuid !== preview.pcbUuid)
  throw new Error('Preview this project and verify both IDs first');
await requirePcb(cfg);
await pcbGroup('PulseLab Rev A', async () => {
  for (const segment of segments)
    if (!await eda.pcb_PrimitiveLine.create(...segment)) throw new Error('Missing trace on ' + segment[0]);
  for (const [x,y] of vias)
    if (!await eda.pcb_PrimitiveVia.create('GND',x,y,12,25)) throw new Error('Missing GND via');
  const poly = eda.pcb_MathPolygon.createPolygon([20,20,'L',20,680,980,680,980,20,20,20]);
  const pour = await eda.pcb_PrimitivePour.create('GND',2,poly,'solid',false,'GND_RETURN',1,8,false);
  if (!pour || !(await eda.pcb_PrimitivePour.rebuildAllCopperRegions())?.length)
    throw new Error('Missing ground fill');
  for (const a of attrs) {
    const [x,y] = labels[a.getState_Value()];
    if (!await eda.pcb_PrimitiveAttribute.modify(a.getState_PrimitiveId(), {
      x,y,rotation:0,alignMode:3,fontSize:38,lineWidth:6,keyVisible:false,valueVisible:true
    })) throw new Error('Check ' + a.getState_Value());
  }
  for (const [x,y,text,size] of marks)
    if (!await eda.pcb_PrimitiveString.create(3,x,y,text,'default',size,size>45?8:6,3,0,false,0,false,false))
      throw new Error('Missing text ' + text);
  await requirePcb(cfg);
});
if (!await eda.pcb_Document.save()) throw new Error('Save failed, inspect the working copy');
const drc = await eda.pcb_Drc.checkDetailed();
const ratlines = (await readRatlines()).length;
const ok = drc.state === 'passed' && drc.totalCount === 0 && drc.failedItems === 0 && ratlines === 0;
return { ok, ...preview, actualLines: await count('Line'), actualVias: await count('Via'), ratlines, drc,
  ...(ok ? {} : { error: 'Candidate failed. Inspect this copy and preserve the baseline.' }) };
