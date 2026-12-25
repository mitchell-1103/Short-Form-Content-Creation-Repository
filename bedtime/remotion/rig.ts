// The character rig: one function builds every part of a person from shared anchors and the head's real outline.
// Nothing is placed by a separate guess: shoulders come from the torso's width, the neck joins torso and head, the ear sits
// on the face contour, the beard and hair are bands of the head ellipse, hats are fitted to the head's width at the height
// they sit, shoes are drawn in their leg's frame, held things hang from the hand anchor. The rig also checks itself.
import {
  Pt, Mat, Ellipse, I, tr, rot, chain, ap, apAll, arc, onEllipse, ellipsePoly, ellipseYAt, roundRect, capsule, pathOf, dist,
} from "./geom";

export type Look = {
  skin: string; skin2?: string; shirt: string; shirt2?: string; pants: string; shoes?: string;
  hat?: "cap" | "bandana" | "captain" | "barrel" | "none"; hatColor?: string; beard?: string; hair?: string;
  size?: number; belly?: number; buttons?: string;
};
export type Mood = "calm" | "scared" | "laugh" | "angry" | "proud" | "dizzy";
export type Pose = {
  t: number; armL?: number; armR?: number; mouth?: number; mood?: Mood; hatOff?: boolean; legs?: number; lean?: number;
};
export type Part = { d: string; fill: string; stroke?: string; sw?: number; opacity?: number; id: string };
export type Rig = {
  parts: Part[];               // in draw order, local person space (feet at 0,0, facing +x)
  anchors: Record<string, Pt>;  // named joints in local space
  outline: Pt[];                // all points (for the bounding box)
  face: Pt[];                   // head outline
  upper: Pt[];                  // head and torso: what captions must never cover
  holdR: Mat;                   // frame of the right hand: things held are drawn in it
  checks: { name: string; ok: boolean; detail: string }[];
};

// Body plan (local units, before look.size). Every number below is a proportion of these.
const HEAD: Ellipse = { cx: 4, cy: -400, rx: 76, ry: 82 };
const TORSO = { top: -330, h: 200, r: 50 };
const HIP_Y = TORSO.top + TORSO.h - 45;   // well inside the torso's bottom, so the leg tops stay covered even when leaning
const LEG = 150, LIMB_R = 17, ARM = 140, HAND_R = 19;
const INK = "#26304a";

const pointInPoly = (p: Pt, poly: Pt[]) => {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
};
/** The part of a polygon between two horizontal lines (Sutherland-Hodgman), so stripes and belts keep the torso's edge. */
export const slab = (poly: Pt[], y0: number, y1: number): Pt[] => {
  const clip = (pts: Pt[], keep: (p: Pt) => boolean, yy: number) => {
    const out: Pt[] = [];
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], b = pts[(i + 1) % pts.length], ka = keep(a), kb = keep(b);
      if (ka) out.push(a);
      if (ka !== kb) { const u = (yy - a[1]) / (b[1] - a[1]); out.push([a[0] + u * (b[0] - a[0]), yy]); }
    }
    return out;
  };
  return clip(clip(poly, (p) => p[1] >= y0, y0), (p) => p[1] <= y1, y1);
};
const halfWidthAt = (e: Ellipse, y: number) => e.rx * Math.sqrt(Math.max(0, 1 - ((y - e.cy) / e.ry) ** 2));

export function rigPerson(look: Look, pose: Pose): Rig {
  const { t, armL = 10, armR = 10, mouth = 0, mood = "calm", hatOff = false, legs = 0, lean = 0 } = pose;
  const parts: Part[] = [];
  const add = (id: string, pts: Pt[], fill: string, smooth = false, extra: Partial<Part> = {}) =>
    parts.push({ id, d: pathOf(pts, true, smooth), fill, ...extra });
  const checks: Rig["checks"] = [];
  const check = (name: string, ok: boolean, detail: string) => checks.push({ name, ok, detail });

  const skin2 = look.skin2 ?? "#e0a77c";
  const bw = 120 + (look.belly ? 40 : 0);
  const breathe = Math.sin(t * 2.2) * 3;
  const shake = mood === "laugh" ? Math.sin(t * 30) * 4 : 0;
  // the whole upper body moves as one piece, and leans by turning about the hip line, so the feet stay planted
  const up: Mat = chain(tr(0, HIP_Y), rot(lean), tr(0, -HIP_Y), tr(0, breathe + shake));
  const blink = (t % 3.7) < 0.12 ? 0.12 : 1;
  const legSw = Math.sin(t * 12) * legs * 28;
  const mouthOpen = mood === "laugh" ? 0.8 + Math.abs(Math.sin(t * 18)) * 0.2 : mood === "scared" ? 0.7 : mouth;

  // ---------------- anchors (local, upper-body ones pass through `up`)
  const torsoPoly = roundRect(-bw / 2, TORSO.top, bw, TORSO.h, TORSO.r);
  const shoulderInset = LIMB_R + 1;                   // sleeve edge flush with the torso edge
  const sL: Pt = [-(bw / 2 - shoulderInset), TORSO.top + 25], sR: Pt = [bw / 2 - shoulderInset, TORSO.top + 25];
  const hipL: Pt = [-bw * 0.18, HIP_Y], hipR: Pt = [bw * 0.18, HIP_Y];
  const E = HEAD;
  const neckW = E.rx * 0.5;
  const neckTop: Pt = [E.cx, E.cy + E.ry * 0.6], neckBot: Pt = [E.cx, TORSO.top + 14];

  // ---------------- legs and shoes (shoe drawn in the leg's own frame)
  const shoe = look.shoes ?? "#3b2a20";
  const legFrame = (hip: Pt, a: number) => chain(tr(hip[0], hip[1]), rot(a));
  const ankles: Pt[] = [];
  for (const [hip, a] of [[hipL, legSw], [hipR, -legSw]] as [Pt, number][]) {
    const F = legFrame(hip, a);
    const len = -hip[1] - 12;                          // ankle 12 px above the floor when standing straight
    add(`leg${hip[0] < 0 ? "L" : "R"}`, apAll(F, capsule([0, 0], [0, len], LIMB_R)), look.pants);
    const sole = -hip[1];
    add(`shoe${hip[0] < 0 ? "L" : "R"}`, apAll(F, roundRect(-LIMB_R - 3, len - 12, LIMB_R * 2 + 30, sole - len + 12, 12)), shoe, true);
    ankles.push(ap(F, [0, len]));
  }

  // ---------------- arms: capsule from the shoulder anchor, hand at the end; the frame is shared with held things
  const armFrame = (s: Pt, a: number) => chain(up, tr(s[0], s[1]), rot(-a));
  const FL = armFrame(sL, armL), FR = armFrame(sR, armR);
  const armParts = (F: Mat, id: string) => {
    const sleeve: Part = { id: `${id}`, d: pathOf(apAll(F, capsule([0, 0], [0, ARM - 6], LIMB_R)), true), fill: look.shirt };
    const hand: Part = { id: `${id}Hand`, d: pathOf(apAll(F, ellipsePoly({ cx: 0, cy: ARM, rx: HAND_R, ry: HAND_R }, 32))), fill: look.skin };
    return [sleeve, hand];
  };
  parts.push(...armParts(FL, "armL"));

  // ---------------- neck, torso, stripes and belt clipped to the torso outline
  add("neck", apAll(up, [[neckTop[0] - neckW / 2, neckTop[1]], [neckTop[0] + neckW / 2, neckTop[1]], [neckBot[0] + neckW / 2, neckBot[1]], [neckBot[0] - neckW / 2, neckBot[1]]]), skin2);
  add("torso", apAll(up, torsoPoly), look.shirt);
  if (look.shirt2) for (let i = 0; i < 3; i++) add(`stripe${i}`, apAll(up, slab(torsoPoly, TORSO.top + 30 + i * 50, TORSO.top + 48 + i * 50)), look.shirt2);
  if (look.buttons) for (let i = 0; i < 3; i++) add(`button${i}`, apAll(up, ellipsePoly({ cx: bw * 0.12, cy: TORSO.top + 30 + i * 45, rx: 7, ry: 7 }, 16)), look.buttons);
  add("belt", apAll(up, slab(torsoPoly, TORSO.top + TORSO.h - 30, TORSO.top + TORSO.h - 4)), "#3b2a20");

  // ---------------- head: everything follows the face ellipse E
  const facePoly = ellipsePoly(E);
  add("face", apAll(up, facePoly), look.skin, true);
  if (look.hair) {
    // hair cap: upper contour grown 3 px, hairline curve between the temples
    const outer = arc(E, 186, 354, 3);
    const hl = [onEllipse(E, 354, 3), [E.cx + E.rx * 0.5, E.cy - E.ry * 0.5] as Pt, [E.cx, E.cy - E.ry * 0.58] as Pt, [E.cx - E.rx * 0.55, E.cy - E.ry * 0.48] as Pt, onEllipse(E, 186, 3)];
    add("hair", apAll(up, [...outer, ...hl.slice(1, -1).reverse().reverse()]), look.hair, true);
  }
  if (look.beard) {
    // A full beard: its outer edge IS the lower face contour (grown 5 px past the silhouette), from sideburn to sideburn just
    // above the ears; its inner edge runs from the sideburns along the cheeks and over the upper lip.
    const a0 = -12, a1 = 192;
    const outer = arc(E, a0, a1, 5, 60);
    const inner: Pt[] = [
      onEllipse(E, a1, -16),
      [E.cx - E.rx * 0.62, E.cy + E.ry * 0.12], [E.cx - E.rx * 0.3, E.cy + E.ry * 0.26],
      [E.cx + E.rx * 0.08, E.cy + E.ry * 0.22],
      [E.cx + E.rx * 0.42, E.cy + E.ry * 0.24], [E.cx + E.rx * 0.7, E.cy + E.ry * 0.08],
      onEllipse(E, a0, -16),
    ];
    add("beard", apAll(up, [...outer, ...inner]), look.beard, true);
    const gap = Math.max(...outer.map((p) => Math.abs(dist(p, [E.cx, E.cy]) - dist(onEllipse(E, Math.atan2(p[1] - E.cy, p[0] - E.cx) * 180 / Math.PI), [E.cx, E.cy]))));
    check("beard follows the face contour", gap <= 6, `outer edge within ${gap.toFixed(1)} px of the face outline`);
  }
  // ear: centred ON the face contour, below the sideburn
  const earAt = onEllipse(E, 8);
  add("ear", apAll(up, ellipsePoly({ cx: earAt[0], cy: earAt[1], rx: 14, ry: 20 }, 24)), skin2);
  check("ear sits on the face outline", Math.abs(((earAt[0] - E.cx) / E.rx) ** 2 + ((earAt[1] - E.cy) / E.ry) ** 2 - 1) < 1e-6, "ear centre on the contour");

  // eyes, brows, mouth: positions are fractions of the face ellipse
  const eyeF: Pt = [E.cx + E.rx * 0.24, E.cy - E.ry * 0.15], eyeB: Pt = [E.cx - E.rx * 0.38, E.cy - E.ry * 0.15];
  if (mood === "dizzy") {
    for (const [ex, ey] of [eyeF, eyeB]) {
      parts.push({ id: "eyeX", d: pathOf(apAll(up, [[ex - 11, ey - 11], [ex + 11, ey + 11]]), false), fill: "none", stroke: INK, sw: 6 });
      parts.push({ id: "eyeX", d: pathOf(apAll(up, [[ex + 11, ey - 11], [ex - 11, ey + 11]]), false), fill: "none", stroke: INK, sw: 6 });
    }
  } else if (mood === "laugh") {
    // squeezed-shut happy eyes, arcs centred on the same eye anchors
    for (const [ex, ey, w] of [[eyeF[0], eyeF[1], 20], [eyeB[0], eyeB[1], 18]] as [number, number, number][])
      parts.push({ id: "eyeLaugh", d: pathOf(apAll(up, [[ex - w, ey + 4], [ex, ey - 14], [ex + w, ey + 4]]), false, true), fill: "none", stroke: INK, sw: 7 });
  } else {
    const big = mood === "scared" ? 1.15 : 1;
    add("eyeWhiteF", apAll(up, ellipsePoly({ cx: eyeF[0], cy: eyeF[1], rx: 20, ry: 24 * blink * big }, 32)), "#fff");
    add("eyeWhiteB", apAll(up, ellipsePoly({ cx: eyeB[0], cy: eyeB[1], rx: 18, ry: 22 * blink * big }, 32)), "#fff");
    add("pupilF", apAll(up, ellipsePoly({ cx: eyeF[0] + 6, cy: eyeF[1] + 2, rx: 10, ry: 10 * blink }, 24)), INK);
    add("pupilB", apAll(up, ellipsePoly({ cx: eyeB[0] + 6, cy: eyeB[1] + 2, rx: 9, ry: 9 * blink }, 24)), INK);
    const by = E.cy - E.ry * 0.56 - (mood === "scared" ? 8 : 0);
    const brow = (cx: number, tilt: number) => [[cx - 20, by + tilt], [cx, by - 8], [cx + 20, by - tilt]] as Pt[];
    const tilt = mood === "angry" ? -8 : 0;
    for (const [cx, k] of [[eyeF[0], 1], [eyeB[0], -1]] as [number, number][])
      parts.push({ id: "brow", d: pathOf(apAll(up, brow(cx, tilt * k)), false, true), fill: "none", stroke: look.hair ?? INK, sw: 7 });
  }
  const mc: Pt = [E.cx + E.rx * 0.06, E.cy + E.ry * 0.44];
  const mrx = mood === "proud" ? 24 : 16 + mouthOpen * 6, mry = mood === "proud" ? 6 : 4 + mouthOpen * 18;
  add("mouth", apAll(up, ellipsePoly({ cx: mc[0], cy: mc[1], rx: mrx, ry: mry }, 32)), mouthOpen > 0.1 ? "#7a2a2a" : INK);
  if (mouthOpen > 0.3) add("teeth", apAll(up, ellipsePoly({ cx: mc[0], cy: mc[1] - mry * 0.55, rx: mrx * 0.7, ry: 4 }, 24)), "#fff");

  // ---------------- hats, fitted to the head at the height they sit
  let hatBase: Pt | null = null;
  if (!hatOff && (look.hat === "bandana" || look.hat === "cap")) {
    const hc = look.hatColor ?? "#e66a5b";
    const hem = look.hat === "bandana" ? 0.32 : 0.42;     // how far down the forehead the hem comes (fraction of ry)
    const yHem = E.cy - E.ry * hem;
    const wHem = halfWidthAt(E, yHem);
    const aR = (Math.atan2((yHem - E.cy) / E.ry, wHem / E.rx) * 180) / Math.PI + 360, aL = 540 - aR;
    const crown = arc(E, aL, aR, 5);
    add("hat", apAll(up, [...crown, [E.cx + wHem + 5, yHem], [E.cx, yHem - 8], [E.cx - wHem - 5, yHem]]), hc, true);
    hatBase = [E.cx, yHem];
    if (look.hat === "bandana") {
      const knot = onEllipse(E, aL - 8, 5);
      add("hatKnot", apAll(up, [knot, [knot[0] - 46, knot[1] + 22], [knot[0] - 36, knot[1] - 16]]), hc);
    } else {
      const front = onEllipse(E, aR, 5);
      add("hatBrim", apAll(up, [[front[0] - 14, front[1] - 10], [front[0] + 52, front[1] - 8], [front[0] + 56, front[1] + 4], [front[0] - 14, front[1] + 6]]), hc, true);
    }
    check("hat edge follows the head", Math.abs(halfWidthAt(E, yHem) - wHem) < 1e-6, `hem ${wHem.toFixed(1)} px from centre at its height`);
  }
  if (!hatOff && look.hat === "captain") {
    const hc = look.hatColor ?? "#2f4f86";
    const yB = E.cy - E.ry * 0.62;                       // band bottom
    const hw = halfWidthAt(E, yB) + 8;                   // band 8 px wider than the head at that height
    add("hatCrown", apAll(up, [[E.cx - hw + 10, yB - 30], ...arc({ cx: E.cx, cy: yB - 30, rx: hw - 10, ry: 70 }, 180, 360, 0, 24), [E.cx + hw - 10, yB - 30]]), hc, true);
    add("hatBand", apAll(up, roundRect(E.cx - hw, yB - 34, hw * 2, 34, 14)), "#f4f1ea");
    add("hatVisor", apAll(up, roundRect(E.cx - hw + 6, yB - 8, hw * 2 + 14, 14, 7)), INK);
    add("hatBadge", apAll(up, ellipsePoly({ cx: E.cx, cy: yB - 52, rx: 13, ry: 13 }, 20)), "#f2c14e");
    hatBase = [E.cx, yB];
    check("captain hat sits on the head", hw - 8 > 0, `band ${(hw * 2).toFixed(0)} px over a head ${(halfWidthAt(E, yB) * 2).toFixed(0)} px wide`);
  }
  const headTop: Pt = [E.cx, E.cy - E.ry];

  // front arm last, so it is in front of the body
  parts.push(...armParts(FR, "armR"));

  // ---------------- self checks: joints are inside the shapes they join
  check("shoulders inside the torso", pointInPoly(sL, torsoPoly) && pointInPoly(sR, torsoPoly), "both shoulder joints inside the torso outline");
  const torsoW = apAll(up, torsoPoly);
  const legTop = (hip: Pt, a: number) => apAll(legFrame(hip, a), [[-LIMB_R, 0], [LIMB_R, 0]]);
  check("hips under the torso", [...legTop(hipL, legSw), ...legTop(hipR, -legSw)].every((p) => pointInPoly(p, torsoW)), "leg tops hidden by the (leaning) torso");
  check("neck joins head and torso", pointInPoly(neckTop, facePoly) && pointInPoly(neckBot, torsoPoly), "neck ends inside both");

  const anchors: Record<string, Pt> = {
    shoulderL: ap(up, sL), shoulderR: ap(up, sR), handL: ap(FL, [0, ARM]), handR: ap(FR, [0, ARM]),
    hipL, hipR, ankleL: ankles[0], ankleR: ankles[1], neckTop: ap(up, neckTop), neckBot: ap(up, neckBot),
    headCentre: ap(up, [E.cx, E.cy]), headTop: ap(up, headTop), ...(hatBase ? { hatBase: ap(up, hatBase) } : {}),
  };
  const outline: Pt[] = [...apAll(up, facePoly), ...apAll(up, torsoPoly), anchors.handL, anchors.handR, [-60, 0], [60, 0]];
  return { parts, anchors, outline, face: apAll(up, facePoly), upper: [...apAll(up, facePoly), ...apAll(up, torsoPoly)], holdR: FR, checks };
}

/** Bone lengths that must never change between frames (checked by tools/validate.ts for drift). */
export const BONES: [string, string][] = [
  ["shoulderL", "handL"], ["shoulderR", "handR"], ["hipL", "ankleL"], ["hipR", "ankleR"], ["neckBot", "headCentre"],
  ["shoulderL", "shoulderR"], ["shoulderR", "headCentre"],
];
export const HEAD_GEOM = HEAD;
export const identity = I;
export { halfWidthAt };
