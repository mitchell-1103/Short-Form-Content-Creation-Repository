// bedtime/tools/validate.mjs <story>
// Automatic visual checks on every sampled frame (every 8th frame = 0.27 s), measured on what is really drawn: each person,
// face, prop and caption registers its world-space outline, joints and rig self-checks while validation is on.
//   errors (fail the render): a rig part off its anchor or outline (beard, ear, hat, neck, shoulders, hips), a joint that
//     drifts (bone length changes between frames), a face cut off by the frame or outside the safe zone, a caption over a face
//   warnings: a prop or person partly cut off by the frame, two faces overlapping, a shot that leaves the safe area mostly
//     empty
// Auto-correction: for every camera scene it fits the shot (zoom about the subjects, then the smallest pan) so faces sit
// inside the safe zone and clear of the captions, nothing is cut off, and the subjects fill the safe area. The correction
// is written to stories/<story>/framing.json, the frames are measured again, and the render is refused if errors remain.
import fs from "fs";
import { collectFrames } from "./collect.mjs";

const id = process.argv[2];
if (!id) { console.error("usage: node tools/validate.mjs <story>"); process.exit(2); }
const W = 1080, H = 1920;
const SAFE = { left: 65, top: 250, right: 1080 - 151, bottom: 1920 - 538 };
const EVERY = Number(process.env.EVERY || 8);
const ZOOM = [0.85, 1.3];           // total correction allowed (backdrops bleed 420 px, so 0.85 never shows an edge)
const FILL = { h: 0.62, w: 0.72 };   // subjects should span 62 % of the safe height or 72 % of its width
const BAND = 0.3;                    // most of a shot may not leave an empty band over 30 % of the safe height
const framingPath = `stories/${id}/framing.json`;

const B = {
  union: (bs) => bs.length ? bs.reduce((a, b) => ({ x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1) })) : null,
  overlap: (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0)),
  area: (b) => Math.max(0, b.x1 - b.x0) * Math.max(0, b.y1 - b.y0),
  w: (b) => b.x1 - b.x0, h: (b) => b.y1 - b.y0,
};
const mul = (m, n) => [m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1], m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
  m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5]];
const fmt = (b) => `${Math.round(b.x0)},${Math.round(b.y0)} to ${Math.round(b.x1)},${Math.round(b.y1)}`;

function measure(frames, fps) {
  const errors = [], warnings = [];
  const say = (list, scene, frame, msg) => list.push({ scene, t: +(frame / fps).toFixed(2), msg });
  const bones = new Map();
  const scenes = new Map();
  const BONES = [["shoulderL", "elbowL"], ["elbowL", "handL"], ["shoulderR", "elbowR"], ["elbowR", "handR"],
    ["hipL", "kneeL"], ["kneeL", "ankleL"], ["hipR", "kneeR"], ["kneeR", "ankleR"], ["neckTop", "headCentre"], ["shoulderL", "shoulderR"]];
  for (const { frame, scene, recs } of frames) {
    const s = scenes.get(scene) ?? { cam: false, fill: FILL.h, subjects: [], wide: [], faces: [], uppers: [], caps: [], bands: [] };
    scenes.set(scene, s);
    const faces = recs.filter((r) => r.kind === "face" && r.box);
    const uppers = recs.filter((r) => r.kind === "upper" && r.box);
    const caps = recs.filter((r) => r.kind === "caption" && r.box);
    const cam = recs.find((r) => r.kind === "check" && r.id === "cam");
    if (cam) { s.cam = true; if (cam.meta?.fill) { s.fill = cam.meta.fill; s.fillHeight = true; } }
    for (const r of recs) {
      if (r.kind === "actor") {
        for (const c of r.checks ?? []) if (!c.ok) say(errors, scene, frame, `${r.id}: ${c.name} failed (${c.detail})`);
        const loc = r.meta?.local;                  // rig-space joints: a turn's squash is not drift
        const k = loc ? 1 : r.meta?.scale || 1;
        for (const [a, b] of BONES) {
          const p = (loc ?? r.anchors)?.[a], q = (loc ?? r.anchors)?.[b];
          if (!p || !q) continue;
          const len = Math.hypot(p[0] - q[0], p[1] - q[1]) / k, key = `${scene}|${r.id}|${a}-${b}`;
          const first = bones.get(key);
          if (first === undefined) bones.set(key, len);
          else if (Math.abs(first - len) > 1) say(errors, scene, frame, `${r.id}: ${a} to ${b} drifted ${(len - first).toFixed(1)} px`);
        }
      }
      if ((r.kind === "actor" || r.kind === "prop") && r.box) {
        // "bleed" subjects (a water surface, a horizon) run past the frame on purpose: they count for height only
        if (r.meta?.backdrop) continue;             // part of the room, not of the action: it never steers the framing
        if (r.meta?.bleed) { s.wide.push(r.box); continue; }
        s.subjects.push(r.box);
        const vis = B.overlap(r.box, { x0: 0, y0: 0, x1: W, y1: H }) / Math.max(1, B.area(r.box));
        if (vis < 0.8 && vis > 0) say(warnings, scene, frame, `${r.id} is ${Math.round((1 - vis) * 100)}% outside the frame`);
      }
    }
    for (const f of faces) {
      s.faces.push(f.box);
      const b = f.box;
      if (b.x0 < 0 || b.y0 < 0 || b.x1 > W || b.y1 > H) say(errors, scene, frame, `${f.id} cut off by the frame (${fmt(b)})`);
      else if (b.x0 < SAFE.left - 4 || b.y0 < SAFE.top - 4 || b.x1 > SAFE.right + 4 || b.y1 > SAFE.bottom + 4)
        say(errors, scene, frame, `${f.id} outside the safe zone (${fmt(b)})`);
      for (const c of caps) if (B.overlap(b, c.box) > 0) say(errors, scene, frame, `caption covers ${f.id}`);
    }
    for (const u of uppers) {
      s.uppers.push(u.box);
      for (const c of caps) if (B.overlap(u.box, c.box) > 0.04 * B.area(c.box)) say(errors, scene, frame, `caption covers ${u.id}`);
    }
    // Text labels stay clean (Mitch, 2026-12-28: a dotted line ran through the "3 DAYS" label): nothing registered may
    // cross a label, and a label sits fully inside the safe zone. Labels are drawn only by the shared Chip/Meter/question.
    const labels = recs.filter((r) => r.kind === "label" && r.box);
    const others = recs.filter((r) => ["actor", "prop", "face", "upper", "caption", "label"].includes(r.kind) && r.box);
    for (const l of labels) {
      const b = l.box;
      if (b.x0 < SAFE.left - 4 || b.y0 < SAFE.top - 4 || b.x1 > SAFE.right + 4 || b.y1 > SAFE.bottom + 4)
        say(errors, scene, frame, `label ${l.id} outside the safe zone (${fmt(b)})`);
      for (const o of others) if (o !== l && B.overlap(b, o.box) > 0.02 * B.area(b)) say(errors, scene, frame, `${o.id} crosses label ${l.id}`);
    }
    // Grips (Mitch, 2026-12-28): a hand that holds or touches something stays on it.
    for (const g of recs.filter((r) => r.kind === "grip" && r.box)) {
      const a = recs.find((r) => r.kind === "actor" && r.id === g.meta?.actor);
      const h = a?.anchors?.[g.meta?.hand];
      if (!h) continue;
      const c = [(g.box.x0 + g.box.x1) / 2, (g.box.y0 + g.box.y1) / 2];
      const d = Math.hypot(h[0] - c[0], h[1] - c[1]);
      if (d > 16) say(errors, scene, frame, `${g.id} is ${d.toFixed(0)} px off what it holds`);
    }
    // Contact (Mitch, 2026-12-28, every object): a body resting on a surface touches it, with no gap and no overlap.
    for (const rr of recs.filter((r) => r.kind === "rests" && r.meta?.wpts)) {
      const sf = recs.find((r) => r.kind === "surface" && r.id === rr.meta.on && r.meta?.wpts);
      if (!sf) { say(errors, scene, frame, `${rr.id}: rests on ${rr.meta.on}, which is not drawn`); continue; }
      const line = [...sf.meta.wpts].sort((p, q) => p[0] - q[0]);
      const surfY = (x) => { for (let i = 1; i < line.length; i++) if (x <= line[i][0]) { const [a, b] = [line[i - 1], line[i]]; return a[1] + (b[1] - a[1]) * ((x - a[0]) / Math.max(1e-6, b[0] - a[0])); } return null; };
      const low = new Map();
      for (const [x, y] of rr.meta.wpts) { const k = Math.round(x / 8); if (!low.has(k) || y > low.get(k)[1]) low.set(k, [x, y]); }
      let minGap = Infinity, worst = Infinity;
      for (const [x, y] of low.values()) { if (x < line[0][0] + 8 || x > line[line.length - 1][0] - 8) continue; /* the steep ends of a support are its sides */ const sy = surfY(x); if (sy === null) continue; const gap = sy - y; minGap = Math.min(minGap, Math.abs(gap)); worst = Math.min(worst, gap); }
      if (minGap === Infinity) say(errors, scene, frame, `${rr.id}: not over ${rr.meta.on}`);
      else if (worst < -4) say(errors, scene, frame, `${rr.id} sinks ${(-worst).toFixed(0)} px into ${rr.meta.on}`);
      else if (minGap > 4) say(errors, scene, frame, `${rr.id} floats ${minGap.toFixed(0)} px above ${rr.meta.on}`);
    }
    for (let i = 0; i < faces.length; i++) for (let j = i + 1; j < faces.length; j++) {
      const o = B.overlap(faces[i].box, faces[j].box), small = Math.min(B.area(faces[i].box), B.area(faces[j].box));
      if (o > 0.25 * small) say(warnings, scene, frame, `${faces[i].id} and ${faces[j].id} overlap`);
    }
    for (const c of caps) s.caps.push(c.box);
    // the tallest empty horizontal band of the safe area (nothing registered in it), from the safe top to the captions
    const capTop = Math.min(...caps.map((c) => c.box.y0), SAFE.bottom);
    const spans = recs.filter((r) => (r.kind === "actor" || r.kind === "prop" || r.kind === "label") && r.box).map((r) => [Math.max(SAFE.top, r.box.y0), Math.min(capTop, r.box.y1)])
      .filter(([a, b]) => b > a).sort((a, b) => a[0] - b[0]);
    if (spans.length) {
      let y = SAFE.top, gap = 0;
      for (const [a, b] of spans) { gap = Math.max(gap, a - y); y = Math.max(y, b); }
      gap = Math.max(gap, capTop - y);
      s.bands.push({ frame, gap: gap / (capTop - SAFE.top) });
    }
  }
  for (const [scene, s] of scenes) {
    const U = B.union([...s.subjects, ...s.wide]);
    if (!U || !s.cam) continue;
    const capTop = Math.min(...s.caps.map((c) => c.y0), SAFE.bottom);
    const Uy = { ...U, ...(s.subjects.length ? { x0: B.union(s.subjects).x0, x1: B.union(s.subjects).x1 } : {}) };
    if (B.h(Uy) < s.fill * (capTop - SAFE.top) * 0.95 && B.w(Uy) < FILL.w * (SAFE.right - SAFE.left))
      say(warnings, scene, 0, `subjects fill only ${fmt(Uy)} of the safe area`);
    const mid = s.bands.slice().sort((a, b) => a.gap - b.gap)[Math.floor(s.bands.length / 2)];
    s.band = mid?.gap ?? 0;
    if (mid && mid.gap > BAND) say(warnings, scene, mid.frame, `an empty band ${Math.round(mid.gap * 100)}% of the safe height for most of the shot`);
  }
  return { errors, warnings, scenes };
}

/** The framing fix for one camera scene, as a matrix applied on top of its current framing (screen space). */
function fit(s, cur = [1, 0, 0, 1, 0, 0]) {
  const all = B.union([...s.subjects, ...s.wide]), F = B.union(s.faces), Up = B.union(s.uppers);
  if (!all) return null;
  const core = B.union(s.subjects) ?? all;       // horizontal extent ignores bleed subjects
  const U = { x0: core.x0, x1: core.x1, y0: all.y0, y1: all.y1 };
  const capTop = Math.min(...s.caps.map((c) => c.y0), SAFE.bottom);
  const box = { x0: SAFE.left + 8, y0: SAFE.top + 10, x1: SAFE.right - 8, y1: capTop - 14 };
  let k = 1;
  // fill: zoom in when the subjects leave most of the safe area empty
  // people: fill either way is enough; a scene that asks for a fill (a diagram) wants that share of the height
  const hK = (s.fill * (box.y1 - box.y0)) / B.h(U), wK = (FILL.w * (box.x1 - box.x0)) / B.w(U);
  const fillK = s.fillHeight ? hK : Math.min(hK, wK);
  if (fillK > 1) k = fillK;
  if (s.band > BAND) k = Math.max(k, (1 - BAND + 0.02) / (1 - s.band));   // close most of the empty band
  k = Math.min(k, ZOOM[1] / cur[0]);                                       // the total zoom stays inside its limits
  // never zoom so far that faces or subjects can no longer fit
  if (F) k = Math.min(k, (box.y1 - box.y0) / B.h(F), (box.x1 - box.x0) / B.w(F));
  if (Up) k = Math.min(k, (box.y1 - box.y0) / B.h(Up));
  k = Math.min(k, (W - 16) / B.w(U));
  k = Math.max(k, ZOOM[0] / cur[0]);
  const c = [(U.x0 + U.x1) / 2, F ? (F.y0 + F.y1) / 2 : (U.y0 + U.y1) / 2];
  const S = (b) => ({ x0: c[0] + (b.x0 - c[0]) * k, x1: c[0] + (b.x1 - c[0]) * k, y0: c[1] + (b.y0 - c[1]) * k, y1: c[1] + (b.y1 - c[1]) * k });
  const u = S(U), f = F ? S(F) : null, up = Up ? S(Up) : null;
  // smallest pan that brings the faces inside the box and the subjects inside the frame
  const shift = (lo, hi, a0, a1) => (a1 - a0 > hi - lo ? (lo + hi) / 2 - (a0 + a1) / 2 : a0 < lo ? lo - a0 : a1 > hi ? hi - a1 : 0);
  let dx = F ? shift(8, W - 8, u.x0, u.x1) : shift(box.x0, box.x1, u.x0, u.x1), dy = 0;
  if (f) {
    dx += shift(box.x0, box.x1, f.x0 + dx, f.x1 + dx);
    dy = shift(box.y0, box.y1, f.y0, f.y1);
    if (up && up.y1 + dy > box.y1) dy = Math.max(box.y0 - f.y0, box.y1 - up.y1);   // heads and bodies stay above the captions
  } else {
    dy = shift(box.y0, box.y1, u.y0, u.y1);   // key visuals inside the safe zone and above the captions
  }
  if (Math.abs(k - 1) < 0.01 && Math.abs(dx) < 2 && Math.abs(dy) < 2) return null;
  // D = T(c + d) S(k) T(-c)
  return [k, 0, 0, k, c[0] + dx - k * c[0], c[1] + dy - k * c[1]];
}

// ---------------------------------------------------------------- actions meet their effects (Mitch, 2026-12-28, permanent)
// Every action registers its working point, its target, the moment they meet and how far the effect has come. Around that
// moment every single frame is measured. Errors: the tool is off the target when it should touch it, the effect starts
// before the contact or long after it, or a cut, bite, pour or splash happens in a scene where nothing did it.
const TOUCH = 14, EFFECT_WAIT = 0.2;
const actFrames = (frames, fps) => {
  const out = [];
  for (const { recs } of frames) for (const r of recs) if (r.kind === "act") {
    const f = Math.round(r.meta.at * fps);
    for (let k = -2; k <= Math.ceil(EFFECT_WAIT * fps) + 1; k++) out.push(f + k);
  }
  return out;
};
function measureActs(frames, fps) {
  const errors = [], happened = new Map(), acts = new Map();
  const say = (scene, frame, msg) => errors.push({ scene, t: +(frame / fps).toFixed(2), msg });
  for (const { frame, scene, recs } of frames) {
    for (const r of recs) {
      if (r.kind === "act") {
        const { t, at, until, k, effect, scale, wpts } = r.meta, [tool, target] = wpts;
        const a = acts.get(`${scene}|${r.id}`) ?? { scene, frame, id: r.id, effect, met: false, started: false, seen: -1, at };
        acts.set(`${scene}|${r.id}`, a);
        a.seen = Math.max(a.seen, t);
        if (t < at - 0.5 / fps && k > 0.02) say(scene, frame, `${r.id}: the ${effect} starts ${(at - t).toFixed(2)} s before anything touches it`);
        if (t >= at && t <= until) {
          a.met = true;
          const d = Math.hypot(tool[0] - target[0], tool[1] - target[1]) / (scale || 1);
          if (d > TOUCH) say(scene, frame, `${r.id}: ${d.toFixed(0)} px away from where the ${effect} happens`);
        }
        if (k > 0) a.started = true;
        else if (t > at + EFFECT_WAIT) say(scene, frame, `${r.id}: the ${effect} still has not started ${EFFECT_WAIT} s after contact`);
      }
      if (r.kind === "effect") {
        const key = `${scene}|${r.id}`, k = r.meta.k, h = happened.get(key) ?? { scene, frame, id: r.id, lo: 1, hi: 0 };
        h.hi = Math.max(h.hi, k);
        happened.set(key, h);
      }
    }
    // the most advanced one per frame, so a scene that starts with an already cut lime is not a cut happening
    for (const [key, h] of happened) if (h.scene === scene) {
      const ks = recs.filter((r) => r.kind === "effect" && r.id === h.id).map((r) => r.meta.k);
      if (ks.length) h.lo = Math.min(h.lo, h.id === "pour" || h.id === "splash" ? 0 : Math.max(...ks));
    }
  }
  for (const a of acts.values()) if (!a.met && a.seen > a.at) say(a.scene, a.frame, `${a.id}: never touches its target`);
  for (const h of happened.values()) if (h.hi - h.lo > 0.05 && ![...acts.values()].some((a) => a.scene === h.scene && a.effect === h.id))
    say(h.scene, h.frame, `a ${h.id} happens with no action doing it: pose it from its target with remotion/action.tsx (<Act>)`);
  return { errors, count: acts.size };
}

const framing = fs.existsSync(framingPath) ? JSON.parse(fs.readFileSync(framingPath, "utf8")) : {};
let result, first;
for (let pass = 1; pass <= 3; pass++) {
  const { fps, frames } = await collectFrames(id, { every: EVERY, moments: actFrames });
  // the framing is measured on the even sample; the actions on every frame around their moment as well
  result = measure(frames.filter((f) => f.frame % EVERY === 0), fps);
  const acts = measureActs(frames, fps);
  result.errors.push(...acts.errors, ...measure(frames.filter((f) => f.frame % EVERY !== 0), fps).errors.filter((e) => !/safe zone|cut off|caption/.test(e.msg)));
  console.log(`actions: ${acts.count} checked frame by frame at their moment of contact, ${acts.errors.length} errors`);
  first ??= result;
  let changed = 0;
  if (pass < 3) for (const [scene, s] of result.scenes) {
    if (!s.cam) continue;
    const cur = framing[scene] ?? [1, 0, 0, 1, 0, 0];
    const d = fit(s, cur);
    if (!d) continue;
    let next = mul(d, cur);
    const z = Math.min(ZOOM[1], Math.max(ZOOM[0], next[0]));
    if (z !== next[0]) next = [z, 0, 0, z, next[4] * (z / next[0]) + (W / 2) * (1 - z / next[0]), next[5] * (z / next[0]) + (H / 2) * (1 - z / next[0])];
    framing[scene] = next.map((v) => +v.toFixed(4));
    changed++;
  }
  console.log(`pass ${pass}: ${frames.length} frames, ${result.errors.length} errors, ${result.warnings.length} warnings, ${changed} shots reframed`);
  if (!changed) break;
  fs.writeFileSync(framingPath, JSON.stringify(framing, null, 1) + "\n");
}

const group = (list) => {
  const m = new Map();
  for (const e of list) { const k = `scene ${e.scene}: ${e.msg.replace(/\(.*\)/, "").replace(/-?\d+(\.\d+)? px/, "N px").replace(/\d+%/, "N%")}`; if (!m.has(k)) m.set(k, e); }
  return [...m.values()];
};
if (first !== result) for (const e of group(first.errors)) console.log(`fixed   scene ${e.scene} at ${e.t}s: ${e.msg}`);
const errs = group(result.errors), warns = group(result.warnings);
fs.mkdirSync(`out/${id}`, { recursive: true });
fs.writeFileSync(`out/${id}/validate.json`, JSON.stringify({ errors: result.errors, warnings: result.warnings, framing }, null, 1));
for (const e of errs) console.log(`ERROR   scene ${e.scene} at ${e.t}s: ${e.msg}`);
for (const w of warns) console.log(`warning scene ${w.scene} at ${w.t}s: ${w.msg}`);
console.log(errs.length ? `validate: ${errs.length} kinds of error, render refused` : `validate: passed (${warns.length} warnings)`);
process.exit(errs.length ? 1 : 0);
