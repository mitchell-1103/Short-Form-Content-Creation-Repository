// Flat-vector art kit for the bedtime shorts: everything is drawn in SVG from code (no stock art, no copied characters).
// Coordinates are in a 1080x1920 frame. Every piece takes `t` (seconds) so it can move on its own.
import React from "react";
import { Mat, Pt, chain, tr, rot, sc, ap, pathOf } from "./geom";
const rotM = rot;
import { Group, useRegister, Rec } from "./stage";
/** Registers a drawn thing's outline (local points) for the automatic checks; draws nothing. */
export const Reg: React.FC<{ kind: Rec["kind"]; id: string; pts: Pt[]; meta?: Rec["meta"] }> = (p) => { useRegister(p); return null; };
import { rigPerson, Look, Mood } from "./rig";

export const W = 1080, H = 1920;
// Platform safe zone (templates/brand.json of Mitch's shorts repo): top 13 %, bottom 28 %, left 6 %, right 14 %.
export const SAFE = { top: 250, bottom: 1920 - 538, left: 65, right: 1080 - 151 };
export const CX = (SAFE.left + SAFE.right) / 2; // centred column inside the safe zone
/** Every backdrop extends this far past the frame, so automatic framing (tools/validate.mjs) can zoom out or pan freely. */
export const BLEED = 420;

export const PAL = {
  ink: "#26304a",
  stormSky: "#24324f", stormSky2: "#2f4266", stormCloud: "#3c5178", stormSea: "#1f4f6e", stormSea2: "#173d57",
  foam: "#eef6f7",
  daySky: "#d9f0e6", daySky2: "#f7dfe3", sun: "#f8d77e", daySea: "#7cc7c0", daySea2: "#5aa9a8",
  oil: "#f2c14e", oil2: "#e0a52c",
  wood: "#a86b3c", wood2: "#7f4d2a", wood3: "#c98a52", sail: "#f6ecd8", sail2: "#e4d5b8",
  skin: "#f2c39b", skin2: "#e0a77c",
};

export const clamp = (x: number, a = 0, b = 1) => Math.max(a, Math.min(b, x));
export const ease = (x: number) => { const c = clamp(x); return c < 0.5 ? 4 * c * c * c : 1 - Math.pow(-2 * c + 2, 3) / 2; };
export const easeOut = (x: number) => 1 - Math.pow(1 - clamp(x), 3);
export const backOut = (x: number) => { const c = clamp(x), k = 1.70158; return 1 + (k + 1) * Math.pow(c - 1, 3) + k * Math.pow(c - 1, 2); };
/** 0 before a, 1 after a+d, eased in between */
export const step = (t: number, a: number, d = 0.35) => ease((t - a) / d);
export const pop = (t: number, a: number, d = 0.35) => backOut((t - a) / d);
export const lerp = (a: number, b: number, x: number) => a + (b - a) * x;

// ---------------------------------------------------------------- sky
export const Sky: React.FC<{ t: number; mood: "storm" | "dawn" | "calm"; flash?: number; rain?: number; sunY?: number }> =
  ({ t, mood, flash = 0, rain = 0, sunY = 520 }) => {
  const storm = mood === "storm";
  const top = storm ? PAL.stormSky : mood === "dawn" ? "#f6d6c8" : PAL.daySky;
  const mid = storm ? PAL.stormSky2 : mood === "dawn" ? "#fbe9c9" : PAL.daySky2;
  const clouds = storm
    ? [[120, 330, 1.3], [620, 270, 1.6], [880, 430, 1.1], [330, 520, 1.0], [980, 620, 0.8]]
    : [[150, 360, 0.9], [760, 300, 1.0], [520, 560, 0.7], [950, 520, 0.6]];
  return (
    <g>
      <rect x={-BLEED} y={-BLEED} width={W + 2 * BLEED} height={H + 2 * BLEED} fill={top} />
      <rect x={-BLEED} y={700} width={W + 2 * BLEED} height={H - 700 + BLEED} fill={mid} />
      {!storm && <circle cx={780} cy={sunY} r={150} fill={PAL.sun} />}
      {storm && <circle cx={820} cy={360} r={70} fill="#dfe6f3" opacity={0.25} />}
      {clouds.map(([x, y, s], i) => (
        <Cloud key={i} x={((x as number) + t * (storm ? 22 : 8) * (i % 2 ? 1 : 0.6)) % (1300 + 2 * BLEED) - 110 - BLEED} y={y as number} s={s as number}
          fill={storm ? PAL.stormCloud : "#ffffff"} />
      ))}
      {rain > 0 && <Rain t={t} amount={rain} />}
      {flash > 0 && <rect x={-BLEED} y={-BLEED} width={W + 2 * BLEED} height={H + 2 * BLEED} fill="#ffffff" opacity={flash * 0.55} />}
    </g>
  );
};

export const Cloud: React.FC<{ x: number; y: number; s: number; fill: string }> = ({ x, y, s, fill }) => (
  <g transform={`translate(${x} ${y}) scale(${s})`}>
    <rect x={-120} y={-10} width={260} height={56} rx={28} fill={fill} />
    <circle cx={-40} cy={-10} r={48} fill={fill} />
    <circle cx={40} cy={-30} r={62} fill={fill} />
  </g>
);

export const Rain: React.FC<{ t: number; amount: number }> = ({ t, amount }) => {
  const drops = [];
  for (let i = 0; i < 120; i++) {
    const x0 = ((i * 137.5) % (W + 2 * BLEED)) - BLEED, sp = 1500 + (i % 7) * 120;
    const y = ((i * 263 + t * sp) % (H + 200 + 2 * BLEED)) - 100 - BLEED;
    const x = x0 - (y * 0.18);
    drops.push(<line key={i} x1={x} y1={y} x2={x - 14} y2={y + 70} stroke="#bcd3ea" strokeWidth={4} strokeLinecap="round" opacity={0.55 * amount} />);
  }
  return <g>{drops}</g>;
};

// ---------------------------------------------------------------- sea
/** Layered sea. rough 0..1 sets the chop, smooth 0..1 is how much the oil has ironed the small ripples flat. */
export const Sea: React.FC<{ t: number; y: number; rough: number; smooth?: number; day?: boolean; oilGlow?: number; foamCut?: number }> =
  ({ t, y, rough, smooth = 0, day = false, oilGlow = 0, foamCut = 0 }) => {
  const layers = [0, 1, 2];
  const col = day ? [PAL.daySea, PAL.daySea2, "#4b9696"] : [PAL.stormSea, PAL.stormSea2, "#123247"];
  return (
    <g>
      {layers.map((k) => {
        const base = y + k * 120;
        const amp = (18 + rough * 70) * (1 - k * 0.15);
        const chop = (1 - smooth) * rough * 26;
        let d = `M ${-BLEED} ${H + BLEED} L ${-BLEED} ${base}`;
        const pts: [number, number][] = [];
        for (let x = -BLEED; x <= W + BLEED; x += 20) {
          const yy = base + Math.sin(x / 170 + t * (1.4 + k * 0.3) + k * 2) * amp
            + Math.sin(x / 47 + t * 3.1 + k) * chop;
          pts.push([x, yy]);
          d += ` L ${x} ${yy.toFixed(1)}`;
        }
        d += ` L ${W + BLEED} ${H + BLEED} Z`;
        const foam = k === 0 && rough * (1 - smooth) > 0.25 && foamCut < 1;
        return (
          <g key={k}>
            <path d={d} fill={col[k]} />
            {foam && pts.filter(([fx], i) => i % 9 === 4 && fx > -120 && fx < W + 120).map(([fx, fy], i) => (
              <g key={i} opacity={(1 - smooth) * (1 - foamCut)}>
                <ellipse cx={fx} cy={fy - 6} rx={46} ry={14} fill={PAL.foam} />
                <circle cx={fx - 26} cy={fy - 12} r={12} fill={PAL.foam} />
                <circle cx={fx + 20} cy={fy - 16} r={10} fill={PAL.foam} />
              </g>
            ))}
            {k === 0 && oilGlow > 0 && (
              <path d={pts.map(([px, py], i) => `${i ? "L" : "M"} ${px} ${py + 4}`).join(" ")} stroke={PAL.oil} strokeWidth={14}
                fill="none" opacity={0.75 * oilGlow} strokeLinecap="round" />
            )}
          </g>
        );
      })}
    </g>
  );
};

/** Height of the front sea layer at x (same formula as Sea) so boats and props sit on the water. */
export const seaY = (t: number, x: number, y: number, rough: number, smooth = 0) =>
  y + Math.sin(x / 170 + t * 1.4) * (18 + rough * 70) + Math.sin(x / 47 + t * 3.1) * (1 - smooth) * rough * 26;

// ---------------------------------------------------------------- ship
export const Ship: React.FC<{ x: number; y: number; s?: number; rot?: number; mastWobble?: number; flagT?: number }> =
  ({ x, y, s = 1, rot = 0, mastWobble = 0, flagT = 0 }) => (
  <Group m={chain(tr(x, y), rotM(rot), sc(s))}>
    <Reg kind="prop" id="ship" pts={[[-300, -520], [300, -520], [300, 80], [-300, 80]]} />
    <g transform={`rotate(${mastWobble} 0 -40)`}>
      <rect x={-10} y={-520} width={20} height={500} rx={8} fill={PAL.wood2} />
      <path d="M 14 -490 Q 190 -340 14 -130 Z" fill={PAL.sail} />
      <path d="M 14 -490 Q 120 -340 14 -130 Z" fill={PAL.sail2} />
      <path d={`M -10 -510 L -110 ${-490 + Math.sin(flagT * 6) * 10} L -10 -470 Z`} fill="#e26d5a" />
    </g>
    <path d="M -300 -40 L 300 -40 L 230 80 L -230 80 Z" fill={PAL.wood} />
    <rect x={-300} y={-52} width={600} height={22} rx={10} fill={PAL.wood3} />
    <rect x={-250} y={10} width={500} height={14} fill={PAL.wood2} opacity={0.6} />
    {[-160, -60, 40, 140].map((cx) => <circle key={cx} cx={cx} cy={-8} r={13} fill={PAL.wood2} />)}
  </Group>
);

// ---------------------------------------------------------------- props
export const Barrel: React.FC<{ x: number; y: number; s?: number; rot?: number; empty?: boolean }> = ({ x, y, s = 1, rot = 0 }) => (
  <Group m={chain(tr(x, y), rotM(rot), sc(s))}>
    <Reg kind="prop" id="barrel" pts={[[-86, -116], [86, -116], [86, 100], [-86, 100]]} />
    <path d="M -70 -100 Q -95 0 -70 100 L 70 100 Q 95 0 70 -100 Z" fill={PAL.wood3} />
    <path d="M -25 -100 Q -32 0 -25 100 L 25 100 Q 32 0 25 -100 Z" fill={PAL.wood} opacity={0.5} />
    <rect x={-86} y={-58} width={172} height={18} rx={6} fill="#5d6b7a" />
    <rect x={-86} y={40} width={172} height={18} rx={6} fill="#5d6b7a" />
    <ellipse cx={0} cy={-100} rx={70} ry={16} fill={PAL.wood2} />
    <text x={0} y={18} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={44} fill={PAL.wood2}>OIL</text>
  </Group>
);

export const Axe: React.FC<{ x: number; y: number; rot?: number; s?: number }> = ({ x, y, rot = 0, s = 1 }) => (
  <Group m={chain(tr(x, y), rotM(rot), sc(s))}>
    <Reg kind="prop" id="axe" pts={[[-8, -175], [86, -175], [86, 40], [-8, 40]]} />
    <rect x={-8} y={-150} width={16} height={190} rx={8} fill={PAL.wood2} />
    <path d="M 4 -150 L 70 -175 Q 86 -130 70 -90 L 4 -112 Z" fill="#b9c4d0" />
    <path d="M 62 -172 Q 78 -130 62 -93" stroke="#e8eef3" strokeWidth={6} fill="none" />
  </Group>
);

export const Bulb: React.FC<{ x: number; y: number; s: number }> = ({ x, y, s }) => (
  <Group m={chain(tr(x, y), sc(s))}>
    <Reg kind="prop" id="bulb" pts={[[-125, -125], [125, 125]]} />
    {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
      <rect key={a} x={-5} y={-125} width={10} height={30} rx={5} fill={PAL.sun} transform={`rotate(${a})`} />
    ))}
    <circle cx={0} cy={0} r={70} fill="#ffe58a" />
    <rect x={-30} y={60} width={60} height={34} rx={8} fill="#8b97a8" />
  </Group>
);

// ---------------------------------------------------------------- people
// Every person is built by rig.ts from shared anchors and the head's real outline (Mitch, 2026-12-25: geometry fixed at
// the foundation, not per drawing). This component only places the rig in the scene and draws its parts.
export type { Look } from "./rig";

export const LOOKS: Record<string, Look> = {
  boy: { skin: PAL.skin, shirt: "#f4f1ea", shirt2: "#e66a5b", pants: "#3f6e9c", hat: "bandana", hatColor: "#e66a5b", hair: "#5a3a22", size: 1.08 },
  captain: { skin: "#e9b892", shirt: "#2f4f86", pants: "#24324f", hat: "captain", hatColor: "#24324f", beard: "#d9d4cc", size: 1.3, buttons: "#f2c14e" },
  mate: { skin: "#c98d64", shirt: "#4f9a7a", pants: "#6b4a2f", hat: "cap", hatColor: "#e3a33b", beard: "#3a2a1c", size: 1.42, belly: 1 },
};

export type PersonProps = {
  x: number; y: number; look: Look; t: number; /** 1 faces right, -1 left; values between squash through a quick turn */ face?: number; armL?: number; armR?: number; mouth?: number;
  mood?: Mood; lean?: number; lie?: number; hatOff?: boolean; legs?: number; scale?: number;
  holdR?: React.ReactNode; id?: string; elbowL?: number; elbowR?: number; nod?: number;
};
/** The person's placement in its parent: feet at (x, y), then lying down, facing and size. Lean is the rig's (about the hips). */
export const personMatrix = (p: PersonProps): Mat =>
  chain(tr(p.x, p.y), rot((p.lie ?? 0) * -90), sc(faceScale(p.face ?? 1) * (p.look.size ?? 1) * (p.scale ?? 1), (p.look.size ?? 1) * (p.scale ?? 1)));
/** A turn squashes the body to 25 % width at its middle rather than to a sliver, then opens the other way. */
const faceScale = (f: number) => Math.sign(f || 1) * (0.25 + 0.75 * Math.abs(f));
const rigOf = (p: PersonProps) => rigPerson(p.look, { t: p.t, armL: p.armL, armR: p.armR, mouth: p.mouth, mood: p.mood, hatOff: p.hatOff, legs: p.legs, lean: p.lean, elbowL: p.elbowL, elbowR: p.elbowR, nod: p.nod });
/** Where one of the person's anchors is in the parent's space (e.g. "hatTop" to drop a hat exactly where it will sit). */
export const personAnchor = (p: PersonProps, name: string): Pt => {
  const r = rigOf(p);
  const local = name === "hatTop" ? barrelHatFrame(r.anchors.headTop) : r.anchors[name];
  return ap(personMatrix(p), local);
};
/** Pose a person so one hand touches a point: picks the arm angle that brings the hand to the point's height, then the
 *  x that puts the hand on it. Used for pushing, holding out, touching: contact comes from the rig, never a guessed offset. */
export const reach = (p: PersonProps, arm: "armL" | "armR", target: Pt): PersonProps => {
  const hand = arm === "armR" ? "handR" : "handL";
  let best = { a: p[arm] ?? 10, e: Infinity };
  for (let a = 0; a <= 180; a += 1) {
    const h = personAnchor({ ...p, x: 0, [arm]: a }, hand);
    const e = Math.abs(h[1] - target[1]) + (h[0] * (p.face ?? 1) < 0 ? 1000 : 0);   // the hand must be in front of him
    if (e < best.e) best = { a, e };
  }
  const h = personAnchor({ ...p, x: 0, [arm]: best.a }, hand);
  return { ...p, [arm]: best.a, x: target[0] - h[0] };
};

/** The barrel hat sits with its bottom 14 px below the top of the head, so its rim covers the head's crown. */
const BARREL_HAT_SCALE = 0.85;
const barrelHatFrame = (headTop: Pt): Pt => [headTop[0], headTop[1] + 14 - 100 * BARREL_HAT_SCALE];
export const BARREL_HAT = { scale: BARREL_HAT_SCALE };

export const Person: React.FC<PersonProps> = (p) => {
  const r = rigOf(p);
  const m = personMatrix(p);
  return (
    <Group m={m}>
      <ellipse cx={8} cy={4} rx={90} ry={16} fill="#000" opacity={0.15 * (1 - (p.lie ?? 0))} />
      {r.parts.map((q, i) => (
        <path key={i} d={q.d} fill={q.fill} stroke={q.stroke} strokeWidth={q.sw} strokeLinecap="round" strokeLinejoin="round" opacity={q.opacity} />
      ))}
      {p.look.hat === "barrel" && (() => { const c = barrelHatFrame(r.anchors.headTop); return <Barrel x={c[0]} y={c[1]} s={BARREL_HAT_SCALE} />; })()}
      {p.holdR && <Group m={r.holdR}>{p.holdR}</Group>}
      <Mark rec={{ kind: "actor", id: p.id ?? (p.look.hat ?? "person"), pts: r.outline, anchors: r.anchors, checks: r.checks, meta: { local: r.local } }} />
      <Mark rec={{ kind: "face", id: (p.id ?? p.look.hat ?? "person") + ":face", pts: r.face }} />
      <Mark rec={{ kind: "upper", id: (p.id ?? p.look.hat ?? "person") + ":body", pts: r.upper }} />
    </Group>
  );
};
/** Registers inside the person's own Group, so outlines and anchors are measured in world space. */
const Mark: React.FC<{ rec: Parameters<typeof useRegister>[0] }> = ({ rec }) => { useRegister(rec); return null; };

export const FlyingHat: React.FC<{ x: number; y: number; rot: number; color: string }> = ({ x, y, rot, color }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot})`}>
    <path d="M -74 30 Q -70 -40 4 -40 Q 76 -40 78 30 Z" fill={color} /><rect x={20} y={20} width={90} height={18} rx={9} fill={color} />
  </g>
);

/** A breaking wave that rises behind the rail, curls, pitches over it and floods the deck (Mitch, 2026-12-28: no more
 *  "white round triangle"). k runs 0..1: 0-0.42 the wave stands up, 0.42-0.6 the lip throws forward and falls,
 *  0.55-1 white water rushes across the deck and drains away. `layer` "back" (the wave body, drawn behind people) and
 *  "front" (falling lip, spray and the water on the deck, drawn in front of them). The wave travels toward -x. */
export const Breaker: React.FC<{ x: number; base: number; deck: number; k: number; layer: "back" | "front"; seed?: number }> =
  ({ x, base, deck, k, layer, seed = 1 }) => {
  const id = React.useId().replace(/:/g, "");
  if (k <= 0 || k >= 1) return null;
  // the wave's shape at any k (also used to emit spray from where the crest was at the time)
  const shapeAt = (kk: number) => {
    const rise = ease(kk / 0.42), pitch = ease((kk - 0.38) / 0.22), fall = clamp((kk - 0.5) / 0.5);
    const Hh = 640 * rise * (1 - 0.85 * easeOut(fall));
    const lean = 220 * pitch;
    const crest: Pt = [x - 40 - lean * 0.5, base - Hh];
    const lip: Pt = [crest[0] - 90 - lean * 0.6, crest[1] + 40 + 260 * pitch];
    return { rise, pitch, Hh, lean, crest, lip };
  };
  const { rise, pitch, Hh, lean, crest, lip } = shapeAt(k);
  const pts: Pt[] = [];
  for (let i = 0; i <= 12; i++) { const u = i / 12; pts.push([x + 520 - 520 * u, base - Hh * Math.pow(Math.sin((u * Math.PI) / 2), 1.6)]); }
  pts.push(crest);
  pts.push([crest[0] - 60 - lean * 0.4, crest[1] + 10], lip);
  pts.push([lip[0] + 30, lip[1] + 20], [x - 60 + lean * 0.1, base - Hh * 0.35], [x - 220, base]);
  const bodyOpacity = 1 - clamp((k - 0.72) / 0.2);
  if (layer === "back") {
    if (Hh < 4) return null;
    return (
      <g opacity={bodyOpacity}>
        <defs>
          <linearGradient id={`bw${id}`} x1="0" y1="1" x2="0.25" y2="0">
            <stop offset="0" stopColor="#163e57" /><stop offset="0.6" stopColor="#2a6f8c" /><stop offset="1" stopColor="#5aa7b9" />
          </linearGradient>
        </defs>
        <Reg kind="prop" id="breaking wave" pts={[[x - 240 - lean, base - Hh], [x + 520, base]]} />
        <path d={pathOf(pts, true, true)} fill={`url(#bw${id})`} />
        {/* light catching the face of the wave */}
        <path d={pathOf([[x + 300, base - Hh * 0.55], [x + 120, base - Hh * 0.82], [crest[0] + 10, crest[1] + 30]], false, true)}
          stroke="#8fd0dc" strokeWidth={10} strokeLinecap="round" fill="none" opacity={0.55} />
        <path d={pathOf([[x + 420, base - Hh * 0.25], [x + 200, base - Hh * 0.45], [x + 40, base - Hh * 0.5]], false, true)}
          stroke="#8fd0dc" strokeWidth={7} strokeLinecap="round" fill="none" opacity={0.35} />
        {/* foam riding the crest and the lip */}
        {[...Array(9)].map((_, i) => {
          const u = i / 8, fx = lerp(crest[0] + 140, lip[0], u), fy = lerp(crest[1] + 18, lip[1] - 4, u * u);
          return <circle key={i} cx={fx + Math.sin(i * 2.3 + seed) * 8} cy={fy + Math.cos(i * 1.7) * 6} r={(20 - u * 8) * (0.4 + 0.6 * rise)} fill={PAL.foam} />;
        })}
      </g>
    );
  }
  // front: the curtain of water falling from the lip, spray thrown off the crest, white water racing over the deck
  const curtain = clamp((k - 0.44) / 0.18) * (1 - clamp((k - 0.64) / 0.14));
  const flood = clamp((k - 0.55) / 0.3), drain = clamp((k - 0.78) / 0.22);
  const g = 2200;
  const drops: React.ReactNode[] = [];
  for (let i = 0; i < 26; i++) {
    const born = 0.32 + (i / 26) * 0.34, life = 0.16;              // each droplet leaves the crest at its own moment
    const age = (k - born) / life;
    if (age <= 0 || age >= 1) continue;
    const src = shapeAt(born), tt = age * 0.55;
    const vx = -180 - ((i * 53) % 260), vy = -220 - ((i * 97) % 300);
    const px = lerp(src.crest[0], src.lip[0], (i % 5) / 4) + vx * tt, py = src.crest[1] + 20 + vy * tt + 0.5 * g * tt * tt;
    if (py > deck) continue;
    const r = 4 + (i % 4) * 2.5;
    drops.push(<ellipse key={i} cx={px} cy={py} rx={r} ry={r * 1.3} fill={PAL.foam} opacity={0.95 * (1 - age)} />);
  }
  const cBot = lerp(lip[1] + 20, deck, curtain);
  return (
    <g>
      <defs>
        <linearGradient id={`cw${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f2fafb" stopOpacity={0.95} /><stop offset="1" stopColor="#bfe2ea" stopOpacity={0.55} />
        </linearGradient>
      </defs>
      {/* the lip falls as tumbling white water: foam lumps pouring from the lip to the deck, not a sheet */}
      {curtain > 0 && [...Array(14)].map((_, i) => {
        const u = ((i / 14) + curtain * 0.9) % 1;                    // each lump travels down and starts again at the lip
        const fy = lerp(lip[1], cBot, u * u), fx = lip[0] + 30 + Math.sin(i * 2.1 + k * 12) * 40 * (0.4 + u) - u * 90;
        const r = (22 + (i % 3) * 10) * (0.5 + 0.9 * u);
        return <circle key={i} cx={fx} cy={fy} r={r} fill={i % 3 ? PAL.foam : "#d7edf2"} opacity={0.92 * curtain} />;
      })}
      {drops}
      {flood > 0 && (() => {
        const reach = 900 * easeOut(flood), thick = 46 * (1 - drain) + 6;
        const x0 = x + 120, x1 = x0 - reach;
        const top: Pt[] = [];
        for (let i = 0; i <= 16; i++) { const u = i / 16; top.push([lerp(x0, x1, u), deck - thick * Math.sin(u * Math.PI * 0.9 + 0.2) - Math.sin(u * 19 + k * 20) * 5]); }
        const shape: Pt[] = [...top, [x1 - 10, deck + 14], [x0 + 20, deck + 14]];
        return (
          <g opacity={1 - drain * 0.9}>
            <Reg kind="prop" id="white water" meta={{ bleed: true }} pts={[[x1, deck - thick], [x0, deck + 14]]} />
            <path d={pathOf(shape, true, true)} fill="#e9f5f7" opacity={0.92} />
            <path d={pathOf(top.slice(2, 15).map(([px, py]) => [px, py + 10] as Pt), false, true)} stroke="#b6dce4" strokeWidth={6} fill="none" strokeLinecap="round" />
            {[...Array(7)].map((_, i) => <circle key={i} cx={lerp(x0, x1, (i + 0.5) / 7)} cy={deck - thick * 0.7 - (i % 2) * 8} r={10 + (i % 3) * 4} fill="#ffffff" />)}
          </g>
        );
      })()}
    </g>
  );
};

/** A huge open-ocean wave: a swell whose surface is base - h * exp(-((x - cx) / width)^2), so anything riding it (a ship)
 *  sits exactly on its surface with `waveLift`. `breaking` adds a curling foam lip and spindrift blown off the crest. */
export const waveLift = (x: number, cx: number, h: number, width = 420) =>
  h * Math.exp(-Math.pow((x - cx) / (x < cx ? width * 0.75 : width * 1.3), 2));   // steep front (left), long back
/** Slope angle (degrees) of the swell's surface at x: what a floating thing tilts to. */
export const waveTilt = (x: number, cx: number, h: number, width = 420) => {
  const d = 2, y0 = waveLift(x - d, cx, h, width), y1 = waveLift(x + d, cx, h, width);
  return (Math.atan2(-(y1 - y0), 2 * d) * 180) / Math.PI;
};
export const GiantWave: React.FC<{ cx: number; base: number; h: number; width?: number; breaking?: number; t: number; day?: boolean }> =
  ({ cx, base, h, width = 420, breaking = 0, t, day = false }) => {
  const id = React.useId().replace(/:/g, "");
  if (h < 2) return null;
  const top: Pt[] = [];
  for (let x = cx - width * 3; x <= cx + width * 3; x += 24) top.push([x, base - waveLift(x, cx, h, width) + Math.sin(x / 60 + t * 2) * 3]);
  const shape: Pt[] = [...top, [cx + width * 3, base + 900], [cx - width * 3, base + 900]];
  const c = day ? ["#4b9696", "#7cc7c0", "#b5e3dc"] : ["#123247", "#1f4f6e", "#4f8fa6"];
  const crestY = base - h;
  return (
    <g>
      <defs>
        <linearGradient id={`gw${id}`} x1="0" y1="1" x2="0" y2="0">
          <stop offset="0" stopColor={c[0]} /><stop offset="0.75" stopColor={c[1]} /><stop offset="1" stopColor={c[2]} />
        </linearGradient>
      </defs>
      <Reg kind="prop" id="giant wave" meta={{ bleed: true }} pts={[[cx - width * 1.4, crestY], [cx + width * 1.4, base]]} />
      <path d={pathOf(shape, true, false)} fill={`url(#gw${id})`} />
      {/* soft light bands following the swell */}
      {[0.35, 0.6].map((f, j) => (
        <path key={j} d={pathOf(top.filter(([x]) => Math.abs(x - cx) < width * 1.3).map(([x, y]) => [x, y + h * f * 0.5 + 30] as Pt), false, true)}
          stroke={c[2]} strokeWidth={8 - j * 3} fill="none" opacity={0.3} strokeLinecap="round" />
      ))}
      {breaking > 0 && (
        <g opacity={breaking}>
          <path d={pathOf([[cx - 40, crestY + 8], [cx - 150, crestY + 30], [cx - 210, crestY + 95], [cx - 170, crestY + 70], [cx - 90, crestY + 40]], true, true)} fill={c[1]} />
          {[...Array(11)].map((_, i) => {
            const u = i / 10, fx = lerp(cx + 160, cx - 200, u), fy = base - waveLift(fx, cx, h, width) + (u > 0.8 ? (u - 0.8) * 300 : 0);
            return <circle key={i} cx={fx} cy={fy + 4} r={16 + Math.sin(i * 1.9) * 6} fill={PAL.foam} />;
          })}
          {[...Array(8)].map((_, i) => {
            const p = (t * 0.8 + i / 8) % 1;
            return <line key={i} x1={cx + 60 - p * 300} y1={crestY - 10 - p * 60 - i * 6} x2={cx + 20 - p * 300} y2={crestY - 14 - p * 64 - i * 6}
              stroke={PAL.foam} strokeWidth={5} strokeLinecap="round" opacity={0.7 * Math.sin(p * Math.PI)} />;
          })}
        </g>
      )}
    </g>
  );
};
