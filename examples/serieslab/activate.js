// @eda-invoke schematic
// Internal to series-trial demo. The host owns the copy and selects its linked PCB first.
const expected=globalThis.__EXPECTED__;
if (!expected?.projectId || !expected.pcbUuid) throw Error('Provide the temporary teaching copy');
const project=await sch.project();
const board=await eda.dmt_Board.getAllBoardsInfo();
const pages=await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (project.friendlyName!=='SeriesLab' || project.uuid!==expected.projectId || board.length!==1 ||
    board[0].pcb?.uuid!==expected.pcbUuid || pages.length!==1 || pages[0].name!=='P1' ||
    !pages[0].parentSchematicUuid || pages[0].parentSchematicUuid!==board[0].schematic?.uuid)
  throw Error('Use a linked SeriesLab teaching board with one P1');
const ctx=await sch.target({projectId:expected.projectId,pageName:'P1'},false);
const page=await sch.open(ctx.page);
await sch.sync(page);
const {parts,flags}=await sch.items();
const wires=await eda.sch_PrimitiveWire.getAll();
if(parts.length || flags.length || !Array.isArray(wires) || wires.length)
  throw Error('Start with an empty P1 page');
await sch.sync(page);
return {ok:true,...page};
