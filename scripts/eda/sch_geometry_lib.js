/**
 * sch_geometry_lib.js - Deterministic schematic construction geometry helpers for `lceda-pro`.
 *
 * Eliminates the 4 most common CLI schematic generation bugs BY CONSTRUCTION:
 *   1. `alignAnchor(val, parity)` -> Guarantees every pin lands on exact 10-grid (`0 NETOBJECTONGRID`).
 *   2. `buildSplitBus(axis, fixedCoord, branches)` -> Splits a straight bus at EVERY T-junction
 *      vertex and returns ONE unified `Array<Array<number>>` for `SCH_SourcePrimitiveWire.add`
 *      (`0 SHOWFLOATING` and crisp junction dots!).
 *   3. `buildOrthogonalWire(p1, p2, route, midCoord)` -> Builds 10-grid-aligned `HV`, `VH`,
 *      or 3-segment detour `HVH` / `VHV` orthogonal wires around component bodies.
 *   4. `buildHorizontalStaircase(pins, dirY, startOffset, pitchY, stubX)` -> Builds L-shaped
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
 * Build a 10-grid-aligned orthogonal wire segment list between two pins.
 * Supports: 'HV' (2-seg), 'VH' (2-seg), 'HVH' (3-seg detour via midX), 'VHV' (3-seg detour via midY).
 *
 * @param {{x:number, y:number}} p1
 * @param {{x:number, y:number}} p2
 * @param {'HV'|'VH'|'HVH'|'VHV'} route
 * @param {number|null} midCoord - Optional explicit midX (for HVH) or midY (for VHV)
 * @returns {Array<Array<number>>}
 */
const buildOrthogonalWire = (p1, p2, route = 'HV', midCoord = null) => {
  const x1 = snap10(p1.x);
  const y1 = snap10(p1.y);
  const x2 = snap10(p2.x);
  const y2 = snap10(p2.y);
  if (x1 === x2 && y1 === y2) return [];
  const mode = String(route || 'HV').toUpperCase();
  if (mode === 'HVH') {
    const mx = midCoord !== null && midCoord !== undefined ? snap10(midCoord) : snap10((x1 + x2) / 2);
    const out = [];
    if (x1 !== mx) out.push([x1, y1, mx, y1]);
    if (y1 !== y2) out.push([mx, y1, mx, y2]);
    if (mx !== x2) out.push([mx, y2, x2, y2]);
    return out;
  }
  if (mode === 'VHV') {
    const my = midCoord !== null && midCoord !== undefined ? snap10(midCoord) : snap10((y1 + y2) / 2);
    const out = [];
    if (y1 !== my) out.push([x1, y1, x1, my]);
    if (x1 !== x2) out.push([x1, my, x2, my]);
    if (my !== y2) out.push([x2, my, x2, y2]);
    return out;
  }
  if (x1 === x2 || y1 === y2) return [[x1, y1, x2, y2]];
  if (mode === 'VH') return [[x1, y1, x1, y2], [x1, y2, x2, y2]];
  return [[x1, y1, x2, y1], [x2, y1, x2, y2]];
};

/**
 * Split any orthogonal segments at interior T-junction vertices shared with other segments
 * of the same net so EasyEDA Pro renders crisp junction dots and zero `SHOWFLOATING`.
 *
 * @param {Array<Array<number>>} rawSegments
 * @returns {Array<Array<number>>}
 */
const splitTjunctionSegments = (rawSegments) => {
  const pts = [];
  for (const s of rawSegments || []) {
    pts.push([snap10(s[0]), snap10(s[1])], [snap10(s[2]), snap10(s[3])]);
  }
  const out = [];
  const seen = new Set();
  for (const s of rawSegments || []) {
    const x1 = snap10(s[0]);
    const y1 = snap10(s[1]);
    const x2 = snap10(s[2]);
    const y2 = snap10(s[3]);
    if (x1 === x2 && y1 === y2) continue;
    if (y1 === y2) {
      const lo = Math.min(x1, x2);
      const hi = Math.max(x1, x2);
      const splits = Array.from(new Set([lo, hi, ...pts.filter((p) => p[1] === y1 && p[0] > lo && p[0] < hi).map((p) => p[0])])).sort((a, b) => a - b);
      for (let i = 0; i + 1 < splits.length; i++) {
        const key = `H:${splits[i]},${y1},${splits[i + 1]},${y1}`;
        if (!seen.has(key)) {
          seen.add(key);
          out.push([splits[i], y1, splits[i + 1], y1]);
        }
      }
    } else if (x1 === x2) {
      const lo = Math.min(y1, y2);
      const hi = Math.max(y1, y2);
      const splits = Array.from(new Set([lo, hi, ...pts.filter((p) => p[0] === x1 && p[1] > lo && p[1] < hi).map((p) => p[1])])).sort((a, b) => a - b);
      for (let i = 0; i + 1 < splits.length; i++) {
        const key = `V:${x1},${splits[i]},${x1},${splits[i + 1]}`;
        if (!seen.has(key)) {
          seen.add(key);
          out.push([x1, splits[i], x1, splits[i + 1]]);
        }
      }
    } else {
      out.push([x1, y1, x2, y2]);
    }
  }
  return out;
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
  helpers: ['snap10', 'alignAnchor', 'buildOrthogonalWire', 'splitTjunctionSegments', 'buildSplitBus', 'buildHorizontalStaircase'],
  snap10,
  alignAnchor,
  buildOrthogonalWire,
  splitTjunctionSegments,
  buildSplitBus,
  buildHorizontalStaircase,
};
