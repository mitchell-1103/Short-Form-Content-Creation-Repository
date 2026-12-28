// Flat-vector art kit for the bedtime shorts: everything is drawn in SVG from code (no stock art, no copied characters).
// Coordinates are in a 1080x1920 frame. Every piece takes `t` (seconds) so it can move on its own.
import React from "react";
import { Mat, Pt, chain, tr, rot, sc, ap, inv, pathOf } from "./geom";
const rotM = rot;
const rot_ = rot;
import { Group, useRegister, Rec } from "./stage";
/** Registers a drawn thing's outline (local points) for the automatic checks; draws nothing. */
export const Reg: React.FC<{ kind: Rec["kind"]; id: string; pts?: Pt[]; meta?: Rec["meta"] }> = (p) => { useRegister(p); return null; };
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

// ---------------------------------------------------------------- shared drawing quality (Mitch, 2026-12-28, permanent)
// Every element is drawn and moved to the level of the breaking wave: shaped with soft light and shade in its own hue,
// small real details (grain, seams, rivets, glints, foam), and secondary motion that follows physics (wind, gravity,
// lag). Flat-vector, simple and modern: no outlines, no textures, no noise. See README rule 9.
const useUid = () => React.useId().replace(/:/g, "");
/** Soft blur filter for glows and light (defined once per component that uses it). */
const Glow: React.FC<{ id: string; r?: number }> = ({ id, r = 18 }) => (
  <filter id={id} x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation={r} /></filter>
);

// ---------------------------------------------------------------- sky
const SKIES = {
  storm: ["#18233b", "#2b3d61", "#3a5079"], calm: ["#bfe7ef", "#e3f4ee", "#fbe3e2"], dawn: ["#f0bfb3", "#f8d9c4", "#fdebc8"],
};
export const Sky: React.FC<{ t: number; mood: "storm" | "dawn" | "calm"; flash?: number; rain?: number; sunY?: number }> =
  ({ t, mood, flash = 0, rain = 0, sunY = 520 }) => {
  const id = useUid();
  const storm = mood === "storm";
  const c = SKIES[mood];
  const clouds = storm
    ? [[120, 330, 1.3], [620, 270, 1.6], [880, 430, 1.1], [330, 520, 1.0], [980, 620, 0.8]]
    : [[150, 360, 0.9], [760, 300, 1.0], [520, 560, 0.7], [950, 520, 0.6]];
  return (
    <g>
      <defs>
        <linearGradient id={`sk${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={c[0]} /><stop offset="0.55" stopColor={c[1]} /><stop offset="1" stopColor={c[2]} />
        </linearGradient>
        <radialGradient id={`sun${id}`}><stop offset="0" stopColor="#fff6cf" /><stop offset="0.55" stopColor={PAL.sun} /><stop offset="1" stopColor={PAL.sun} stopOpacity={0} /></radialGradient>
        <radialGradient id={`moon${id}`}><stop offset="0" stopColor="#e9eef8" stopOpacity={0.55} /><stop offset="1" stopColor="#e9eef8" stopOpacity={0} /></radialGradient>
      </defs>
      <rect x={-BLEED} y={-BLEED} width={W + 2 * BLEED} height={H + 2 * BLEED} fill={`url(#sk${id})`} />
      {!storm && <circle cx={780} cy={sunY} r={300} fill={`url(#sun${id})`} opacity={0.55} />}
      {!storm && <circle cx={780} cy={sunY} r={140} fill={PAL.sun} />}
      {!storm && <circle cx={750} cy={sunY - 30} r={90} fill="#fff1b8" opacity={0.5} />}
      {storm && <circle cx={820} cy={360} r={190} fill={`url(#moon${id})`} />}
      {storm && <circle cx={820} cy={360} r={62} fill="#dfe6f3" opacity={0.28} />}
      {clouds.map(([x, y, s], i) => (
        <Cloud key={i} x={((x as number) + t * (storm ? 22 : 8) * (i % 2 ? 1 : 0.6)) % (1300 + 2 * BLEED) - 110 - BLEED} y={y as number} s={s as number}
          fill={storm ? PAL.stormCloud : "#ffffff"} />
      ))}
      {storm && flash > 0.25 && <Lightning x={300 + ((Math.floor(t * 3) * 211) % 420)} y={80} k={flash} />}
      {rain > 0 && <Rain t={t} amount={rain} />}
      {flash > 0 && <rect x={-BLEED} y={-BLEED} width={W + 2 * BLEED} height={H + 2 * BLEED} fill="#eaf2ff" opacity={flash * 0.5} />}
    </g>
  );
};
/** A forked lightning bolt, fixed shape per strike, bright core with a soft glow. */
const Lightning: React.FC<{ x: number; y: number; k: number }> = ({ x, y, k }) => {
  const id = useUid();
  const pts: Pt[] = [[x, y]];
  for (let i = 1; i <= 7; i++) pts.push([x + Math.sin(i * 2.7 + x) * 40 + i * 6, y + i * 70]);
  const fork: Pt[] = [pts[3], [pts[3][0] + 70, pts[3][1] + 60], [pts[3][0] + 60, pts[3][1] + 130]];
  return (
    <g opacity={k}>
      <defs><Glow id={`lg${id}`} r={10} /></defs>
      <path d={pathOf(pts, false)} stroke="#cfe0ff" strokeWidth={22} fill="none" filter={`url(#lg${id})`} />
      <path d={pathOf(pts, false)} stroke="#ffffff" strokeWidth={6} fill="none" strokeLinejoin="round" />
      <path d={pathOf(fork, false)} stroke="#ffffff" strokeWidth={4} fill="none" strokeLinejoin="round" />
    </g>
  );
};

/** A soft cloud: a lit top, a shaded belly, and lobes that drift very slowly against each other. */
export const Cloud: React.FC<{ x: number; y: number; s: number; fill: string }> = ({ x, y, s, fill }) => {
  const dark = fill.toLowerCase() === "#ffffff" ? "#dfe9ef" : "#2e4166";
  const light = fill.toLowerCase() === "#ffffff" ? "#ffffff" : "#4b6390";
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`}>
      <rect x={-120} y={-6} width={260} height={52} rx={26} fill={dark} />
      <circle cx={-40} cy={-10} r={48} fill={fill} />
      <circle cx={40} cy={-30} r={62} fill={fill} />
      <circle cx={100} cy={4} r={36} fill={fill} />
      <rect x={-120} y={-12} width={260} height={46} rx={23} fill={fill} />
      <path d="M -116 26 Q 10 50 136 26 L 136 34 Q 10 60 -116 34 Z" fill={dark} />
      <circle cx={30} cy={-44} r={28} fill={light} opacity={0.5} />
    </g>
  );
};

/** Rain: streaks of different lengths and speeds slanted by the wind, nearer ones brighter. */
export const Rain: React.FC<{ t: number; amount: number }> = ({ t, amount }) => {
  const drops = [];
  for (let i = 0; i < 140; i++) {
    const near = i % 3 === 0;
    const x0 = ((i * 137.5) % (W + 2 * BLEED)) - BLEED, sp = (near ? 2100 : 1500) + (i % 7) * 120;
    const y = ((i * 263 + t * sp) % (H + 200 + 2 * BLEED)) - 100 - BLEED;
    const x = x0 - y * 0.2, len = near ? 90 : 55;
    drops.push(<line key={i} x1={x} y1={y} x2={x - len * 0.2} y2={y + len} stroke="#c6dbef" strokeWidth={near ? 4.5 : 3}
      strokeLinecap="round" opacity={(near ? 0.6 : 0.35) * amount} />);
  }
  return <g>{drops}</g>;
};
/** Rain hitting a floor: small rings that open and fade at fixed spots. */
export const RainSplashes: React.FC<{ t: number; y0: number; y1: number; amount: number }> = ({ t, y0, y1, amount }) => (
  <g>
    {[...Array(26)].map((_, i) => {
      const p = (t * 1.7 + i * 0.37) % 1, x = ((i * 191) % (W + 200)) - 100, y = lerp(y0, y1, ((i * 71) % 100) / 100);
      return <ellipse key={i} cx={x} cy={y} rx={4 + p * 22} ry={1.5 + p * 6} fill="none" stroke="#d6e6f2" strokeWidth={3} opacity={(1 - p) * 0.55 * amount} />;
    })}
  </g>
);

// ---------------------------------------------------------------- sea
/** Layered sea: each layer shaded from its lit crest down into the deep, a thin light line on the crests, foam that
 *  forms on the sharpest crests and breaks as they pass, and glints on calm water. */
export const Sea: React.FC<{ t: number; y: number; rough: number; smooth?: number; day?: boolean; oilGlow?: number; foamCut?: number }> =
  ({ t, y, rough, smooth = 0, day = false, oilGlow = 0, foamCut = 0 }) => {
  const id = useUid();
  const col = day ? [["#8fd3cb", "#5aa9a8"], ["#6dbbb6", "#4b9696"], ["#5aa7a4", "#3f8585"]]
    : [["#2c6688", "#173d57"], ["#215676", "#123247"], ["#1a4762", "#0d2638"]];
  return (
    <g>
      <defs>
        {col.map((c, k) => (
          <linearGradient key={k} id={`sea${id}${k}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={c[0]} /><stop offset="0.35" stopColor={c[1]} /><stop offset="1" stopColor={c[1]} />
          </linearGradient>
        ))}
      </defs>
      {[0, 1, 2].map((k) => {
        const base = y + k * 120;
        const amp = (18 + rough * 70) * (1 - k * 0.15);
        const chop = (1 - smooth) * rough * 26;
        const pts: Pt[] = [];
        for (let x = -BLEED; x <= W + BLEED; x += 20) {
          pts.push([x, base + Math.sin(x / 170 + t * (1.4 + k * 0.3) + k * 2) * amp + Math.sin(x / 47 + t * 3.1 + k) * chop]);
        }
        const d = `M ${-BLEED} ${H + BLEED} L ` + pts.map(([px, py]) => `${px} ${py.toFixed(1)}`).join(" L ") + ` L ${W + BLEED} ${H + BLEED} Z`;
        const foamOn = k === 0 && rough * (1 - smooth) > 0.25 && foamCut < 1;
        const crests = pts.filter((p, i) => i > 0 && i < pts.length - 1 && p[1] < pts[i - 1][1] && p[1] <= pts[i + 1][1] && p[0] > -150 && p[0] < W + 150);
        return (
          <g key={k}>
            <path d={d} fill={`url(#sea${id}${k})`} />
            <path d={pathOf(pts.map(([px, py]) => [px, py + 3] as Pt), false)} stroke={col[k][0]} strokeWidth={5} fill="none" opacity={day ? 0.8 : 0.55} />
            {foamOn && crests.map(([fx, fy], i) => {
              const life = (Math.sin(t * 2.2 + fx * 0.013) + 1) / 2;           // foam builds and breaks as crests pass
              const o = (1 - smooth) * (1 - foamCut) * (0.4 + 0.6 * life);
              return (
                <g key={i} opacity={o}>
                  <ellipse cx={fx} cy={fy - 2} rx={34 + 16 * life} ry={9} fill={PAL.foam} />
                  <circle cx={fx - 22} cy={fy - 8} r={9 + 4 * life} fill={PAL.foam} />
                  <circle cx={fx + 14} cy={fy - 11} r={7 + 3 * life} fill={PAL.foam} />
                  <path d={`M ${fx + 30} ${fy + 2} q 30 6 60 2`} stroke={PAL.foam} strokeWidth={4} fill="none" strokeLinecap="round" opacity={0.6} />
                </g>
              );
            })}
            {day && k === 0 && [...Array(10)].map((_, i) => {
              const gx = ((i * 157 + t * 30) % (W + 100)) - 50, p = (Math.sin(t * 3 + i * 1.7) + 1) / 2;
              const gy = base + 40 + (i % 4) * 46 + Math.sin(gx / 170 + t * 1.4) * amp;
              return <line key={i} x1={gx - 14} y1={gy} x2={gx + 14} y2={gy} stroke="#ffffff" strokeWidth={4} strokeLinecap="round" opacity={0.5 * p} />;
            })}
            {k === 0 && oilGlow > 0 && (
              <g opacity={oilGlow}>
                <path d={pathOf(pts.map(([px, py]) => [px, py + 5] as Pt), false)} stroke={PAL.oil2} strokeWidth={18} fill="none" opacity={0.85} strokeLinecap="round" />
                <path d={pathOf(pts.map(([px, py]) => [px, py + 1] as Pt), false)} stroke="#ffe9a6" strokeWidth={5} fill="none" opacity={0.9} strokeLinecap="round" />
              </g>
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
/** The ship: a planked, shaded hull with portholes, a mast with a sail that fills and breathes in the wind, rigging, a
 *  fluttering flag. */
export const Ship: React.FC<{ x: number; y: number; s?: number; rot?: number; mastWobble?: number; flagT?: number }> =
  ({ x, y, s = 1, rot = 0, mastWobble = 0, flagT = 0 }) => {
  const id = useUid();
  const fill = 1 + Math.sin(flagT * 1.7) * 0.06;                     // the sail breathes as gusts come and go
  const flag: Pt[] = [];
  for (let i = 0; i <= 8; i++) { const u = i / 8; flag.push([-10 - 110 * u, -510 + Math.sin(flagT * 7 - u * 4) * 10 * u + 4 * u]); }
  const flagBack = flag.map(([fx, fy], i) => [fx, fy + 40 - (i / 8) * 8] as Pt).reverse();
  return (
    <Group m={chain(tr(x, y), rot_(rot), sc(s))}>
      <Reg kind="prop" id="ship" pts={[[-300, -520], [300, -520], [300, 80], [-300, 80]]} />
      <defs>
        <linearGradient id={`hull${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={PAL.wood3} /><stop offset="0.45" stopColor={PAL.wood} /><stop offset="1" stopColor={PAL.wood2} /></linearGradient>
        <linearGradient id={`sail${id}`} x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor={PAL.sail2} /><stop offset="0.6" stopColor={PAL.sail} /><stop offset="1" stopColor="#fffaf0" /></linearGradient>
        <linearGradient id={`mast${id}`} x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#5f3a1f" /><stop offset="0.5" stopColor={PAL.wood2} /><stop offset="1" stopColor="#6b4223" /></linearGradient>
      </defs>
      {/* rigging behind the sail */}
      <path d="M 0 -515 L -282 -48 M 0 -515 L 282 -48" stroke="#3b2a20" strokeWidth={3} opacity={0.55} />
      <g transform={`rotate(${mastWobble} 0 -40)`}>
        <rect x={-10} y={-520} width={20} height={500} rx={8} fill={`url(#mast${id})`} />
        <rect x={-14} y={-200} width={130} height={10} rx={5} fill={PAL.wood2} />
        <path d={`M 14 -490 Q ${14 + 176 * fill} -340 14 -130 Z`} fill={`url(#sail${id})`} />
        <path d={`M 14 -490 Q ${14 + 100 * fill} -340 14 -130 Z`} fill={PAL.sail2} opacity={0.6} />
        {[-420, -340, -260].map((sy, i) => <path key={i} d={`M 16 ${sy} Q ${60 + 50 * fill} ${sy + 8} ${16 + (150 - Math.abs(sy + 340) * 0.9) * fill} ${sy + 14}`} stroke="#d8c7a6" strokeWidth={3} fill="none" opacity={0.7} />)}
        <path d={pathOf([...flag, ...flagBack], true, true)} fill="#e26d5a" />
        <path d={pathOf(flag.slice(2), false, true)} stroke="#f39a86" strokeWidth={4} fill="none" opacity={0.8} />
      </g>
      <path d="M -300 -40 L 300 -40 Q 290 30 230 80 L -230 80 Q -290 30 -300 -40 Z" fill={`url(#hull${id})`} />
      {[-12, 16, 44].map((py, i) => <path key={i} d={`M ${-296 + i * 12} ${py} Q 0 ${py + 10} ${296 - i * 12} ${py}`} stroke={PAL.wood2} strokeWidth={3} fill="none" opacity={0.45} />)}
      <rect x={-306} y={-54} width={612} height={22} rx={10} fill={PAL.wood3} />
      <rect x={-306} y={-54} width={612} height={7} rx={4} fill="#e3a874" opacity={0.7} />
      {[-160, -60, 40, 140].map((cx) => (
        <g key={cx}>
          <circle cx={cx} cy={-6} r={15} fill="#5f3a1f" />
          <circle cx={cx} cy={-6} r={10} fill="#22344f" />
          <circle cx={cx - 3} cy={-9} r={3} fill="#8fb4d8" />
        </g>
      ))}
    </Group>
  );
};

// ---------------------------------------------------------------- props
/** The oil barrel: curved wood staves shaded like a cylinder, iron hoops with a highlight and rivets, a lid with its
 *  rim, and a stencilled label. */
export const Barrel: React.FC<{ x: number; y: number; s?: number; rot?: number; empty?: boolean; label?: string }> = ({ x, y, s = 1, rot = 0, label = "OIL" }) => {
  const id = useUid();
  return (
    <Group m={chain(tr(x, y), rot_(rot), sc(s))}>
      <Reg kind="prop" id="barrel" pts={[[-86, -116], [86, -116], [86, 100], [-86, 100]]} />
      <defs>
        <linearGradient id={`bar${id}`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#8a5530" /><stop offset="0.3" stopColor={PAL.wood3} /><stop offset="0.45" stopColor="#dca06a" /><stop offset="1" stopColor="#7f4d2a" />
        </linearGradient>
        <linearGradient id={`hoop${id}`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#46525f" /><stop offset="0.4" stopColor="#8b99a8" /><stop offset="1" stopColor="#3c4652" />
        </linearGradient>
      </defs>
      <path d="M -70 -100 Q -95 0 -70 100 L 70 100 Q 95 0 70 -100 Z" fill={`url(#bar${id})`} />
      {[-46, -16, 16, 46].map((sx) => <path key={sx} d={`M ${sx} -100 Q ${sx * 1.3} 0 ${sx} 100`} stroke="#6e4122" strokeWidth={3} fill="none" opacity={0.45} />)}
      {[-58, 40].map((hy) => (
        <g key={hy}>
          <path d={`M -84 ${hy} Q 0 ${hy + 8} 84 ${hy} L 84 ${hy + 18} Q 0 ${hy + 26} -84 ${hy + 18} Z`} fill={`url(#hoop${id})`} />
          <path d={`M -80 ${hy + 4} Q 0 ${hy + 11} 80 ${hy + 4}`} stroke="#c3ccd6" strokeWidth={3} fill="none" opacity={0.7} />
          {[-50, 0, 50].map((rx) => <circle key={rx} cx={rx} cy={hy + 11 + (rx ? 1 : 3)} r={3} fill="#2f3842" />)}
        </g>
      ))}
      <ellipse cx={0} cy={-100} rx={70} ry={16} fill="#6e4122" />
      <ellipse cx={0} cy={-101} rx={60} ry={11} fill={PAL.wood2} />
      <path d="M -50 -103 Q 0 -96 50 -103" stroke="#8a5a35" strokeWidth={3} fill="none" />
      <text x={0} y={18} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={label.length > 3 ? 34 : 44} fill="#5f3a1f" opacity={0.85}>{label}</text>
    </Group>
  );
};

/** The axe: a wooden handle with grain and a steel head shaded from dark to a bright cutting edge. */
export const Axe: React.FC<{ x: number; y: number; rot?: number; s?: number }> = ({ x, y, rot = 0, s = 1 }) => {
  const id = useUid();
  return (
    <Group m={chain(tr(x, y), rot_(rot), sc(s))}>
      <Reg kind="prop" id="axe" pts={[[-8, -175], [86, -175], [86, 40], [-8, 40]]} />
      <defs>
        <linearGradient id={`ah${id}`} x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#5f3a1f" /><stop offset="0.5" stopColor={PAL.wood3} /><stop offset="1" stopColor={PAL.wood2} /></linearGradient>
        <linearGradient id={`st${id}`} x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#6d7a88" /><stop offset="0.7" stopColor="#b9c4d0" /><stop offset="1" stopColor="#eef3f7" /></linearGradient>
      </defs>
      <rect x={-8} y={-150} width={16} height={190} rx={8} fill={`url(#ah${id})`} />
      <path d="M -2 -120 Q 1 -40 -2 30" stroke="#5f3a1f" strokeWidth={2} fill="none" opacity={0.5} />
      <path d="M 4 -152 L 70 -177 Q 88 -130 70 -88 L 4 -110 Z" fill={`url(#st${id})`} />
      <path d="M 64 -172 Q 80 -130 64 -93" stroke="#ffffff" strokeWidth={5} fill="none" strokeLinecap="round" />
      <rect x={-10} y={-156} width={20} height={48} rx={6} fill="#56616d" />
      <circle cx={0} cy={-132} r={3.5} fill="#2f3842" />
    </Group>
  );
};

/** An idea bulb: a glass bulb glowing from its filament, with a soft halo and rays that pulse. */
export const Bulb: React.FC<{ x: number; y: number; s: number; t?: number }> = ({ x, y, s, t = 0 }) => {
  const id = useUid();
  const pulse = 1 + Math.sin(t * 8) * 0.06;
  return (
    <Group m={chain(tr(x, y), sc(s))}>
      <Reg kind="prop" id="bulb" pts={[[-125, -125], [125, 125]]} />
      <defs>
        <radialGradient id={`bh${id}`}><stop offset="0" stopColor="#fff3b0" stopOpacity={0.9} /><stop offset="1" stopColor="#fff3b0" stopOpacity={0} /></radialGradient>
        <radialGradient id={`bg${id}`} cx="0.4" cy="0.35"><stop offset="0" stopColor="#fffbe6" /><stop offset="0.6" stopColor="#ffe58a" /><stop offset="1" stopColor="#f4c64e" /></radialGradient>
      </defs>
      <circle r={150 * pulse} fill={`url(#bh${id})`} />
      {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
        <rect key={a} x={-5} y={-128 * pulse} width={10} height={30} rx={5} fill={PAL.sun} transform={`rotate(${a})`} />
      ))}
      <circle r={70} fill={`url(#bg${id})`} />
      <path d="M -16 20 Q -8 -10 0 20 Q 8 -10 16 20" stroke="#e0a52c" strokeWidth={5} fill="none" strokeLinecap="round" />
      <path d="M -40 -30 Q -30 -52 -8 -58" stroke="#ffffff" strokeWidth={9} fill="none" strokeLinecap="round" opacity={0.8} />
      <rect x={-30} y={60} width={60} height={34} rx={8} fill="#8b97a8" />
      {[68, 78, 88].map((ly) => <rect key={ly} x={-30} y={ly} width={60} height={3} fill="#6a7584" />)}
    </Group>
  );
};

/** Oil as a liquid: a stream that thins as it falls, with a bright edge and drops, and a slick that spreads with a
 *  rainbow sheen. */
export const OilStream: React.FC<{ from: Pt; to: Pt; t: number; k?: number; width?: number }> = ({ from, to, t, k = 1, width = 26 }) => {
  if (k <= 0) return null;
  const end: Pt = [lerp(from[0], to[0], k), lerp(from[1], to[1], k)];
  const mid: Pt = [(from[0] + end[0]) / 2 + 30 + Math.sin(t * 9) * 6, (from[1] + end[1]) / 2];
  const pts: Pt[] = [];
  for (let i = 0; i <= 10; i++) {
    const u = i / 10, a = 1 - u, b = u;
    const px = a * a * from[0] + 2 * a * b * mid[0] + b * b * end[0], py = a * a * from[1] + 2 * a * b * mid[1] + b * b * end[1];
    pts.push([px + Math.sin(t * 14 + u * 8) * 2 * u, py]);
  }
  const wv = (u: number) => width * (1 - 0.55 * u);
  const left = pts.map(([px, py], i) => [px - wv(i / 10) / 2, py] as Pt), right = pts.map(([px, py], i) => [px + wv(i / 10) / 2, py] as Pt).reverse();
  return (
    <g>
      <path d={pathOf([...left, ...right], true, true)} fill={PAL.oil2} />
      <path d={pathOf(left.map(([px, py]) => [px + 5, py] as Pt), false, true)} stroke="#ffe9a6" strokeWidth={5} fill="none" strokeLinecap="round" />
      {[0, 1, 2].map((i) => {
        const p = (t * 2.4 + i / 3) % 1;
        return <ellipse key={i} cx={end[0] + (i - 1) * 14} cy={end[1] - 30 * Math.sin(p * Math.PI)} rx={5} ry={7} fill={PAL.oil} opacity={1 - p} />;
      })}
    </g>
  );
};
export const OilSlick: React.FC<{ cx: number; cy: number; rx: number; ry: number; t: number; opacity?: number }> = ({ cx, cy, rx, ry, t, opacity = 0.9 }) => {
  const id = useUid();
  if (rx < 1) return null;
  const edge: Pt[] = [];
  for (let i = 0; i < 40; i++) { const a = (i / 40) * Math.PI * 2; const w = 1 + Math.sin(a * 5 + t * 1.5) * 0.04; edge.push([cx + Math.cos(a) * rx * w, cy + Math.sin(a) * ry * w]); }
  return (
    <g opacity={opacity}>
      <defs>
        <radialGradient id={`ol${id}`} cx="0.45" cy="0.4"><stop offset="0" stopColor="#ffe08a" /><stop offset="0.6" stopColor={PAL.oil} /><stop offset="1" stopColor={PAL.oil2} /></radialGradient>
        <linearGradient id={`rb${id}`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#9fd8ff" stopOpacity={0} /><stop offset="0.3" stopColor="#c7a5ff" stopOpacity={0.5} />
          <stop offset="0.55" stopColor="#9ff0c8" stopOpacity={0.5} /><stop offset="0.8" stopColor="#ffd3a1" stopOpacity={0.5} /><stop offset="1" stopColor="#ffd3a1" stopOpacity={0} />
        </linearGradient>
      </defs>
      <path d={pathOf(edge, true, true)} fill={`url(#ol${id})`} />
      <ellipse cx={cx - rx * 0.15 + Math.sin(t) * rx * 0.05} cy={cy - ry * 0.15} rx={rx * 0.6} ry={ry * 0.35} fill={`url(#rb${id})`} />
      <ellipse cx={cx - rx * 0.3} cy={cy - ry * 0.35} rx={rx * 0.25} ry={Math.max(2, ry * 0.12)} fill="#fff6d0" opacity={0.7} />
    </g>
  );
};

/** The ship's deck set at the rail: shaded rail with a highlight, rounded posts, wet planks with seams and nail heads,
 *  and rain splashing on the boards. */
export const ShipDeck: React.FC<{ t: number; rain?: number; railY?: number; deckY?: number }> = ({ t, rain = 1, railY = 1060, deckY = 1220 }) => {
  const id = useUid();
  return (
    <g>
      <defs>
        <linearGradient id={`dk${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#9a6034" /><stop offset="0.25" stopColor={PAL.wood} /><stop offset="1" stopColor="#8b5631" /></linearGradient>
        <linearGradient id={`rl${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#e0a571" /><stop offset="1" stopColor={PAL.wood2} /></linearGradient>
      </defs>
      {[-20, 160, 340, 520, 700, 880, 1060].map((px) => (
        <g key={px}>
          <rect x={px} y={railY + 20} width={26} height={150} rx={6} fill={PAL.wood2} />
          <rect x={px + 16} y={railY + 20} width={10} height={150} rx={4} fill="#5f3a1f" opacity={0.6} />
        </g>
      ))}
      <rect x={-BLEED} y={railY} width={W + 2 * BLEED} height={30} rx={12} fill={`url(#rl${id})`} />
      <rect x={-BLEED} y={railY + 3} width={W + 2 * BLEED} height={6} rx={3} fill="#f2c08f" opacity={0.6} />
      <rect x={-BLEED} y={deckY} width={W + 2 * BLEED} height={H + BLEED} fill={`url(#dk${id})`} />
      <rect x={-BLEED} y={deckY} width={W + 2 * BLEED} height={14} fill="#5f3a1f" opacity={0.35} />
      {[1290, 1380, 1480, 1600, 1740].map((py, j) => (
        <g key={py}>
          <rect x={-BLEED} y={py} width={W + 2 * BLEED} height={5} fill={PAL.wood2} opacity={0.55} />
          {[...Array(6)].map((_, i) => <circle key={i} cx={((i * 230 + j * 97) % (W + 200)) - 60} cy={py + 18} r={3.5} fill="#5f3a1f" opacity={0.5} />)}
          {[...Array(3)].map((_, i) => <rect key={i} x={((i * 410 + j * 173) % (W + 300)) - 120} y={py - 32 + (i % 2) * 12} width={140} height={3} rx={1.5} fill="#7f4d2a" opacity={0.3} />)}
        </g>
      ))}
      {rain > 0 && <path d={`M ${-BLEED} ${deckY + 40} L ${W + BLEED} ${deckY + 40}`} stroke="#c9d9e8" strokeWidth={30} opacity={0.06 * rain} />}
      {rain > 0 && <RainSplashes t={t} y0={deckY + 20} y1={deckY + 420} amount={rain} />}
    </g>
  );
};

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
  /** what each hand holds or touches, in the parent's space: registered so tools/validate.mjs fails a hand that is off it */
  grips?: { hand: "handL" | "handR"; at: Pt }[];
  /** the id of the surface this person rests on (a hammock, bed or floor): its contact is measured by tools/validate.mjs */
  restsOn?: string;
  /** hand targets in the parent's space (set by reach/reachBoth): the rig solves each arm to land exactly there */
  handAtL?: Pt; handAtR?: Pt;
  /** seen from behind (climbing a ladder, walking away): the face is not drawn */
  back?: boolean;
  /** knees bend and the hips drop this far (rig units) to reach low; set by reach when a target is below arm's length */
  crouch?: number;
  /** set by restOnFloor: the floor height in the parent's space (registered as that floor's surface) */
  floorAt?: number;
};
/** The person's placement in its parent: feet at (x, y), then lying down, facing and size. Lean is the rig's (about the hips). */
export const personMatrix = (p: PersonProps): Mat =>
  chain(tr(p.x, p.y), rot((p.lie ?? 0) * -90), sc(faceScale(p.face ?? 1) * (p.look.size ?? 1) * (p.scale ?? 1), (p.look.size ?? 1) * (p.scale ?? 1)));
/** A turn squashes the body to 25 % width at its middle rather than to a sliver, then opens the other way. */
const faceScale = (f: number) => Math.sign(f || 1) * (0.25 + 0.75 * Math.abs(f));
/** Steps come from the distance walked (foot locking): the person's own x, along the way they face, in rig units. */
const walkOf = (p: PersonProps) => (p.x * Math.sign(p.face || 1)) / ((p.look.size ?? 1) * (p.scale ?? 1));
const rigOf = (p: PersonProps) => rigPerson(p.look, { t: p.t, armL: p.armL, armR: p.armR, mouth: p.mouth, mood: p.mood, hatOff: p.hatOff, legs: p.legs, lean: p.lean, elbowL: p.elbowL, elbowR: p.elbowR, nod: p.nod, walkX: walkOf(p), crouch: p.crouch,
  handL: p.handAtL ? ap(inv(personMatrix(p)), p.handAtL) : undefined, handR: p.handAtR ? ap(inv(personMatrix(p)), p.handAtR) : undefined });
/** Where one of the person's anchors is in the parent's space (e.g. "hatTop" to drop a hat exactly where it will sit). */
export const personAnchor = (p: PersonProps, name: string): Pt => {
  const r = rigOf(p);
  const local = name === "hatTop" ? barrelHatFrame(r.anchors.headTop) : r.anchors[name];
  return ap(personMatrix(p), local);
};
/** Arm reach in the parent's space for this person (upper arm + forearm, times their size). */
const armReach = (p: PersonProps) => 140 * (p.look.size ?? 1) * (p.scale ?? 1);
/** Pose a person so one hand is exactly on a point (pushing, holding out, touching): the person stands where that hand
 *  reaches the point comfortably (arm at 85 % of its length), and the arm is solved by IK onto it. Contact comes from
 *  the rig, never a guessed offset. The step cycle depends on where they stand, so the spot is settled in two passes. */
export const reach = (p: PersonProps, arm: "armL" | "armR", target: Pt): PersonProps => {
  const sh = arm === "armR" ? "shoulderR" : "shoulderL";
  const f = Math.sign(p.face || 1), L = armReach(p) * 0.85;
  let x = p.x, crouch = p.crouch ?? 0;
  // too low to reach standing: bend the knees (hips drop) until the shoulder is within reach
  const S = (p.look.size ?? 1) * (p.scale ?? 1);
  // (people reach forward, not straight down: the knees bend until the arm points at most about 50 degrees below level)
  const low = target[1] - personAnchor({ ...p, x }, sh)[1] - L * 0.75;
  if (low > 0) crouch = Math.min(80, crouch + low / S);
  p = { ...p, crouch };
  for (let pass = 0; pass < 3; pass++) {
    const s0 = personAnchor({ ...p, x }, sh);
    const dy = target[1] - s0[1];
    const dx = Math.sqrt(Math.max(0, L * L - dy * dy));
    x += target[0] - f * dx - s0[0];
  }
  const key = arm === "armR" ? "handAtR" : "handAtL";
  return { ...p, x, [key]: target, grips: [...(p.grips ?? []), { hand: arm === "armR" ? "handR" : "handL", at: target }] };
};
/** Both hands on two points (holding two things, or one thing with two hands): placed for the near hand, then moved
 *  closer if the far shoulder (which sits behind the body) cannot reach its point; both arms solved by IK. */
export const reachBoth = (p: PersonProps, targetR: Pt, targetL: Pt): PersonProps => {
  const f = Math.sign(p.face || 1), L = armReach(p) * 0.95, S = (p.look.size ?? 1) * (p.scale ?? 1);
  let q = reach(p, "armR", targetR);
  for (let pass = 0; pass < 6; pass++) {
    const s0 = personAnchor(q, "shoulderL");
    const d = Math.hypot(targetL[0] - s0[0], targetL[1] - s0[1]);
    if (d <= L) break;
    const dy = targetL[1] - s0[1];
    if (dy > L * 0.9 && (q.crouch ?? 0) < 80) { q = reach({ ...p, crouch: Math.min(80, (q.crouch ?? 0) + (dy - L * 0.85) / S) }, "armR", targetR); continue; }
    const need = Math.sqrt(Math.max(0, L * L - dy * dy));
    q = { ...q, x: q.x + targetL[0] - f * need - s0[0] };       // step closer; the near arm bends more (IK)
  }
  return { ...q, handAtL: targetL, grips: [{ hand: "handR", at: targetR }, { hand: "handL", at: targetL }] };
};

/** One or both hands on points while the feet stay where they are (reach and reachBoth choose where to stand; this does
 *  not): for a swing, a lift or a handover. The knees bend if a point is too low. A point out of reach fails the grip check. */
export const hold = (p: PersonProps, targetR?: Pt, targetL?: Pt): PersonProps => {
  const L = armReach(p), S = (p.look.size ?? 1) * (p.scale ?? 1);
  let crouch = p.crouch ?? 0;
  for (const [tg, sh] of [[targetR, "shoulderR"], [targetL, "shoulderL"]] as [Pt | undefined, string][]) {
    if (!tg) continue;
    const s0 = personAnchor({ ...p, crouch: 0 }, sh), dx = tg[0] - s0[0], dy = tg[1] - s0[1];
    const can = Math.sqrt(Math.max(0, (L * 0.97) ** 2 - dx * dx));
    if (dy > can) crouch = Math.max(crouch, Math.min(80, (dy - can) / S));
  }
  return { ...p, crouch, handAtR: targetR, handAtL: targetL, grips: [...(targetR ? [{ hand: "handR" as const, at: targetR }] : []), ...(targetL ? [{ hand: "handL" as const, at: targetL }] : [])] };
};

/** Hands on their way to (u 0..1) or back from something: from where the pose itself puts them to the target, then held
 *  exactly on it at u = 1. The body stays where it stands. */
export const handsTo = (p: PersonProps, u: number, targetR?: Pt, targetL?: Pt): PersonProps => {
  if (u <= 0.001) return p;
  const mix = (name: string, tg?: Pt): Pt | undefined => { if (!tg) return undefined; const a = personAnchor(p, name); return [lerp(a[0], tg[0], u), lerp(a[1], tg[1], u)]; };
  return hold(p, mix("handR", targetR), mix("handL", targetL));
};

// ---------------------------------------------------------------- contact (Mitch, 2026-12-28, permanent, every object)
// Things that rest on something touch it the way they would under gravity: no sinking through, no floating. Contact is
// computed from the real outlines (never guessed by eye), and soft supports (hammocks, mattresses, cushions) take the
// shape of what lies on them. tools/validate.mjs measures every registered contact and fails a gap or an overlap.
/** The person's solid body points in the parent's space. */
export const personBody = (p: PersonProps): Pt[] => { const r = rigOf(p); const m = personMatrix(p); return r.body.map((q) => ap(m, q)); };
/** The underside a taut cloth or a flat support makes under a set of points: their lower convex hull (y down), sampled
 *  every `step` px from left to right. Cloth under tension bridges hollows (between head and shoulders, behind the knees)
 *  instead of dipping into them, and nothing of the body is ever below it. */
export const lowerEdge = (pts: Pt[], step = 8): Pt[] => {
  const ps = [...pts].sort((p, q) => p[0] - q[0] || q[1] - p[1]);
  const hull: Pt[] = [];
  const cross = (o: Pt, a: Pt, b: Pt) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  for (const p of ps) {
    if (hull.length && Math.abs(hull[hull.length - 1][0] - p[0]) < 1e-9) continue;   // keep the lowest point per x
    while (hull.length >= 2 && cross(hull[hull.length - 2], hull[hull.length - 1], p) >= 0) hull.pop();
    hull.push(p);
  }
  // every hull corner is kept (so the line never cuts a corner of the body), with extra points every `step` px between
  const out: Pt[] = [hull[0]];
  for (let i = 1; i < hull.length; i++) {
    const A = hull[i - 1], B = hull[i], n = Math.floor((B[0] - A[0]) / step);
    for (let k = 1; k < n; k++) { const u = k / n; out.push([A[0] + (B[0] - A[0]) * u, A[1] + (B[1] - A[1]) * u]); }
    out.push(B);
  }
  return out;
};
/** Moves a person (lying, sitting or standing) straight down or up until the lowest point of its body rests on a floor at
 *  floorY: gravity, so nothing sinks into the floor or floats above it. */
export const restOnFloor = (p: PersonProps, floorY: number): PersonProps => {
  const low = Math.max(...personBody(p).map((q) => q[1]));
  return { ...p, y: p.y + (floorY - low), restsOn: `floor@${Math.round(floorY)}`, floorAt: floorY };
};

/** The barrel hat sits with its bottom 14 px below the top of the head, so its rim covers the head's crown. */
const BARREL_HAT_SCALE = 0.85;
const barrelHatFrame = (headTop: Pt): Pt => [headTop[0], headTop[1] + 14 - 100 * BARREL_HAT_SCALE];
export const BARREL_HAT = { scale: BARREL_HAT_SCALE };

export const Person: React.FC<PersonProps> = (p) => {
  const r = rigOf(p);
  const m = personMatrix(p);
  return (
    <>
    {p.floorAt !== undefined && <Reg kind="surface" id={`floor@${Math.round(p.floorAt)}`} pts={[[-3000, p.floorAt], [3000, p.floorAt]]} meta={{ keep: true }} />}
    {(p.grips ?? []).map((g, i) => <Reg key={i} kind="grip" id={`${p.id ?? p.look.hat ?? "person"}:${g.hand}`} pts={[g.at]} meta={{ actor: p.id ?? (p.look.hat ?? "person"), hand: g.hand }} />)}
    <Group m={m}>
      <ellipse cx={8} cy={4} rx={90} ry={16} fill="#000" opacity={0.15 * (1 - (p.lie ?? 0))} />
      {r.parts.filter((q) => !p.back || !/^(eye|pupil|catch|brow|mouth|teeth|cheek|blush|nose|beard)/i.test(q.id)).map((q, i) => (
        <path key={i} d={q.d} fill={q.fill} stroke={q.stroke} strokeWidth={q.sw} strokeLinecap="round" strokeLinejoin="round" opacity={q.opacity} />
      ))}
      {p.look.hat === "barrel" && (() => { const c = barrelHatFrame(r.anchors.headTop); return <Barrel x={c[0]} y={c[1]} s={BARREL_HAT_SCALE} />; })()}
      {p.holdR && <Group m={r.holdR}>{p.holdR}</Group>}
      <Mark rec={{ kind: "actor", id: p.id ?? (p.look.hat ?? "person"), pts: r.outline, anchors: r.anchors, checks: r.checks, meta: { local: r.local } }} />
      <Mark rec={{ kind: "face", id: (p.id ?? p.look.hat ?? "person") + ":face", pts: r.face }} />
      <Mark rec={{ kind: "upper", id: (p.id ?? p.look.hat ?? "person") + ":body", pts: r.upper }} />
      {p.restsOn && <Mark rec={{ kind: "rests", id: (p.id ?? p.look.hat ?? "person") + ":rests", pts: r.body, meta: { keep: true, on: p.restsOn } }} />}
    </Group>
    </>
  );
};
/** Registers inside the person's own Group, so outlines and anchors are measured in world space. */
const Mark: React.FC<{ rec: Parameters<typeof useRegister>[0] }> = ({ rec }) => { useRegister(rec); return null; };

export const FlyingHat: React.FC<{ x: number; y: number; rot: number; color: string }> = ({ x, y, rot, color }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot})`}>
    <path d="M -74 30 Q -70 -40 4 -40 Q 76 -40 78 30 Z" fill={color} /><rect x={20} y={20} width={90} height={18} rx={9} fill={color} />
    <path d="M -74 30 Q -72 -10 -40 -32 Q -60 0 -56 30 Z" fill="#000" opacity={0.15} />
    <path d="M -20 -36 Q 20 -44 50 -24" stroke="#fff" strokeWidth={6} fill="none" strokeLinecap="round" opacity={0.3} />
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
