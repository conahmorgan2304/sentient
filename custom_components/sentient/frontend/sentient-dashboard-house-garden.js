/* "Furnish this garden": the standard pieces in one tap, each put where such a thing usually goes. */

/* in the order they are wanted, so a small garden gets the first few and no bins in the middle of it */
const SET = [["flowerplanter", "front"], ["shrub", "edge"], ["gardenbench", "far"], ["picnictable", "near"], ["shrub", "edge"], ["gardentree", "corner"], ["barbecue", "near"], ["raisedplanter", "edge"],
  ["flowerplanter", "edge"], ["shrub", "edge"], ["sunlounger", "far"], ["sunlounger", "beside"], ["shrub", "edge"], ["wheeliebin", "side"]];
const DOORS = 1, GAP = .35;   // metres kept clear of the house, where its doors are, and between pieces

const apart = (a, b) => Math.hypot(Math.max(a[0] - b[2], b[0] - a[2], 0), Math.max(a[1] - b[3], b[1] - a[3], 0));

/* fits(piece, across, deep) is the editor's own check: the spot it may stand on, or null */
export function gardenPieces(room, house, sizes, fits, most = SET.length) {
  const [a, b, c, d] = room.r, set = [], step = Math.max(.25, Math.max(c - a, d - b) / 60);
  const wanted = Math.min(most, SET.length, Math.max(3, Math.round((c - a) * (d - b) / 4)));
  for (const [kind, like] of SET) {
    if (set.length >= wanted) break;
    const [, w, h] = sizes[kind], spots = [];
    for (let x = .08 + w / 2; x <= c - a - .08 - w / 2 + 1e-9; x += step) for (let z = .08 + h / 2; z <= d - b - .08 - h / 2 + 1e-9; z += step) {
      const r = [a + x - w / 2, b + z - h / 2, a + x + w / 2, b + z + h / 2];
      const indoors = Math.min(20, ...house.map((q) => apart(r, q.r)));
      if (indoors < DOORS || set.some((q) => apart(r, q.r) < GAP)) continue;
      const edge = Math.min(r[0] - a, r[1] - b, c - r[2], d - r[3]);
      const alike = set.filter((q) => q.kind === kind), nearest = Math.min(6, ...alike.map((q) => apart(r, q.r)));
      const score = like === "near" ? -indoors - edge * .2 : like === "far" ? indoors - edge : like === "corner" ? indoors - edge * 3
        : like === "front" ? -edge * 4 - indoors : like === "side" ? -edge * 4 - indoors * .3
        : like === "beside" ? -(alike.length ? nearest : 0) * 3 + indoors * .2 : -edge * 4 + nearest;
      spots.push([score, x, z]);
    }
    spots.sort((p, q) => q[0] - p[0]);
    for (const [, x, z] of spots) {
      const piece = {id:Symbol(), kind, f:room.f, r:[a + x - w / 2, b + z - h / 2, a + x + w / 2, b + z + h / 2]};
      const r = fits(piece, x, z, set);
      if (r) { set.push({...piece, r}); break; }
    }
  }
  return set.map(({id, ...piece}) => piece);
}
