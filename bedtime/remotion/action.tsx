// Actions that meet their effects (Mitch, 2026-12-28, PERMANENT, every video, every action): "she does the cutting motion in
// one place and then the fruit slices in half in another place. Actions need to actually line up with other effects."
// The rule in code: an action is posed FROM its target, never next to it. The working point of the thing that acts (a
// knife's tip, an axe's edge, a cup's lip, a barrel's lip, the teeth) is placed on the target, the hands are solved from
// where that puts the handle, and the effect starts from that same point at the same instant. Each action registers what
// it does with <Act>, and tools/validate.mjs refuses the render when the two miss each other in place or in time, or
// when an effect (a cut, a bite, a pour, a splash) happens in a scene where nothing did it.
import React from "react";
import { Mat, Pt, ap, chain, rot, sc, tr } from "./geom";
import { Reg, clamp, ease, lerp, PAL } from "./art";

/** The point of each tool that does the work, in the tool's own space. */
export const WORK = {
  knifeTip: [2, -158] as Pt,
  axeEdge: [79, -132] as Pt,
  cupLip: [34, -60] as Pt,
};

/** Places a tool so its working point sits exactly on `target`, turned r degrees and scaled s. Hands then go to
 *  ap(matrix, [0, 0]) (the grip) or any other point of the handle: contact and grip can never disagree. */
export const workAt = (work: Pt, target: Pt, r: number, s = 1): Mat =>
  chain(tr(target[0], target[1]), rot(r), sc(s), tr(-work[0], -work[1]));

/** A stroke that lands exactly at time T: 1 = fully raised, 0 = in contact. It winds up slowly and falls fast. */
export const strike = (t: number, T: number, { lift = 0.35, fall = 0.14, from = 0.5 } = {}) => {
  if (t >= T) return 0;
  const f = (t - (T - fall)) / fall;
  if (f > 0) return 1 - f * f;
  return lerp(from, 1, ease(clamp((t - (T - fall - lift)) / lift)));
};

/** One action and its effect. tool = the working point as drawn now, target = the spot the effect happens at, at = the
 *  moment of contact, until = how long they stay together, k = how far the effect has come (0 before contact). */
export const Act: React.FC<{ id: string; effect: string; t: number; at: number; until?: number; tool: Pt; target: Pt; k: number }> =
  ({ id, effect, t, at, until, tool, target, k }) => (
    <Reg kind="act" id={id} pts={[tool, target]} meta={{ keep: true, effect, t, at, until: until ?? at + 0.05, k }} />
  );

// ---------------------------------------------------------------- things that fall
const G = 2600;                                                        // px / s2: a stylised, readable fall
/** How long something takes to fall h px. */
export const fallTime = (h: number) => Math.sqrt((2 * Math.max(0, h)) / G);
/** An opening or a surface that catches what is poured: from x0 to x1 at height y. */
export type Catch = { x0: number; x1: number; y: number };

const Rings: React.FC<{ x: number; y: number; t: number; color: string; s?: number }> = ({ x, y, t, color, s = 1 }) => (
  <>
    {[0, 1].map((k) => { const p = (t * 1.3 + k / 2) % 1; return <ellipse key={k} cx={x} cy={y} rx={(8 + 34 * p) * s} ry={(2 + 7 * p) * s} fill="none" stroke={color} strokeWidth={3} opacity={0.8 * (1 - p)} />; })}
  </>
);

/** A liquid poured from a real lip into something: it leaves the lip at time `at`, falls straight down with gravity,
 *  thins as it speeds up, and ripples where it lands. It registers itself, so a pour that misses its target fails. */
export const Pour: React.FC<{ id: string; from: Pt; into: Catch; t: number; at: number; width?: number; color?: string; light?: string; ring?: number }> =
  ({ id, from, into, t, at, width = 24, color = PAL.oil2, light = "#ffe9a6", ring = 1 }) => {
  const T = at + fallTime(into.y - from[1]);
  const land: Pt = [from[0], into.y];
  const target: Pt = [clamp(land[0], into.x0, into.x1), into.y];
  const act = <Act id={id} effect="pour" t={t} at={T} until={T + 0.6} tool={land} target={target} k={clamp((t - T) / 0.1)} />;
  if (t <= at) return act;
  const y1 = Math.min(into.y, from[1] + 0.5 * G * (t - at) ** 2);
  const n = 10, L: Pt[] = [], R: Pt[] = [];
  for (let i = 0; i <= n; i++) {
    const u = i / n, y = lerp(from[1] - 4, y1, u), fall = (y - from[1]) / Math.max(1, into.y - from[1]);
    const w = (width * (1 - 0.45 * Math.sqrt(clamp(fall)))) / 2, sway = Math.sin(t * 13 - y * 0.04) * 1.6 * fall;
    L.push([from[0] - w + sway, y]); R.push([from[0] + w + sway, y]);
  }
  const d = "M " + [...L, ...R.reverse()].map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" L ") + " Z";
  return (
    <g>
      {act}
      <Reg kind="effect" id="pour" meta={{ k: 1 }} />
      <path d={d} fill={color} stroke={color} strokeWidth={4} strokeLinejoin="round" />
      <path d={"M " + L.map((p) => `${(p[0] + width * 0.28).toFixed(1)} ${p[1].toFixed(1)}`).join(" L ")} stroke={light} strokeWidth={Math.max(2, width * 0.18)} fill="none" strokeLinecap="round" />
      {t >= T && <Rings x={from[0]} y={into.y} t={t} color={light} s={ring} />}
    </g>
  );
};

/** Drops squeezed out of something (a lime): each leaves its own source point and falls into the target below it. */
export const Drops: React.FC<{ id: string; from: Pt[]; into: Catch; t: number; at: number; every?: number; color?: string; r?: number }> =
  ({ id, from, into, t, at, every = 0.24, color = "#d8f08a", r = 7 }) => {
  const mid: Pt = [from.reduce((a, p) => a + p[0], 0) / from.length, from.reduce((a, p) => a + p[1], 0) / from.length];
  const worst = from.map((p) => p[0]).sort((a, b) => Math.abs(b - clamp(b, into.x0, into.x1)) - Math.abs(a - clamp(a, into.x0, into.x1)))[0];
  const T = at + fallTime(into.y - mid[1]);
  return (
    <g>
      <Act id={id} effect="pour" t={t} at={T} until={T + 0.6} tool={[worst, into.y]} target={[clamp(worst, into.x0, into.x1), into.y]} k={clamp((t - T) / 0.1)} />
      {t > at && <Reg kind="effect" id="pour" meta={{ k: 1 }} />}
      {from.map(([x, y], i) => {
        const ft = fallTime(into.y - y), out = [];
        const n = Math.floor((t - at - (i * every) / from.length) / every);
        for (let j = Math.max(0, n - 4); j <= n; j++) {
          const age = t - at - (i * every) / from.length - j * every;
          if (age < 0) continue;
          if (age < ft) { const v = age / ft; out.push(<path key={j} d={`M ${x} ${y + 0.5 * G * age * age - r * (1.3 + v)} Q ${x + r} ${y + 0.5 * G * age * age} ${x} ${y + 0.5 * G * age * age + r} Q ${x - r} ${y + 0.5 * G * age * age} ${x} ${y + 0.5 * G * age * age - r * (1.3 + v)} Z`} fill={color} stroke="#a9d14a" strokeWidth={1.5} />); }
          else if (age < ft + 0.35) { const p = (age - ft) / 0.35; out.push(<ellipse key={j} cx={x} cy={into.y} rx={4 + 18 * p} ry={1 + 4 * p} fill="none" stroke={color} strokeWidth={3} opacity={1 - p} />); }
        }
        return <g key={i}>{out}</g>;
      })}
    </g>
  );
};

/** Where a thrown thing is: it leaves `from` at T0 and lands on `to` at T1, along a parabola `high` px above the line. */
export const thrown = (t: number, T0: number, from: Pt, T1: number, to: Pt, high: number): Pt => {
  const u = clamp((t - T0) / Math.max(0.01, T1 - T0));
  return [lerp(from[0], to[0], u), lerp(from[1], to[1], u) - 4 * high * u * (1 - u)];
};

/** Water thrown up where something lands, at the moment it lands: a crown of drops falling back, and rings spreading. */
export const Splash: React.FC<{ id: string; x: number; y: number; t: number; at: number; tool: Pt; s?: number }> = ({ id, x, y, t, at, tool, s = 1 }) => {
  const a = t - at, p = clamp(a / 0.9);
  return (
    <g>
      <Act id={id} effect="splash" t={t} at={at} tool={tool} target={[x, y]} k={clamp(a / 0.1)} />
      {a > 0 && p < 1 && (
        <g>
          <Reg kind="effect" id="splash" meta={{ k: 1 }} />
          {[0, 0.18, 0.36].map((d, k) => { const q = clamp((p - d) / (1 - d)); return q > 0 ? <ellipse key={k} cx={x} cy={y} rx={(20 + 150 * q) * s} ry={(5 + 26 * q) * s} fill="none" stroke="#eef9f8" strokeWidth={5 * (1 - q) + 1} opacity={0.9 * (1 - q)} /> : null; })}
          {/* the crown: a ragged sheet of water that jumps up and drops back */}
          {p < 0.6 && (() => { const h = Math.sin((p / 0.6) * Math.PI) * 120 * s, w = (40 + 70 * p) * s; return <path d={`M ${x - w} ${y} Q ${x - w * 1.25} ${y - h * 0.5} ${x - w * 1.1} ${y - h * 0.8} Q ${x - w * 0.6} ${y - h * 0.45} ${x - w * 0.35} ${y - h} Q ${x} ${y - h * 0.5} ${x + w * 0.4} ${y - h * 1.05} Q ${x + w * 0.65} ${y - h * 0.45} ${x + w * 1.15} ${y - h * 0.75} Q ${x + w * 1.2} ${y - h * 0.4} ${x + w} ${y} Q ${x} ${y + 14 * s} ${x - w} ${y} Z`} fill="#dff3f1" opacity={0.9} />; })()}
          {[-1, -0.6, -0.25, 0.15, 0.5, 0.9].map((v, k) => {
            const dy = -(620 + (k % 3) * 130) * s * a + 0.5 * G * 0.75 * s * a * a;
            return dy < 6 ? <circle key={k} cx={x + v * 190 * s * a * 1.6} cy={y + dy} r={(9 - (k % 3) * 2) * s} fill="#eef9f8" /> : null;
          })}
        </g>
      )}
    </g>
  );
};

/** A barrel tipped over its lower right edge, which stays on `pivot` (a rail, a step): its lip, and the two spots at its
 *  low left side where hands lift it, all from one matrix. */
export const tipBarrel = (pivot: Pt, r: number, s = 1) => {
  const m = chain(tr(pivot[0], pivot[1]), rot(r), sc(s), tr(-70, -100));
  return { m, lip: ap(m, [68, -100]), handR: ap(m, [-84, 30]), handL: ap(m, [-68, 92]) };
};

/** Hands and body of someone climbing a ladder, rung by rung: `steps` rungs climbed so far. One hand moves to a new rung
 *  while the other holds, and the feet stand on a rung between steps. rung(n) gives the height of the n-th rung up. */
export const climb = (steps: number, x: number, rung: (n: number) => number, handsUp: number) => {
  const n = Math.floor(steps), f = steps - n, u = ease(clamp(f / 0.7));
  const y = lerp(rung(n), rung(n + 1), u);
  const held = (k: number, first: boolean) => handsUp + (first ? 0 : 1) + 2 * Math.floor((k + (first ? 1 : 0)) / 2);
  const hand = (first: boolean): Pt => {
    const a = held(n, first), b = held(n + 1, first), v = ease(clamp(f / 0.45));
    return [x + (first ? 52 : -52) + (a !== b ? Math.sin(v * Math.PI) * 14 : 0), lerp(rung(a), rung(b), v) + 7];
  };
  return { y, handR: hand(true), handL: hand(false), bend: Math.sin(clamp(f / 0.7) * Math.PI) * 26 };
};
