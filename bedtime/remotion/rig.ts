// The character rig: one function builds every part of a person from shared anchors and the head's real outline.
// Nothing is placed by a separate guess: shoulders come from the torso's width, the neck joins torso and head (no ears, ever),
// the beard and hair are bands of the head ellipse, hats are fitted to the head's width at the height
// they sit, shoes are drawn in their leg's frame, held things hang from the hand anchor. The rig also checks itself.
import {
  Pt, Mat, Ellipse, I, tr, rot, chain, ap, apAll, inv, arc, onEllipse, ellipsePoly, ellipseYAt, roundRect, capsule, pathOf, dist,
} from "./geom";

export type Look = {
  skin: string; skin2?: string; shirt: string; shirt2?: string; pants: string; shoes?: string;
  hat?: "cap" | "bandana" | "captain" | "barrel" | "none"; hatColor?: string; beard?: string; hair?: string;
  size?: number; belly?: number; buttons?: string;
  /** a ponytail that hangs from the back of the head and swings a beat behind it; tie colour */ ponytail?: string;
  /** an apron over the shirt, chest to below the belt */ apron?: string;
};
export type Mood = "calm" | "scared" | "laugh" | "angry" | "proud" | "dizzy";
export type Pose = {
  t: number; armL?: number; armR?: number; mouth?: number; mood?: Mood; hatOff?: boolean; legs?: number; lean?: number;
  /** elbow bends in degrees (default: a natural bend that grows as the arm rises) */
  elbowL?: number; elbowR?: number;
  /** extra head tilt in degrees (+ = chin down / forward) */
  nod?: number;
  /** distance walked so far, in the rig's own units, along the facing direction. When given, the step cycle comes from
   *  it (Mitch, 2026-12-28: steps must match the movement), so a planted foot never slides over the floor. */
  walkX?: number;
  /** where a hand must be, in the rig's own space: the arm is then solved by two-bone IK (shoulder, elbow, hand), so the
   *  hand lands exactly on what it holds or touches (Mitch, 2026-12-28) and the elbow bends down and back, as a real one does */
  handL?: Pt; handR?: Pt;
  /** how far the hips drop with bent knees (rig units), to reach something low: the feet stay planted */
  crouch?: number;
};
export type Part = { d: string; fill: string; stroke?: string; sw?: number; opacity?: number; id: string };
export type Rig = {
  parts: Part[];               // in draw order, local person space (feet at 0,0, facing +x)
  anchors: Record<string, Pt>;  // named joints in local space
  outline: Pt[];                // all points (for the bounding box)
  face: Pt[];                   // head outline
  upper: Pt[];                  // head and torso: what captions must never cover
  local: Record<string, Pt>;    // the same anchors in the rig's own space (for drift checks under squash and stretch)
  holdR: Mat;                   // frame of the right hand: things held are drawn in it
  checks: { name: string; ok: boolean; detail: string }[];
  /** every point of the body's solid shapes (head, torso, limbs, shoes), for contact with floors, beds and hammocks */
  body: Pt[];
};

// Body plan (local units, before look.size). Every number below is a proportion of these.
const HEAD: Ellipse = { cx: 4, cy: -400, rx: 76, ry: 82 };
const TORSO = { top: -330, h: 200, r: 50 };
const HIP_Y = TORSO.top + TORSO.h - 45;   // well inside the torso's bottom, so the leg tops stay covered even when leaning
const LIMB_R = 17, HAND_R = 19;
/** half the ground a foot covers in one stance; gait() and walkX share it so steps and movement always match */
const STRIDE = 34;
/** One foot's position over its cycle: stance (first half) moves it back in a straight line at constant speed on the floor;
 *  swing (second half) eases it forward with a lift. */
export const gait = (ph: number) => {
  const u = (((ph / (2 * Math.PI)) % 1) + 1) % 1;
  if (u < 0.5) return { x: STRIDE * (1 - 4 * u), lift: 0 };
  const v = (u - 0.5) * 2, e = v * v * (3 - 2 * v);
  return { x: -STRIDE + 2 * STRIDE * e, lift: Math.sin(Math.PI * v) * 22 };
};
export const RIG_STRIDE = STRIDE;
const UPPER_ARM = 72, FOREARM = 68, ARM = UPPER_ARM + FOREARM;
// legs are 3 px longer than hip-to-ankle, so a standing person has a slight, natural knee bend and a foot can step a
// little forward or back while staying flat on the floor
const THIGH = 84, SHIN = 82;
const ANKLE_Y = -12;
/** Two-bone IK: the joint between root and tip for bone lengths a and b; side +1/-1 picks which way it bends. */
export const ik = (root: Pt, tip: Pt, a: number, b: number, side: 1 | -1): { joint: Pt; tip: Pt } => {
  let dx = tip[0] - root[0], dy = tip[1] - root[1];
  let d = Math.hypot(dx, dy);
  const max = a + b - 0.01;
  if (d > max) { dx *= max / d; dy *= max / d; d = max; tip = [root[0] + dx, root[1] + dy]; }
  const along = (a * a - b * b + d * d) / (2 * d), h = Math.sqrt(Math.max(0, a * a - along * along));
  const ux = dx / d, uy = dy / d;
  return { joint: [root[0] + ux * along - side * uy * h, root[1] + uy * along + side * ux * h], tip };
};
const lerpP = (a: Pt, b: Pt, u: number): Pt => [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u];
const dir = (deg: number): Pt => { const r = (deg * Math.PI) / 180; return [Math.sin(r), Math.cos(r)]; };   // 0 = down, 90 = forward
const INK = "#26304a";

/** The polygon grown outward by d (each point pushed away from the centroid). */
const inflate = (poly: Pt[], d: number): Pt[] => {
  const c = poly.reduce((a, p) => [a[0] + p[0] / poly.length, a[1] + p[1] / poly.length], [0, 0]);
  return poly.map((p) => { const l = Math.hypot(p[0] - c[0], p[1] - c[1]) || 1; return [p[0] + ((p[0] - c[0]) / l) * d, p[1] + ((p[1] - c[1]) / l) * d] as Pt; });
};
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
/** A colour made darker (f < 0) or lighter (f > 0) by a fraction, for shading in the same hue. */
export const tone = (hex: string, f: number) => {
  const n = parseInt(hex.slice(1), 16), ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  const out = ch.map((c) => Math.round(f < 0 ? c * (1 + f) : c + (255 - c) * f));
  return "#" + out.map((c) => c.toString(16).padStart(2, "0")).join("");
};
/** The part of a polygon between two vertical lines (for shading the back side of a shape along its own outline). */
export const vslab = (poly: Pt[], x0: number, x1: number): Pt[] =>
  slab(poly.map(([x, y]) => [y, x] as Pt), x0, x1).map(([y, x]) => [x, y] as Pt);
/** A soft crescent of shade along the back (-x) edge of a convex outline: the outline's own back run, and an inner edge
 *  that swells to `depth` in the middle and tapers to nothing at both ends, so shading follows the shape's curve. */
export const rimShade = (poly: Pt[], depth: number, reach = 0.42): Pt[] => {
  const xs = poly.map((p) => p[0]), x0 = Math.min(...xs), x1 = Math.max(...xs), lim = x0 + (x1 - x0) * reach;
  const n = poly.length, idx = poly.map((p, i) => (p[0] <= lim ? i : -1)).filter((i) => i >= 0);
  if (idx.length < 3) return [];
  // rotate so the run is contiguous
  let start = idx.find((i) => !idx.includes((i - 1 + n) % n)) ?? idx[0];
  const run: Pt[] = [];
  for (let k = 0, i = start; k < n && poly[i][0] <= lim; k++, i = (i + 1) % n) run.push(poly[i]);
  const inner = run.map((p, k) => [p[0] + depth * Math.sin((Math.PI * k) / (run.length - 1)), p[1]] as Pt).reverse();
  return [...run, ...inner];
};
const halfWidthAt = (e: Ellipse, y: number) => e.rx * Math.sqrt(Math.max(0, 1 - ((y - e.cy) / e.ry) ** 2));

export function rigPerson(look: Look, pose: Pose): Rig {
  const { t, armL = 10, armR = 10, mouth = 0, mood = "calm", hatOff = false, legs = 0, lean = 0, nod = 0 } = pose;
  const parts: Part[] = [];
  const body: Pt[] = [];
  const SOLID = /^(face|hair|beard|torso|thigh[LR]|shin[LR]|shoe[LR]|sole[LR]|ponytail)$/;
  const add = (id: string, pts: Pt[], fill: string, smooth = false, extra: Partial<Part> = {}) => {
    if (SOLID.test(id)) body.push(...pts);
    parts.push({ id, d: pathOf(pts, true, smooth), fill, ...extra });
  };
  const checks: Rig["checks"] = [];
  const check = (name: string, ok: boolean, detail: string) => checks.push({ name, ok, detail });

  const skin2 = look.skin2 ?? "#e0a77c";
  const bw = 120 + (look.belly ? 40 : 0);
  const breathe = Math.sin(t * 2.2) * 3;
  const shake = mood === "laugh" ? Math.sin(t * 30) * 4 : 0;
  // walking: the step cycle is driven by the distance walked (foot locking): during a stance the foot moves back exactly as
  // fast as the body moves forward, so it stays put on the floor; the swing lifts it and brings it forward.
  // One full cycle (two steps) covers 4 x STRIDE of ground. Without walkX it falls back to a slow time-based cycle.
  const phase = pose.walkX !== undefined ? (pose.walkX / (4 * STRIDE)) * 2 * Math.PI : t * 5.2;
  const bob = legs ? -Math.abs(Math.sin(phase)) * 5 * legs : 0;
  // weight shift: the upper body sways a degree or so when standing, as a person never stands perfectly still
  const sway = Math.sin(t * 0.9 + look.skin.length) * 1.2 * (1 - Math.min(1, legs));
  // the whole upper body moves as one piece, and leans by turning about the hip line, so the feet stay planted
  // where each foot goes: under its hip, the rear foot back when leaning in, stepping when walking
  const back = Math.max(0, lean - 8) * 1.6;
  const footTargets = ([[-bw * 0.18, -1], [bw * 0.18, 1]] as [number, number][]).map(([hx, side]) => {
    let ax = hx + (side < 0 ? -back : back * 0.3), ay = ANKLE_Y;
    if (legs) {
      const g = gait(phase + (side < 0 ? Math.PI : 0));
      ax += g.x * legs;
      ay -= g.lift * legs;
    }
    return [ax, ay] as Pt;
  });
  // if a planted foot cannot be reached, the body sinks (knees bend) instead of the foot leaving the floor
  const hipsAt = (dy: number) => [[-bw * 0.18, HIP_Y], [bw * 0.18, HIP_Y]].map((h) => ap(chain(tr(0, HIP_Y + bob + dy), rot(lean + sway), tr(0, -HIP_Y)), h as Pt));
  let drop = Math.min(80, Math.max(0, pose.crouch ?? 0));
  hipsAt(0).forEach((h, i) => {
    const [ax, ay] = footTargets[i], L = THIGH + SHIN - 0.5, dx = Math.min(L - 1, Math.abs(ax - h[0]));
    drop = Math.max(drop, (ay - h[1]) - Math.sqrt(L * L - dx * dx));   // vertical gap beyond what the leg can span
  });
  const up: Mat = chain(tr(0, HIP_Y + bob + drop), rot(lean + sway), tr(0, -HIP_Y), tr(0, breathe + shake));
  const blink = (t % 3.7) < 0.12 ? 0.12 : 1;
  const mouthOpen = mood === "laugh" ? 0.8 + Math.abs(Math.sin(t * 18)) * 0.2 : mood === "scared" ? 0.7 : mouth;

  // ---------------- anchors (local, upper-body ones pass through `up`)
  const torsoPoly = roundRect(-bw / 2, TORSO.top, bw, TORSO.h, TORSO.r);
  const shoulderInset = LIMB_R + 1;                   // sleeve edge flush with the torso edge
  const sL: Pt = [-(bw / 2 - shoulderInset), TORSO.top + 25], sR: Pt = [bw / 2 - shoulderInset, TORSO.top + 25];
  const hipL: Pt = [-bw * 0.18, HIP_Y], hipR: Pt = [bw * 0.18, HIP_Y];
  const E = HEAD;
  const neckW = E.rx * 0.5;
  const neckTop: Pt = [E.cx, E.cy + E.ry * 0.6], neckBot: Pt = [E.cx, TORSO.top + 14];

  // ---------------- legs: thigh and shin solved by IK from the hip to a foot that stays flat on the floor
  const shoe = look.shoes ?? "#3b2a20";
  const hipW = (h: Pt) => ap(chain(tr(0, HIP_Y + bob + drop), rot(lean + sway), tr(0, -HIP_Y)), h);   // hips ride with the body
  const ankles: Pt[] = [], knees: Pt[] = [], legTops: Pt[][] = [];
  for (const [hip, side] of [[hipL, -1], [hipR, 1]] as [Pt, number][]) {
    const h = hipW(hip);
    const [ax, ay] = footTargets[side < 0 ? 0 : 1];
    // side -1 puts the knee in FRONT of the hip-ankle line (+x is forward): knees only bend the human way
    const { joint: knee, tip: ankle } = ik(h, [ax, ay], THIGH, SHIN, -1);
    const id = side < 0 ? "L" : "R";
    const pc = side < 0 ? tone(look.pants, -0.18) : look.pants;     // the far leg sits in shadow
    add(`thigh${id}`, capsule(h, knee, LIMB_R), pc);
    add(`shin${id}`, capsule(knee, ankle, LIMB_R), pc);
    // the shoe stays level with the floor (toe forward), its heel under the ankle
    add(`shoe${id}`, roundRect(ankle[0] - LIMB_R - 3, ankle[1] - 12, LIMB_R * 2 + 30, 24, 12), side < 0 ? tone(shoe, -0.2) : shoe, true);
    add(`sole${id}`, roundRect(ankle[0] - LIMB_R - 3, ankle[1] + 6, LIMB_R * 2 + 30, 6, 3), tone(shoe, 0.25));
    ankles.push(ankle); knees.push(knee);
    const tdir = Math.atan2(knee[1] - h[1], knee[0] - h[0]) - Math.PI / 2;
    legTops.push([[h[0] - LIMB_R * Math.cos(tdir), h[1] - LIMB_R * Math.sin(tdir)], [h[0] + LIMB_R * Math.cos(tdir), h[1] + LIMB_R * Math.sin(tdir)]]);
  }

  // ---------------- arms: upper arm from the shoulder, forearm from the elbow, hand at the end. The elbow bends naturally
  // (more as the arm rises); held things use the hand's frame, turned with the shoulder angle.
  const armJoints = (s0: Pt, a: number, bend?: number) => {
    const b = bend ?? 8 + 22 * Math.sin((Math.min(150, Math.max(0, a)) * Math.PI) / 180);
    const e: Pt = [s0[0] + dir(a)[0] * UPPER_ARM, s0[1] + dir(a)[1] * UPPER_ARM];
    const hnd: Pt = [e[0] + dir(a + b)[0] * FOREARM, e[1] + dir(a + b)[1] * FOREARM];
    return { s: ap(up, s0), e: ap(up, e), h: ap(up, hnd), frame: chain(up, tr(hnd[0], hnd[1]), rot(-a)) };
  };
  // arms swing opposite the legs while walking
  const armSwing = legs ? Math.sin(phase) * 16 * legs : 0;
  let farA = armL - armSwing;
  const nearA = armR + armSwing;
  // BOTH ARMS ALWAYS READ (Mitch, 2026-12-28: "everyone had one arm"): the far arm hangs behind the body, so when its hand
  // would be hidden behind the torso it swings back (behind the back edge) until the hand shows.
  const torsoUp = apAll(up, torsoPoly);
  const hiddenHand = (a: number) => pointInPoly(armJoints(sL, a, pose.elbowL).h, inflate(torsoUp, HAND_R * 0.7));
  // (an arm reaching forward instead brings its forearm and hand in front of the body, as seen from the side)
  const farForward = pose.handL ? true : farA >= 30;
  if (!farForward) for (let k = 0; k < 14 && hiddenHand(farA); k++) farA -= 5;
  /** two-bone IK to a hand target given in the rig's space: the elbow takes whichever side points it down and back */
  const armTo = (s0: Pt, target: Pt) => {
    const tl = ap(inv(up), target);
    const c1 = ik(s0, tl, UPPER_ARM, FOREARM, 1), c2 = ik(s0, tl, UPPER_ARM, FOREARM, -1);
    const score = (c: { joint: Pt }) => c.joint[1] - c.joint[0] * 0.5;            // lower and further back wins
    const { joint: e, tip: hnd } = score(c1) >= score(c2) ? c1 : c2;
    const a = (Math.atan2(hnd[0] - s0[0], hnd[1] - s0[1]) * 180) / Math.PI;       // shoulder-to-hand angle (0 = down)
    return { s: ap(up, s0), e: ap(up, e), h: ap(up, hnd), frame: chain(up, tr(hnd[0], hnd[1]), rot(-a)), angle: a };
  };
  const AL = pose.handL ? armTo(sL, pose.handL) : armJoints(sL, farA, pose.elbowL);
  const AR = pose.handR ? armTo(sR, pose.handR) : armJoints(sR, nearA, pose.elbowR);
  const armParts = (A: ReturnType<typeof armJoints>, id: string): Part[] => {
    const far = id === "armL", sh = far ? tone(look.shirt, -0.16) : look.shirt;
    const cuffA: Pt = [lerpP(A.e, A.h, 0.78)[0], lerpP(A.e, A.h, 0.78)[1]];
    return [
      { id: `${id}Upper`, d: pathOf(capsule(A.s, A.e, LIMB_R)), fill: sh },
      { id: `${id}Fore`, d: pathOf(capsule(A.e, A.h, LIMB_R - 1)), fill: sh },
      { id: `${id}Cuff`, d: pathOf(capsule(cuffA, lerpP(A.e, A.h, 0.86), LIMB_R)), fill: tone(look.shirt2 ?? look.shirt, -0.12) },
      { id: `${id}Hand`, d: pathOf(ellipsePoly({ cx: A.h[0], cy: A.h[1], rx: HAND_R, ry: HAND_R }, 32)), fill: far ? tone(look.skin, -0.1) : look.skin },
      { id: `${id}Thumb`, d: pathOf(ellipsePoly({ cx: A.h[0] + 9, cy: A.h[1] - 9, rx: 7, ry: 9 }, 16)), fill: tone(look.skin, -0.08) },
    ];
  };
  const farParts = armParts(AL, "armL");
  // a hanging far arm sits behind the body; a far arm reaching forward shows its forearm and hand in front of the torso
  parts.push(...(farForward ? farParts.slice(0, 1) : farParts));

  // ---------------- neck, torso, stripes and belt clipped to the torso outline
  add("torso", apAll(up, torsoPoly), look.shirt);
  if (look.shirt2) for (let i = 0; i < 3; i++) add(`stripe${i}`, apAll(up, slab(torsoPoly, TORSO.top + 30 + i * 50, TORSO.top + 48 + i * 50)), look.shirt2);
  if (look.buttons) for (let i = 0; i < 3; i++) add(`button${i}`, apAll(up, ellipsePoly({ cx: bw * 0.12, cy: TORSO.top + 30 + i * 45, rx: 7, ry: 7 }, 16)), look.buttons);
  add("belt", apAll(up, slab(torsoPoly, TORSO.top + TORSO.h - 30, TORSO.top + TORSO.h - 4)), "#3b2a20");
  if (look.apron) {
    // apron: the torso's own outline from chest to hem (so its edges follow the body), a neck strap and a pocket
    const ap0 = TORSO.top + 62, ap1 = TORSO.top + TORSO.h + 4;
    add("apron", apAll(up, slab(torsoPoly, ap0, ap1)), look.apron);
    parts.push({ id: "apronStrap", d: pathOf(apAll(up, [[-bw * 0.22, ap0 + 2], [-bw * 0.12, TORSO.top + 8]]), false), fill: "none", stroke: look.apron, sw: 9 });
    parts.push({ id: "apronStrap2", d: pathOf(apAll(up, [[bw * 0.3, ap0 + 2], [bw * 0.2, TORSO.top + 8]]), false), fill: "none", stroke: look.apron, sw: 9 });
    add("apronPocket", apAll(up, roundRect(-bw * 0.02, ap0 + 70, bw * 0.34, 38, 8)), tone(look.apron, -0.08));
    add("apronShade", apAll(up, rimShade(slab(torsoPoly, ap0, ap1), 22, 0.35)), tone(look.apron, -0.25), true, { opacity: 0.5 });
  } else add("buckle", apAll(up, roundRect(bw * 0.18 - 12, TORSO.top + TORSO.h - 29, 24, 24, 5)), "#c9a24a");
  // soft form shading: the back of the body turns away from the light, with a light edge on the front
  add("torsoShade", apAll(up, rimShade(torsoPoly, 30, 0.3)), "#0b1426", true, { opacity: 0.2 });
  add("torsoLight", apAll(up, vslab(torsoPoly, bw / 2 - 12, bw / 2 + 1)), "#ffffff", false, { opacity: 0.14 });
  parts.push({ id: "fold", d: pathOf(apAll(up, [[-bw * 0.3, TORSO.top + TORSO.h - 44], [0, TORSO.top + TORSO.h - 38], [bw * 0.25, TORSO.top + TORSO.h - 46]]), false, true), fill: "none", stroke: "#0b1426", sw: 4, opacity: 0.18 });
  if (farForward) parts.push(...farParts.slice(1));

  // the head follows the body a beat late and tilts with the mood, turning about the top of the neck
  const tilt = nod + Math.sin(t * 2.2 - 0.7) * 1.2 + (mood === "laugh" ? -7 + Math.sin(t * 30 - 0.6) * 2.5 : 0)
    + (mood === "scared" ? 4 : 0) + (mood === "proud" ? -4 : 0) + (legs ? Math.sin(phase * 2) * 1.5 * legs : 0);
  const hd: Mat = chain(up, tr(neckTop[0], neckTop[1]), rot(tilt), tr(-neckTop[0], -neckTop[1]));
  add("neck", [...apAll(hd, [[neckTop[0] - neckW / 2, neckTop[1] - 6], [neckTop[0] + neckW / 2, neckTop[1] - 6]]), ...apAll(up, [[neckBot[0] + neckW / 2, neckBot[1]], [neckBot[0] - neckW / 2, neckBot[1]]])], skin2);
  // ---------------- head: everything follows the face ellipse E
  const facePoly = ellipsePoly(E);
  if (look.hair && look.ponytail) {
    // rooted ON the back of the head's outline, hanging down and back; it swings with a lag behind the head's own tilt and
    // with the walk, so it moves like real hair (secondary motion) and never detaches from the head
    const root = onEllipse(E, 205, -6);
    const swing = Math.sin(t * 2.2 - 1.6) * 6 - tilt * 0.6 + (legs ? Math.sin(phase * 2 - 0.8) * 7 * legs : 0) + (mood === "scared" ? 6 : 0);
    const tail: Mat = chain(tr(root[0], root[1]), rot(swing));
    const shape: Pt[] = [[0, -16], [-26, -8], [-44, 22], [-50, 62], [-40, 104], [-24, 128], [-30, 100], [-22, 60], [-8, 28], [14, 10]];
    add("ponytail", apAll(hd, apAll(tail, shape)), look.hair, true);
    parts.push({ id: "ponytailStrand", d: pathOf(apAll(hd, apAll(tail, [[-14, 0], [-34, 40], [-36, 92]])), false, true), fill: "none", stroke: tone(look.hair, 0.22), sw: 4, opacity: 0.55 });
    add("hairTie", apAll(hd, apAll(tail, ellipsePoly({ cx: -8, cy: 2, rx: 14, ry: 10 }, 16))), look.ponytail);
  }
  add("face", apAll(hd, facePoly), look.skin, true);
  add("faceShade", apAll(hd, rimShade(facePoly, 26, 0.35)), tone(look.skin, -0.18), true, { opacity: 0.75 });
  add("chinShade", apAll(hd, slab(facePoly, E.cy + E.ry * 0.78, E.cy + E.ry + 1)), tone(look.skin, -0.14), true, { opacity: 0.7 });
  add("blush", apAll(hd, ellipsePoly({ cx: E.cx + E.rx * 0.52, cy: E.cy + E.ry * 0.2, rx: 15, ry: 9 }, 20)), "#f08a8a", false, { opacity: 0.35 });
  add("nose", apAll(hd, ellipsePoly({ cx: E.cx + E.rx * 0.36, cy: E.cy + E.ry * 0.1, rx: 11, ry: 9 }, 20)), tone(look.skin, -0.12));
  if (look.hair) {
    // hair cap: upper contour grown 3 px, hairline curve between the temples
    const outer = arc(E, 186, 354, 3);
    const hl = [onEllipse(E, 354, 3), [E.cx + E.rx * 0.5, E.cy - E.ry * 0.5] as Pt, [E.cx, E.cy - E.ry * 0.58] as Pt, [E.cx - E.rx * 0.55, E.cy - E.ry * 0.48] as Pt, onEllipse(E, 186, 3)];
    add("hair", apAll(hd, [...outer, ...hl.slice(1, -1).reverse().reverse()]), look.hair, true);
    for (const [a0, a1] of [[200, 250], [235, 290]])
      parts.push({ id: "hairStrand", d: pathOf(apAll(hd, arc(E, a0, a1, -10, 8)), false, true), fill: "none", stroke: tone(look.hair, 0.25), sw: 4, opacity: 0.6 });
  }
  if (look.beard) {
    // A full beard: its outer edge IS the lower face contour (grown 5 px past the silhouette), from sideburn to sideburn just
    // up the sides of the head (no ears are drawn); its inner edge runs from the sideburns along the cheeks and over the upper lip.
    const a0 = -12, a1 = 192;
    const outer = arc(E, a0, a1, 5, 60);
    const inner: Pt[] = [
      onEllipse(E, a1, -16),
      [E.cx - E.rx * 0.62, E.cy + E.ry * 0.12], [E.cx - E.rx * 0.3, E.cy + E.ry * 0.26],
      [E.cx + E.rx * 0.08, E.cy + E.ry * 0.22],
      [E.cx + E.rx * 0.42, E.cy + E.ry * 0.24], [E.cx + E.rx * 0.7, E.cy + E.ry * 0.08],
      onEllipse(E, a0, -16),
    ];
    add("beard", apAll(hd, [...outer, ...inner]), look.beard, true);
    add("beardShade", apAll(hd, rimShade(outer.slice().reverse().filter((p) => p[1] > E.cy - E.ry * 0.2), 24, 0.4)), tone(look.beard, -0.2), true);
    for (const a of [60, 80, 100, 120])
      parts.push({ id: "beardStrand", d: pathOf(apAll(hd, [onEllipse(E, a, -24), onEllipse(E, a + 4, -6)]), false), fill: "none", stroke: tone(look.beard, -0.25), sw: 3, opacity: 0.5 });
    const gap = Math.max(...outer.map((p) => Math.abs(dist(p, [E.cx, E.cy]) - dist(onEllipse(E, Math.atan2(p[1] - E.cy, p[0] - E.cx) * 180 / Math.PI), [E.cx, E.cy]))));
    check("beard follows the face contour", gap <= 6, `outer edge within ${gap.toFixed(1)} px of the face outline`);
  }
  // NO EARS on any character, ever (Mitch, 2026-12-28): a side ear read as "a nose on the side of the head" when the face
  // turned. The head is a clean oval; beard and hair end on the contour without one.

  // eyes, brows, mouth: positions are fractions of the face ellipse
  const eyeF: Pt = [E.cx + E.rx * 0.24, E.cy - E.ry * 0.15], eyeB: Pt = [E.cx - E.rx * 0.38, E.cy - E.ry * 0.15];
  if (mood === "dizzy") {
    for (const [ex, ey] of [eyeF, eyeB]) {
      parts.push({ id: "eyeX", d: pathOf(apAll(hd, [[ex - 11, ey - 11], [ex + 11, ey + 11]]), false), fill: "none", stroke: INK, sw: 6 });
      parts.push({ id: "eyeX", d: pathOf(apAll(hd, [[ex + 11, ey - 11], [ex - 11, ey + 11]]), false), fill: "none", stroke: INK, sw: 6 });
    }
  } else if (mood === "laugh") {
    // squeezed-shut happy eyes, arcs centred on the same eye anchors
    for (const [ex, ey, w] of [[eyeF[0], eyeF[1], 20], [eyeB[0], eyeB[1], 18]] as [number, number, number][])
      parts.push({ id: "eyeLaugh", d: pathOf(apAll(hd, [[ex - w, ey + 4], [ex, ey - 14], [ex + w, ey + 4]]), false, true), fill: "none", stroke: INK, sw: 7 });
  } else {
    const big = mood === "scared" ? 1.15 : 1;
    add("eyeWhiteF", apAll(hd, ellipsePoly({ cx: eyeF[0], cy: eyeF[1], rx: 20, ry: 24 * blink * big }, 32)), "#fff");
    add("eyeWhiteB", apAll(hd, ellipsePoly({ cx: eyeB[0], cy: eyeB[1], rx: 18, ry: 22 * blink * big }, 32)), "#fff");
    add("pupilF", apAll(hd, ellipsePoly({ cx: eyeF[0] + 6, cy: eyeF[1] + 2, rx: 10, ry: 10 * blink }, 24)), INK);
    add("pupilB", apAll(hd, ellipsePoly({ cx: eyeB[0] + 6, cy: eyeB[1] + 2, rx: 9, ry: 9 * blink }, 24)), INK);
    if (blink > 0.5) for (const [ex, ey] of [eyeF, eyeB])
      add("catchlight", apAll(hd, ellipsePoly({ cx: ex + 9, cy: ey - 3, rx: 3.5, ry: 3.5 }, 12)), "#ffffff");
    const by = E.cy - E.ry * 0.56 - (mood === "scared" ? 8 : 0);
    const brow = (cx: number, tilt: number) => [[cx - 20, by + tilt], [cx, by - 8], [cx + 20, by - tilt]] as Pt[];
    const tilt = mood === "angry" ? -8 : 0;
    for (const [cx, k] of [[eyeF[0], 1], [eyeB[0], -1]] as [number, number][])
      parts.push({ id: "brow", d: pathOf(apAll(hd, brow(cx, tilt * k)), false, true), fill: "none", stroke: look.hair ?? INK, sw: 7 });
  }
  const mc: Pt = [E.cx + E.rx * 0.06, E.cy + E.ry * 0.44];
  const mrx = mood === "proud" ? 24 : 16 + mouthOpen * 6, mry = mood === "proud" ? 6 : 4 + mouthOpen * 18;
  add("mouth", apAll(hd, ellipsePoly({ cx: mc[0], cy: mc[1], rx: mrx, ry: mry }, 32)), mouthOpen > 0.1 ? "#7a2a2a" : INK);
  if (mouthOpen > 0.3) add("teeth", apAll(hd, ellipsePoly({ cx: mc[0], cy: mc[1] - mry * 0.55, rx: mrx * 0.7, ry: 4 }, 24)), "#fff");

  // ---------------- hats, fitted to the head at the height they sit
  let hatBase: Pt | null = null;
  if (!hatOff && (look.hat === "bandana" || look.hat === "cap")) {
    const hc = look.hatColor ?? "#e66a5b";
    const hem = look.hat === "bandana" ? 0.32 : 0.42;     // how far down the forehead the hem comes (fraction of ry)
    const yHem = E.cy - E.ry * hem;
    const wHem = halfWidthAt(E, yHem);
    const aR = (Math.atan2((yHem - E.cy) / E.ry, wHem / E.rx) * 180) / Math.PI + 360, aL = 540 - aR;
    const crown = arc(E, aL, aR, 5);
    add("hat", apAll(hd, [...crown, [E.cx + wHem + 5, yHem], [E.cx, yHem - 8], [E.cx - wHem - 5, yHem]]), hc, true);
    hatBase = [E.cx, yHem];
    if (look.hat === "bandana") {
      const knot = onEllipse(E, aL - 8, 5);
      // two tails that flutter in the wind, each a ribbon whose tip lags behind its root
      for (const [len, ph, dy] of [[54, 0, 6], [44, 1.3, -10]] as [number, number, number][]) {
        const seg: Pt[] = [], back2: Pt[] = [];
        for (let i = 0; i <= 6; i++) {
          const u = i / 6, wob = Math.sin(t * 11 - u * 3 + ph) * 9 * u;
          seg.push([knot[0] - len * u, knot[1] + dy * u + wob - 7 * (1 - u)]);
          back2.push([knot[0] - len * u, knot[1] + dy * u + wob + 7 * (1 - u * 0.6)]);
        }
        add("hatTail", apAll(hd, [...seg, ...back2.reverse()]), tone(hc, -0.08), true);
      }
      add("hatKnot", apAll(hd, ellipsePoly({ cx: knot[0], cy: knot[1], rx: 11, ry: 10 }, 16)), tone(hc, -0.15));
    } else {
      const front = onEllipse(E, aR, 5);
      add("hatBrim", apAll(hd, [[front[0] - 14, front[1] - 10], [front[0] + 52, front[1] - 8], [front[0] + 56, front[1] + 4], [front[0] - 14, front[1] + 6]]), hc, true);
    }
    check("hat edge follows the head", Math.abs(halfWidthAt(E, yHem) - wHem) < 1e-6, `hem ${wHem.toFixed(1)} px from centre at its height`);
  }
  if (!hatOff && look.hat === "captain") {
    const hc = look.hatColor ?? "#2f4f86";
    const yB = E.cy - E.ry * 0.62;                       // band bottom
    const hw = halfWidthAt(E, yB) + 8;                   // band 8 px wider than the head at that height
    add("hatCrown", apAll(hd, [[E.cx - hw + 10, yB - 30], ...arc({ cx: E.cx, cy: yB - 30, rx: hw - 10, ry: 70 }, 180, 360, 0, 24), [E.cx + hw - 10, yB - 30]]), hc, true);
    add("hatBand", apAll(hd, roundRect(E.cx - hw, yB - 34, hw * 2, 34, 14)), "#f4f1ea");
    add("hatVisor", apAll(hd, roundRect(E.cx - hw + 6, yB - 8, hw * 2 + 14, 14, 7)), INK);
    add("hatBadge", apAll(hd, ellipsePoly({ cx: E.cx, cy: yB - 52, rx: 13, ry: 13 }, 20)), "#f2c14e");
    hatBase = [E.cx, yB];
    check("captain hat sits on the head", hw - 8 > 0, `band ${(hw * 2).toFixed(0)} px over a head ${(halfWidthAt(E, yB) * 2).toFixed(0)} px wide`);
  }
  const headTop: Pt = [E.cx, E.cy - E.ry];

  // front arm last, so it is in front of the body
  parts.push(...armParts(AR, "armR"));

  // ---------------- self checks: joints are inside the shapes they join
  check("both hands visible", farForward || !pointInPoly(AL.h, torsoUp), "the far hand is not hidden behind the torso");
  check("knees bend forward", knees.every((k, i) => { const h = hipW(i ? hipR : hipL), a = ankles[i];
    return (a[0] - h[0]) * (k[1] - h[1]) - (a[1] - h[1]) * (k[0] - h[0]) <= 0.5; }), "each knee in front of its hip-ankle line");
  check("shoulders inside the torso", pointInPoly(sL, torsoPoly) && pointInPoly(sR, torsoPoly), "both shoulder joints inside the torso outline");
  const torsoW = apAll(up, torsoPoly);
  check("hips under the torso", legTops.flat().every((p) => pointInPoly(p, torsoW)), "leg tops hidden by the (leaning) torso");
  check("feet flat on the floor", legs > 0 || ankles.every((a) => Math.abs(a[1] - ANKLE_Y) < 0.5), "standing feet planted at floor height");
  check("neck joins head and torso (moving)", pointInPoly(ap(hd, neckTop), apAll(hd, facePoly)), "neck top inside the turned head");
  check("neck joins head and torso", pointInPoly(neckTop, facePoly) && pointInPoly(neckBot, torsoPoly), "neck ends inside both");

  const anchors: Record<string, Pt> = {
    shoulderL: AL.s, shoulderR: AR.s, elbowL: AL.e, elbowR: AR.e, handL: AL.h, handR: AR.h,
    hipL: hipW(hipL), hipR: hipW(hipR), kneeL: knees[0], kneeR: knees[1], ankleL: ankles[0], ankleR: ankles[1],
    neckTop: ap(hd, neckTop), neckBot: ap(up, neckBot),
    mouth: ap(hd, mc), headCentre: ap(up, [E.cx, E.cy]), headTop: ap(up, headTop), ...(hatBase ? { hatBase: ap(up, hatBase) } : {}),
  };
  const outline: Pt[] = [...apAll(hd, facePoly), ...apAll(up, torsoPoly), anchors.handL, anchors.handR, ...ankles, [-60, 0], [60, 0]];
  check("no ears on any character", !parts.some((p) => /^ear/i.test(p.id)), "Mitch 2026-12-28: never draw ears");
  return { parts, anchors, outline, face: apAll(hd, facePoly), upper: [...apAll(hd, facePoly), ...apAll(up, torsoPoly)], holdR: AR.frame, checks, local: anchors, body: [...body, ...capsule(AL.s, AL.e, LIMB_R), ...capsule(AL.e, AL.h, LIMB_R), ...capsule(AR.s, AR.e, LIMB_R), ...capsule(AR.e, AR.h, LIMB_R)] };
}

/** Bone lengths that must never change between frames (checked by tools/validate.ts for drift). */
export const BONES: [string, string][] = [
  ["shoulderL", "elbowL"], ["elbowL", "handL"], ["shoulderR", "elbowR"], ["elbowR", "handR"],
  ["hipL", "kneeL"], ["kneeL", "ankleL"], ["hipR", "kneeR"], ["kneeR", "ankleR"], ["neckTop", "headCentre"], ["shoulderL", "shoulderR"],
];
export const HEAD_GEOM = HEAD;
export const identity = I;
export { halfWidthAt };
