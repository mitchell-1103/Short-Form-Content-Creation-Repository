// Shared sets and props for stories that happen inside a ship and in the kitchen (first used by "The Limes That Saved the
// Crew"). Same rules as art.tsx: drawn from code, shaded in each element's own hue, small real details, and secondary
// motion that follows physics (a lantern that sways and flickers, hammocks that rock with the ship, juice that drips).
import React from "react";
import { Mat, Pt, ap, chain, tr, rot, sc } from "./geom";
import { Group } from "./stage";
import { W, H, BLEED, PAL, Reg, clamp, lerp, easeOut, Person, restOnFloor, personAnchor, personBody, lowerEdge } from "./art";
import type { PersonProps } from "./art";
import { tone } from "./rig";

const useUid = () => React.useId().replace(/:/g, "");
export const LIME = { skin: "#7cc243", skin2: "#4f9a2c", pith: "#eef6c8", flesh: "#b6e05a", flesh2: "#93cc3c" };
export const SICK_SKIN = "#cfd6a6";

// ---------------------------------------------------------------- the inside of the ship
/** Below deck: dark planked walls with ribs, a ceiling beam, a round porthole with the sea moving outside, and a lantern
 *  that sways with the ship and flickers. night darkens the porthole and makes the lantern the main light. */
export const BelowDeck: React.FC<{ t: number; night?: number; lantern?: number; floorY?: number }> = ({ t, night = 0, lantern = 1, floorY = 1240 }) => {
  const id = useUid();
  const sway = Math.sin(t * 1.3) * 7;
  const flick = 0.85 + Math.sin(t * 17) * 0.05 + Math.sin(t * 7.3) * 0.06;
  const lx = 560, ly = 470;
  return (
    <g>
      <defs>
        <linearGradient id={`wl${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={night ? "#2c1f19" : "#5a3a26"} /><stop offset="1" stopColor={night ? "#3d2a1f" : "#7a5032"} /></linearGradient>
        <linearGradient id={`fl${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={night ? "#4a3222" : "#8b5a34"} /><stop offset="1" stopColor={night ? "#2d1f16" : "#6a4426"} /></linearGradient>
        <radialGradient id={`lg${id}`}><stop offset="0" stopColor="#ffd98a" stopOpacity={0.55 * lantern * flick} /><stop offset="1" stopColor="#ffd98a" stopOpacity={0} /></radialGradient>
        <radialGradient id={`sea${id}`} cx="0.5" cy="0.6"><stop offset="0" stopColor={night ? "#2b4a6a" : "#9fdcd6"} /><stop offset="1" stopColor={night ? "#14263c" : "#5aa9a8"} /></radialGradient>
        <clipPath id={`ph${id}`}><circle cx={210} cy={620} r={78} /></clipPath>
      </defs>
      <rect x={-BLEED} y={-BLEED} width={W + 2 * BLEED} height={floorY + BLEED} fill={`url(#wl${id})`} />
      {/* wall planks with seams and nail heads */}
      {Array.from({ length: 14 }, (_, i) => -BLEED + 60 + i * 120).map((py, i) => py < floorY && (
        <g key={py}>
          <rect x={-BLEED} y={py} width={W + 2 * BLEED} height={4} fill="#000" opacity={0.25} />
          {[...Array(8)].map((_, j) => <circle key={j} cx={((j * 197 + i * 71) % (W + 400)) - 200} cy={py + 14} r={3} fill="#1e140e" opacity={0.5} />)}
        </g>
      ))}
      {/* curved ribs of the hull */}
      {[-40, 380, 800, 1120].map((rx) => (
        <g key={rx}>
          <path d={`M ${rx} ${-BLEED} Q ${rx + 40} ${floorY / 2} ${rx} ${floorY}`} stroke={night ? "#24180f" : "#4a2f1c"} strokeWidth={46} fill="none" />
          <path d={`M ${rx + 14} ${-BLEED} Q ${rx + 54} ${floorY / 2} ${rx + 14} ${floorY}`} stroke={night ? "#4a3322" : "#8a5c3a"} strokeWidth={6} fill="none" opacity={0.6} />
        </g>
      ))}
      <rect x={-BLEED} y={300} width={W + 2 * BLEED} height={54} fill={night ? "#2a1c13" : "#4f3220"} />
      <rect x={-BLEED} y={300} width={W + 2 * BLEED} height={8} fill="#a8774f" opacity={0.35} />
      {/* porthole: brass ring, glass and the sea rocking past */}
      <circle cx={210} cy={620} r={96} fill="#8a6a2e" />
      <circle cx={210} cy={620} r={86} fill="#d8b65a" />
      <g clipPath={`url(#ph${id})`}>
        <rect x={120} y={530} width={180} height={180} fill={night ? "#0f1a2c" : "#cdeef0"} />
        <path d={`M 100 ${640 + Math.sin(t * 1.3) * 18} Q 210 ${620 + Math.sin(t * 1.3 + 1) * 18} 320 ${640 + Math.sin(t * 1.3 + 2) * 18} L 320 720 L 100 720 Z`} fill={`url(#sea${id})`} />
        {night ? <circle cx={250} cy={575} r={14} fill="#f4f1d0" opacity={0.9} /> : null}
        <path d="M 160 560 Q 180 545 205 548" stroke="#fff" strokeWidth={8} opacity={0.5} fill="none" strokeLinecap="round" />
      </g>
      {[0, 60, 120, 180, 240, 300].map((a) => <circle key={a} cx={210 + Math.cos((a * Math.PI) / 180) * 91} cy={620 + Math.sin((a * Math.PI) / 180) * 91} r={5} fill="#6e5320" />)}
      {/* floor */}
      <rect x={-BLEED} y={floorY} width={W + 2 * BLEED} height={H - floorY + BLEED} fill={`url(#fl${id})`} />
      <rect x={-BLEED} y={floorY} width={W + 2 * BLEED} height={12} fill="#000" opacity={0.3} />
      {[1310, 1420, 1560, 1730].map((py) => <rect key={py} x={-BLEED} y={py} width={W + 2 * BLEED} height={4} fill="#000" opacity={0.2} />)}
      {/* lantern on a chain from the beam: glow first, so everything in the room sits in its light */}
      <circle cx={lx + sway * 3} cy={ly + 80} r={520} fill={`url(#lg${id})`} />
      <Lantern x={lx} y={354} t={t} sway={sway} lit={lantern * flick} />
    </g>
  );
};

export const Lantern: React.FC<{ x: number; y: number; t: number; sway: number; lit: number }> = ({ x, y, sway, lit }) => (
  <g transform={`translate(${x} ${y}) rotate(${sway})`}>
    <Reg kind="prop" id="lantern" pts={[[-40, 0], [40, 0], [40, 200], [-40, 200]]} meta={{ backdrop: true }} />
    {[0, 22, 44, 66].map((cy) => <ellipse key={cy} cx={0} cy={cy + 10} rx={5} ry={10} fill="none" stroke="#3b3f46" strokeWidth={4} />)}
    <path d="M -30 92 L 30 92 L 20 80 L -20 80 Z" fill="#2f343b" />
    <rect x={-34} y={92} width={68} height={90} rx={10} fill="#ffe9a8" opacity={0.35 + 0.5 * lit} />
    <ellipse cx={0} cy={140} rx={14} ry={24} fill="#ffcf5a" opacity={lit} />
    <ellipse cx={0} cy={146} rx={6} ry={12} fill="#fff7d6" opacity={lit} />
    {[-34, 30].map((bx) => <rect key={bx} x={bx} y={92} width={6} height={90} fill="#2f343b" />)}
    <rect x={-38} y={180} width={76} height={14} rx={5} fill="#2f343b" />
    <path d="M -24 100 Q -28 130 -24 170" stroke="#fff" strokeWidth={4} opacity={0.4} fill="none" />
  </g>
);

/** A canvas hammock slung between two hooks, rocking with the ship, with a person lying in it. Contact is real
 *  (Mitch, 2026-12-28): the sleeper is lowered by gravity until their back rests at the hammock's lowest point, and the
 *  soft canvas takes the shape of the body under them (it follows the body's own lower outline), running taut from the
 *  body's ends up to the hooks. The near edge wraps a little over the body's lower side, as cloth does. */
/** The sleeper as the hammock lays them (resting on its canvas), and any of their anchors in the hammock's parent's space:
 *  whoever feeds or touches them aims at this, not at a guessed spot. */
const hammockM = (x: number, y: number, t: number): Mat => chain(tr(x, y), rot(Math.sin(t * 1.3 + x * 0.01) * 3));
export const sleeperAnchor = (x: number, y: number, t: number, sleeper: PersonProps, name: string): Pt =>
  ap(hammockM(x, y, t), personAnchor(restOnFloor({ ...sleeper, lie: 1 }, 0), name));
export const Hammock: React.FC<{ x: number; y: number; w?: number; t: number; sleeper?: PersonProps; id?: string }> = ({ x, y, w = 440, t, sleeper, id = "hammock" }) => {
  const hookY = -120, hx = w / 2 + 40;
  let canvasTop: Pt[] = [[-w / 2, 0], [0, 40], [w / 2, 0]];
  let sl: PersonProps | undefined;
  if (sleeper) {
    sl = restOnFloor({ ...sleeper, lie: 1 }, 0);          // the body's lowest point rests at the hammock's low point
    canvasTop = lowerEdge(personBody(sl), 10);
  }
  const L = canvasTop[0], R = canvasTop[canvasTop.length - 1];
  // taut cloth beyond the body: straight from the body's ends toward the hooks, ending where the ropes begin
  const ext = (p: Pt, hook: Pt, k: number): Pt => [lerp(p[0], hook[0], k), lerp(p[1], hook[1], k)];
  const cL = ext(L, [-hx, hookY], 0.45), cR = ext(R, [hx, hookY], 0.45);
  const top: Pt[] = [cL, ...canvasTop, cR];
  const under: Pt[] = top.map(([px, py], i) => [px, py + (i === 0 || i === top.length - 1 ? 6 : 16)] as Pt).reverse();
  const lip: Pt[] = top.map(([px, py], i) => [px, py - (i === 0 || i === top.length - 1 ? 0 : 18)] as Pt);
  const path = (pts: Pt[]) => "M " + pts.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" L ") + " Z";
  return (
    <Group m={hammockM(x, y, t)}>
      <Reg kind="prop" id={id} pts={[[-hx, hookY], [hx, Math.max(...under.map((p) => p[1]))]]} />
      <Reg kind="surface" id={id + ":canvas"} pts={canvasTop} meta={{ keep: true }} />
      <path d={`M ${-hx} ${hookY} L ${cL[0]} ${cL[1]} M ${hx} ${hookY} L ${cR[0]} ${cR[1]}`} stroke="#d9c7a0" strokeWidth={5} />
      {[-hx, hx].map((hxx) => <circle key={hxx} cx={hxx} cy={hookY} r={7} fill="#56616d" />)}
      {/* the underside of the canvas, shaded */}
      <path d={path([...top, ...under])} fill="#cdbf9f" />
      {sl && <Person {...sl} floorAt={undefined} restsOn={id + ":canvas"} />}
      {/* the near edge of the canvas, hugging the body's lower side */}
      <path d={path([...lip, ...top.slice().reverse()])} fill="#e8dcc0" />
      <path d={"M " + lip.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" L ")} stroke="#f6eedb" strokeWidth={3} fill="none" opacity={0.8} />
      <path d={"M " + top.map((p) => `${p[0].toFixed(1)} ${(p[1] + 8).toFixed(1)}`).join(" L ")} stroke="#bfae88" strokeWidth={3} fill="none" opacity={0.6} strokeDasharray="2 14" />
    </Group>
  );
};

/** A ladder up to a square hatch of light. glow: how much light comes down through the hatch. */
export const Ladder: React.FC<{ x: number; top: number; bottom: number; glow?: number }> = ({ x, top, bottom, glow = 0 }) => (
  <g>
    <Reg kind="prop" id="ladder" pts={[[x - 80, top], [x + 80, bottom]]} />
    <rect x={x - 110} y={top - 160} width={220} height={150} fill="#f6e7b0" opacity={0.15 + 0.6 * glow} />
    <rect x={x - 110} y={top - 20} width={220} height={20} fill="#2a1c13" />
    {[-1, 1].map((s) => <rect key={s} x={x + s * 70 - 9} y={top - 10} width={18} height={bottom - top + 10} rx={6} fill={PAL.wood} />)}
    {Array.from({ length: Math.floor((bottom - top) / 90) }, (_, i) => top + 50 + i * 90).map((ry) => (
      <g key={ry}><rect x={x - 64} y={ry} width={128} height={14} rx={6} fill={PAL.wood3} /><rect x={x - 64} y={ry + 10} width={128} height={4} fill="#5f3a1f" opacity={0.4} /></g>
    ))}
  </g>
);

/** A square hatch in the deck: open (dark hole with a ladder top) or slammed shut with an iron bolt. */
/** How far the lid stands up: 1 flat and shut, below 0 raised on its hinge. */
export const lidK = (open: number) => lerp(1, -1.2, open);
export const Hatch: React.FC<{ x: number; y: number; open: number; bolt?: number; s?: number }> = ({ x, y, open, bolt = 0, s = 1 }) => (
  <Group m={chain(tr(x, y), sc(s))}>
    <Reg kind="prop" id="hatch" pts={[[-150, -250], [150, 60]]} />
    <path d="M -140 0 L 140 0 L 120 50 L -120 50 Z" fill="#1a110b" />
    <path d="M -60 50 L -60 10 M 60 50 L 60 10 M -60 30 L 60 30" stroke={PAL.wood} strokeWidth={10} opacity={0.8} />
    {/* the lid swings up on its hinge at the back edge */}
    <g transform={`translate(0 0) scale(1 ${lidK(open)})`}>
      <path d="M -150 0 L 150 0 L 132 52 L -132 52 Z" fill={PAL.wood3} />
      {[-90, -30, 30, 90].map((px) => <path key={px} d={`M ${px} 2 L ${px * 0.88} 50`} stroke="#7f4d2a" strokeWidth={4} opacity={0.6} />)}
      <rect x={-136} y={20} width={272} height={8} fill="#56616d" />
      {bolt > 0 && <rect x={lerp(-40, 30, bolt)} y={30} width={80} height={16} rx={6} fill="#8b99a8" stroke="#3c4652" strokeWidth={3} />}
    </g>
  </Group>
);

// ---------------------------------------------------------------- kitchen
/** The ship's kitchen: shelves with jars, pots hanging from hooks that swing with the ship, and a sturdy table. */
export const Galley: React.FC<{ t: number; tableY?: number; /** false: draw <GalleyTable/> yourself, in front of whoever stands behind it */ table?: boolean }> = ({ t, tableY = 1120, table = true }) => {
  const id = useUid();
  const swing = Math.sin(t * 1.3);
  return (
    <g>
      <BelowDeck t={t} lantern={0.6} />
      <defs><linearGradient id={`tb${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#c98a52" /><stop offset="1" stopColor="#8b5631" /></linearGradient></defs>
      {/* shelf with jars */}
      <rect x={620} y={560} width={360} height={18} rx={4} fill={PAL.wood2} />
      {[660, 730, 800, 880].map((jx, i) => (
        <g key={jx}>
          <rect x={jx} y={560 - 70 - (i % 2) * 14} width={50} height={70 + (i % 2) * 14} rx={10} fill={["#cfe7e2", "#f2d9a4", "#e8c3b8", "#d7e6b8"][i]} opacity={0.9} />
          <rect x={jx + 6} y={560 - 64 - (i % 2) * 14} width={8} height={48} rx={4} fill="#fff" opacity={0.5} />
          <rect x={jx - 3} y={560 - 80 - (i % 2) * 14} width={56} height={12} rx={4} fill={PAL.wood2} />
        </g>
      ))}
      {/* pots on hooks */}
      {[[700, 1.0], [860, 0.8]].map(([px, s], i) => (
        <g key={px} transform={`translate(${px} 354) rotate(${swing * 6 * (i ? -1 : 1)})`}>
          <line x1={0} y1={0} x2={0} y2={90} stroke="#3b3f46" strokeWidth={4} />
          <g transform={`translate(0 90) scale(${s})`}>
            <path d="M -60 20 Q -60 100 0 104 Q 60 100 60 20 Z" fill="#59636f" />
            <path d="M -50 30 Q -50 90 -10 98" stroke="#9aa6b3" strokeWidth={8} fill="none" opacity={0.7} />
            <rect x={-66} y={10} width={132} height={16} rx={6} fill="#6f7a86" />
            <path d="M -20 10 Q 0 -20 20 10" stroke="#3b3f46" strokeWidth={6} fill="none" />
          </g>
        </g>
      ))}
      {table && <GalleyTable y={tableY} />}
    </g>
  );
};
/** The kitchen's work table: someone working at it stands behind it, so it is drawn after them. */
export const GalleyTable: React.FC<{ y?: number }> = ({ y: tableY = 1120 }) => {
  const id = useUid();
  return (
    <g>
      <defs><linearGradient id={`tb${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#c98a52" /><stop offset="1" stopColor="#8b5631" /></linearGradient></defs>
      <rect x={-BLEED} y={tableY} width={W + 2 * BLEED} height={40} rx={8} fill={`url(#tb${id})`} />
      <rect x={-BLEED} y={tableY} width={W + 2 * BLEED} height={6} fill="#f2c08f" opacity={0.5} />
      <rect x={-BLEED} y={tableY + 40} width={W + 2 * BLEED} height={H} fill="#5a3a26" />
      {[120, 960].map((lx) => <rect key={lx} x={lx} y={tableY + 40} width={34} height={260} fill="#4a2f1c" />)}
    </g>
  );
};

// ---------------------------------------------------------------- limes
/** A lime: whole (a glossy round fruit with a stem dimple, pores and a glint) or cut (a half showing pith and segments).
 *  cut: 0 whole, 1 two halves apart. squeeze: drops of juice falling from the half. */
export const Lime: React.FC<{ x: number; y: number; s?: number; r?: number; cut?: number; /** 0..1: a bite taken out of its right side (turn it with r) */ bite?: number }> =
  ({ x, y, s = 1, r = 0, cut = 0, bite = 0 }) => {
  const id = useUid();
  const gap = easeOut(cut) * 46;
  return (
    <Group m={chain(tr(x, y), rot(r), sc(s))}>
      <Reg kind="prop" id="lime" pts={[[-60 - gap, -50], [60 + gap, 50]]} />
      <Reg kind="effect" id="cut" meta={{ k: cut }} />
      <Reg kind="effect" id="bite" meta={{ k: bite }} />
      <defs>
        <radialGradient id={`lm${id}`} cx="0.35" cy="0.3"><stop offset="0" stopColor="#c8ec7a" /><stop offset="0.55" stopColor={LIME.skin} /><stop offset="1" stopColor={LIME.skin2} /></radialGradient>
        <radialGradient id={`lf${id}`} cx="0.5" cy="0.5"><stop offset="0" stopColor="#e6f7a8" /><stop offset="1" stopColor={LIME.flesh2} /></radialGradient>
      </defs>
      {cut < 0.02 ? (
        <g mask={bite > 0 ? `url(#bm${id})` : undefined}>
          {bite > 0 && (
            <mask id={`bm${id}`}><rect x={-80} y={-70} width={160} height={140} fill="#fff" />
              {[[50, -15], [52, 12], [42, 0]].map(([bx, by], i) => <circle key={i} cx={bx + 26 * (1 - bite)} cy={by} r={17} fill="#000" />)}
            </mask>
          )}
          <ellipse cx={0} cy={0} rx={56} ry={46} fill={`url(#lm${id})`} />
          {bite > 0 && <clipPath id={`bc${id}`}><ellipse cx={0} cy={0} rx={56} ry={46} /></clipPath>}
          {bite > 0 ? <g clipPath={`url(#bc${id})`}>{[[50, -15], [52, 12], [42, 0]].map(([bx, by], i) => <circle key={i} cx={bx + 26 * (1 - bite)} cy={by} r={29} fill={i < 2 ? LIME.pith : `url(#lf${id})`} />)}</g>
            : <ellipse cx={52} cy={-2} rx={8} ry={6} fill={LIME.skin2} />}
          {[[-20, 10], [6, 22], [24, -6], [-30, -14], [10, -24]].map(([px, py], i) => <circle key={i} cx={px} cy={py} r={2.2} fill={LIME.skin2} opacity={0.5} />)}
          <path d="M -34 -24 Q -20 -36 -2 -36" stroke="#fff" strokeWidth={7} strokeLinecap="round" fill="none" opacity={0.7} />
        </g>
      ) : (
        [-1, 1].map((side) => (
          <g key={side} transform={`translate(${side * gap} 0)`}>
            {/* the outside of the half behind, the cut face in front */}
            <path d={side < 0 ? "M 0 -46 A 56 46 0 0 0 0 46 Z" : "M 0 -46 A 56 46 0 0 1 0 46 Z"} fill={`url(#lm${id})`} />
            <ellipse cx={side * 2} cy={0} rx={16} ry={44} fill={LIME.pith} />
            <ellipse cx={side * 2} cy={0} rx={12} ry={38} fill={`url(#lf${id})`} />
            {[-28, -10, 10, 28].map((sy) => <path key={sy} d={`M ${side * 2 - 10} ${sy} L ${side * 2 + 10} ${sy}`} stroke={LIME.pith} strokeWidth={2.5} />)}
          </g>
        ))
      )}
    </Group>
  );
};

/** Where to hold each half of a lime drawn with <Lime x y s r cut>: the middle of each half's rind, in the parent's space.
 *  [left half, right half]. Hands use these, so both halves are always held (Mitch, 2026-12-28). */
export const limeGrips = (x: number, y: number, s = 1, r = 0, cut = 1): [Pt, Pt] => {
  const gap = easeOut(cut) * 46;
  const m = chain(tr(x, y), rot(r), sc(s));
  const at = (lx: number, ly: number): Pt => [m[0] * lx + m[2] * ly + m[4], m[1] * lx + m[3] * ly + m[5]];
  return [at(-gap - 30, 0), at(gap + 30, 0)];
};

/** A wooden crate: slats with grain and nails, filled with limes. tip turns it so the limes tumble out (lid side first). */
export const Crate: React.FC<{ x: number; y: number; s?: number; r?: number; full?: number; t?: number }> = ({ x, y, s = 1, r = 0, full = 1 }) => {
  const id = useUid();
  return (
    <Group m={chain(tr(x, y), rot(r), sc(s))}>
      <Reg kind="prop" id="crate" pts={[[-130, -150], [130, 90]]} />
      <defs><linearGradient id={`cr${id}`} x1="0" y1="0" x2="1" y2="0"><stop offset="0" stopColor="#b07a45" /><stop offset="0.5" stopColor="#d9a26a" /><stop offset="1" stopColor="#9a6436" /></linearGradient></defs>
      {full > 0 && [[-80, -70], [-25, -82], [32, -74], [86, -66], [-52, -100], [6, -112], [60, -98]].slice(0, Math.round(7 * full)).map(([lx, ly], i) => (
        <Lime key={i} x={lx} y={ly} s={0.78} r={i * 37} />
      ))}
      <rect x={-130} y={-60} width={260} height={150} rx={8} fill={`url(#cr${id})`} />
      {[-60, -10, 40].map((sy) => <rect key={sy} x={-130} y={sy + 44} width={260} height={6} fill="#7f4d2a" opacity={0.5} />)}
      {[-118, 106].map((px) => <rect key={px} x={px} y={-60} width={14} height={150} fill="#8a5530" />)}
      {[[-111, -48], [113, -48], [-111, 76], [113, 76]].map(([nx, ny], i) => <circle key={i} cx={nx} cy={ny} r={4} fill="#3b2a20" />)}
      <path d="M -100 -40 Q 0 -34 100 -40" stroke="#f2c08f" strokeWidth={4} opacity={0.5} fill="none" />
    </Group>
  );
};

/** A tin cup with water in it, tinted by lime juice; held things hang from a hand frame, so (0,0) is the grip. */
export const Cup: React.FC<{ x?: number; y?: number; s?: number; r?: number; lime?: number; t?: number }> = ({ x = 0, y = 0, s = 1, r = 0, lime = 1, t = 0 }) => (
  <Group m={chain(tr(x, y), rot(r), sc(s))}>
    <Reg kind="prop" id="cup" pts={[[-40, -70], [50, 30]]} />
    <path d="M -34 -60 L 34 -60 L 28 26 Q 0 34 -28 26 Z" fill="#9aa6b3" />
    <path d="M 34 -40 Q 62 -30 34 0" stroke="#7d8996" strokeWidth={9} fill="none" />
    <ellipse cx={0} cy={-60} rx={34} ry={9} fill={lime ? "#cfe98a" : "#bfe3ea"} />
    <ellipse cx={Math.sin(t * 3) * 6} cy={-61} rx={14} ry={3} fill="#fff" opacity={0.6} />
    <path d="M -24 -50 L -20 18" stroke="#e8eef3" strokeWidth={6} strokeLinecap="round" opacity={0.7} />
  </Group>
);

/** A kitchen knife: wooden handle with rivets, a steel blade shaded to a bright edge. (0,0) is the grip. */
export const Knife: React.FC<{ x?: number; y?: number; r?: number; s?: number }> = ({ x = 0, y = 0, r = 0, s = 1 }) => (
  <Group m={chain(tr(x, y), rot(r), sc(s))}>
    <Reg kind="prop" id="knife" pts={[[-10, -170], [30, 40]]} />
    <rect x={-10} y={-20} width={20} height={70} rx={8} fill={PAL.wood2} />
    {[0, 26].map((ry) => <circle key={ry} cx={0} cy={ry} r={3} fill="#d8dee5" />)}
    <path d="M -9 -20 L -9 -150 Q 10 -170 22 -120 L 9 -20 Z" fill="#c7d0da" />
    <path d="M 14 -130 Q 18 -80 9 -24" stroke="#fff" strokeWidth={4} fill="none" />
  </Group>
);

/** The ship's food for months: a hard loaf, a slab of salted meat and a plate. */
export const ShipFood: React.FC<{ x: number; y: number; s?: number }> = ({ x, y, s = 1 }) => (
  <Group m={chain(tr(x, y), sc(s))}>
    <Reg kind="prop" id="food" pts={[[-220, -110], [220, 50]]} />
    <ellipse cx={0} cy={20} rx={220} ry={42} fill="#d8dde3" />
    <ellipse cx={0} cy={12} rx={180} ry={30} fill="#eef1f4" />
    {/* hard bread */}
    <path d="M -170 0 Q -170 -90 -80 -96 Q 10 -90 10 0 Z" fill="#c98a52" />
    <path d="M -150 -30 Q -110 -70 -60 -64" stroke="#e8b47c" strokeWidth={8} fill="none" strokeLinecap="round" />
    {[-130, -90, -50].map((cx) => <path key={cx} d={`M ${cx} -70 l 14 -10`} stroke="#8b5631" strokeWidth={5} strokeLinecap="round" />)}
    {/* salted meat */}
    <path d="M 20 2 Q 30 -70 120 -60 Q 190 -50 170 4 Z" fill="#c4605a" />
    <path d="M 40 -10 Q 70 -48 140 -40" stroke="#f3d6cf" strokeWidth={8} fill="none" opacity={0.8} />
    {[[70, -20], [110, -34], [140, -14], [90, -44]].map(([cx, cy], i) => <circle key={i} cx={cx} cy={cy} r={4} fill="#fff" opacity={0.85} />)}
  </Group>
);

// ---------------------------------------------------------------- the science, as a picture
/** The body's "glue", drawn close up: round cells held together by rope-like strands. strength 1 = every strand tight and
 *  bright; 0 = strands snapped and drooping, cells drifting apart. vitC: little green dots flowing in to repair it. */
export const GlueMesh: React.FC<{ t: number; strength: number; vitC?: number; /** where the vitamin C comes in (its dots flow from there to every cell); without it they flow in from all around */ vitFrom?: Pt; cx?: number; cy?: number; s?: number; tint?: string }> =
  ({ t, strength, vitC = 0, vitFrom, cx = 497, cy = 760, s = 1, tint = "#f3b3a6" }) => {
  const id = useUid();
  const cells: Pt[] = [];
  for (let r = 0; r < 4; r++) for (let c = 0; c < 3; c++) cells.push([(c - 1) * 230 + (r % 2 ? 115 : 0) - 57, (r - 1.5) * 190]);
  const drift = 1 - strength;
  const pos = cells.map(([x, y], i) => [x * (1 + drift * 0.18) + Math.sin(t * 1.2 + i) * 4 * drift, y * (1 + drift * 0.18) + drift * 26 + Math.cos(t * 1.1 + i) * 4] as Pt);
  const links: [number, number][] = [];
  pos.forEach((a, i) => pos.forEach((b, j) => { if (j > i && Math.hypot(a[0] - b[0], a[1] - b[1]) < 300 * (1 + drift * 0.2)) links.push([i, j]); }));
  return (
    <Group m={chain(tr(cx, cy), sc(s))}>
      <Reg kind="prop" id="glue" pts={[[-420, -420], [420, 420]]} />
      <defs>
        <radialGradient id={`cl${id}`} cx="0.4" cy="0.35"><stop offset="0" stopColor={tone(tint, 0.25)} /><stop offset="1" stopColor={tone(tint, -0.15)} /></radialGradient>
        <radialGradient id={`bg${id}`}><stop offset="0" stopColor={tone(tint, 0.35)} /><stop offset="1" stopColor={tone(tint, 0.05)} /></radialGradient>
      </defs>
      <circle r={430} fill={`url(#bg${id})`} />
      <circle r={430} fill="none" stroke="#ffffff" strokeWidth={14} opacity={0.7} />
      {links.map(([i, j], k) => {
        const a = pos[i], b = pos[j];
        const snap = clamp((0.55 - strength) * 3 + ((k * 37) % 10) / 30);   // weaker glue: strands break one by one
        const sag = 20 + 70 * snap;
        const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2 + sag;
        if (snap > 0.6) {
          // a broken strand: two loose ends hanging from each cell
          return (
            <g key={k} opacity={0.7}>
              <path d={`M ${a[0]} ${a[1]} Q ${lerp(a[0], mx, 0.4)} ${a[1] + 40} ${lerp(a[0], mx, 0.45)} ${a[1] + 80}`} stroke="#f7e7b5" strokeWidth={9} fill="none" strokeLinecap="round" />
              <path d={`M ${b[0]} ${b[1]} Q ${lerp(b[0], mx, 0.4)} ${b[1] + 40} ${lerp(b[0], mx, 0.45)} ${b[1] + 80}`} stroke="#f7e7b5" strokeWidth={9} fill="none" strokeLinecap="round" />
            </g>
          );
        }
        return (
          <g key={k}>
            <path d={`M ${a[0]} ${a[1]} Q ${mx} ${my - 10 * strength} ${b[0]} ${b[1]}`} stroke="#e9cf86" strokeWidth={14} fill="none" strokeLinecap="round" />
            <path d={`M ${a[0]} ${a[1]} Q ${mx} ${my - 10 * strength} ${b[0]} ${b[1]}`} stroke="#fff6d2" strokeWidth={5} fill="none" strokeLinecap="round" opacity={0.4 + 0.5 * strength} strokeDasharray="18 12" strokeDashoffset={-t * 20} />
          </g>
        );
      })}
      {pos.map(([x, y], i) => (
        <g key={i}>
          <circle cx={x} cy={y} r={70} fill={`url(#cl${id})`} />
          <circle cx={x + 8} cy={y + 6} r={22} fill={tone(tint, -0.3)} opacity={0.6} />
          <path d={`M ${x - 40} ${y - 30} Q ${x - 24} ${y - 50} ${x} ${y - 52}`} stroke="#fff" strokeWidth={8} fill="none" strokeLinecap="round" opacity={0.55} />
        </g>
      ))}
      {vitC > 0 && Array.from({ length: 18 }, (_, k) => {
        const ph = (t * 0.35 + k / 18) % 1;
        const ang = k * 2.4;
        const r = lerp(430, 60, ph);
        if (vitFrom) {
          const [fx, fy] = [(vitFrom[0] - cx) / s, (vitFrom[1] - cy) / s], [px, py] = pos[(k * 5) % pos.length];
          return <circle key={k} cx={lerp(fx, px, ph)} cy={lerp(fy, py, ph)} r={13} fill="#9ad94a" stroke="#eaffc0" strokeWidth={4} opacity={vitC * Math.min(1, (1 - ph) * 3)} />;
        }
        return <circle key={k} cx={Math.cos(ang) * r} cy={Math.sin(ang) * r} r={13} fill="#9ad94a" stroke="#eaffc0" strokeWidth={4} opacity={vitC * Math.min(1, (1 - ph) * 3)} />;
      })}
    </Group>
  );
};

/** A round "vitamin C" meter that fills with green. Its label is drawn only when the voice says those words. */
export const Meter: React.FC<{ x: number; y: number; k: number; label?: string; labelK?: number; s?: number }> = ({ x, y, k, label, labelK = 1, s = 1 }) => (
  <Group m={chain(tr(x, y), sc(s))}>
    <Reg kind="prop" id="meter" pts={[[-150, -150], [150, 150]]} />
    <circle r={140} fill="#f4f6f0" />
    <circle r={140} fill="none" stroke="#dfe5d6" strokeWidth={26} />
    <circle r={140} fill="none" stroke="#7cc243" strokeWidth={26} strokeDasharray={`${880 * k} 880`} transform="rotate(-90)" strokeLinecap="round" />
    <Lime x={0} y={0} s={1.25} />
    {label && labelK > 0.05 && <Reg kind="label" id={"meter:" + label} pts={[[-label.length * 19, 165], [label.length * 19, 222]]} />}
    {label && <text x={0} y={210} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={54} fill="#26304a" opacity={labelK}>{label}</text>}
  </Group>
);

/** A small rounded label, used only for a few words the voice is saying at that moment. */
export const Chip: React.FC<{ x: number; y: number; text: string; k: number; color?: string; s?: number }> = ({ x, y, text, k, color = "#ffffff", s = 1 }) => {
  const w = text.length * 36 + 64;                   // the widest capitals at this size, so the words always fit inside
  return (
    <Group m={chain(tr(x, y), sc(s * (0.6 + 0.4 * k)))}>
      {k > 0.05 && <Reg kind="label" id={"chip:" + text} pts={[[-w / 2, -44], [w / 2, 44]]} />}
      <g opacity={clamp(k * 2)}>
        <rect x={-w / 2} y={-44} width={w} height={88} rx={44} fill={color} />
        <rect x={-w / 2 + 10} y={-36} width={w - 20} height={16} rx={8} fill="#fff" opacity={0.35} />
        <text x={0} y={16} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={48} fill="#26304a">{text}</text>
      </g>
    </Group>
  );
};
