/**
 * sch_geometry_lib.js - Deterministic schematic construction geometry helpers for `lceda-pro`.
 *
 * Eliminates the 3 most common CLI schematic generation bugs BY CONSTRUCTION:
 *   1. `alignAnchor(val, parity)` -> Guarantees every pin lands on exact 10-grid (`0 NETOBJECTONGRID`).
 *   2. `buildSplitBus(axis, fixedCoord, branches)` -> Splits a straight bus at EVERY T-junction
 *      vertex and returns ONE unified `Array<Array<number>>` for `SCH_SourcePrimitiveWire.add`
 *      (`0 SHOWFLOATING` and crisp junction dots!).
 *   3. `buildHorizontalStaircase(pins, dirY, startOffset, pitchY, stubX)` -> Builds L-shaped
 *      fanouts for top/bottom IC pins with the HORIZONTAL segment FIRST so net labels render
 *      cleanly horizontal with zero 90-degree text overlap.
 *
 * Usage inside an `lceda-pro invoke` script (or tested directly under Node.js):
 *   Copy/prepend these pure helper functions into your schematic build script, or test via:
 *   `node -e "..."` (zero external dependencies).
 */
const snap10 = (v) => Math.round(Number(v) / 10) * 10;

const alignAnchor = (target, parity = 'even10') => {
  const base = snap10(target);
  if (parity === 'odd5') return base + 5;
  return base;
};

/**
 * Build a unified, T-junction-split orthogonal bus segment list for a single `SCH_SourcePrimitiveWire.add`.
 *
 * @param {'H'|'V'} axis - 'H' for horizontal main rail (fixed Y), 'V' for vertical main rail (fixed X)
 * @param {number} fixedCoord - The constant Y (if 'H') or X (if 'V') coordinate of the main bus (multiple of 10)
 * @param {Array<{pos:number, tap:number}>} branches - Each branch meets the main bus at `pos` and extends to `tap`
 * @returns {Array<Array<number>>} Unified `line` array `[[x1,y1,x2,y2], ...]`
 */
const buildSplitBus = (axis, fixedCoord, branches) => {
  const fixed = snap10(fixedCoord);
  const norm = branches
    .map((b) => ({ pos: snap10(b.pos), tap: snap10(b.tap) }))
    .sort((a, b) => a.pos - b.pos);

  const uniquePositions = Array.from(new Set(norm.map((b) => b.pos))).sort((a, b) => a - b);
  const segments = [];

  // Split main trunk between every consecutive unique T-junction vertex
  for (let i = 0; i + 1 < uniquePositions.length; i++) {
    const p1 = uniquePositions[i];
    const p2 = uniquePositions[i + 1];
    if (p1 === p2) continue;
    if (axis === 'H') segments.push([p1, fixed, p2, fixed]);
    else segments.push([fixed, p1, fixed, p2]);
  }

  // Add each perpendicular branch from trunk vertex to pin/flag tap
  for (const b of norm) {
    if (b.tap === fixed) continue;
    if (axis === 'H') segments.push([b.pos, fixed, b.pos, b.tap]);
    else segments.push([fixed, b.pos, b.tap, b.pos]);
  }

  return segments;
};

/**
 * Build L-shaped horizontal staircase fanouts for top/bottom pins of an IC so EasyEDA Pro
 * places net labels horizontally on the FIRST segment (never rotated 90 deg into adjacent pins).
 *
 * @param {Array<{x:number, y:number, net:string}>} pins - Ordered left-to-right (or center-out)
 * @param {1|-1} dirY - +1 to fan upward, -1 to fan downward
 * @param {number} startOffset - First Y step away from pin row (default 20)
 * @param {number} pitchY - Vertical spacing between adjacent staircases (default 20)
 * @param {number} dirX - +1 extend horizontal label stub right, -1 extend left
 * @param {number} stubLenX - Horizontal label segment length (default 70)
 * @returns {Array<{net:string, line:Array<Array<number>>}>}
 */
const buildHorizontalStaircase = (pins, dirY = 1, startOffset = 20, pitchY = 20, dirX = 1, stubLenX = 70) => {
  return pins.map((pin, idx) => {
    const px = snap10(pin.x);
    const py = snap10(pin.y);
    const yStair = snap10(py + dirY * (startOffset + idx * pitchY));
    const xEnd = snap10(px + dirX * stubLenX);
    // Horizontal segment FIRST so net label renders horizontally
    return {
      net: pin.net,
      line: [
        [xEnd, yStair, px, yStair],
        [px, yStair, px, py],
      ],
    };
  });
};

return {
  ok: true,
  helpers: ['snap10', 'alignAnchor', 'buildSplitBus', 'buildHorizontalStaircase'],
  snap10,
  alignAnchor,
  buildSplitBus,
  buildHorizontalStaircase,
};
