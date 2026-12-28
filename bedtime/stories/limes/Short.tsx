// "The Limes That Saved the Crew": every scene starts on its sentence's first word and every event lands on the
// word that names it (times come from words.json, made from the real narration by Whisper).
import React from "react";
import { AbsoluteFill, Audio, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { loadFont as loadMontserrat } from "@remotion/google-fonts/Montserrat";
import {
  W, H, SAFE, CX, PAL, BLEED, Reg, LOOKS, Sky, Sea, Ship, Barrel, Bulb, Person, reachBoth, hold, handsTo, personAnchor, ShipDeck,
  clamp, ease, easeOut, step, pop, lerp,
} from "../../remotion/art";
import { BelowDeck, Hammock, Ladder, Hatch, lidK, Galley, sleeperAnchor, Lime, Crate, Cup, Knife, ShipFood, GlueMesh, Meter, Chip, LIME, SICK_SKIN, limeGrips } from "../../remotion/galley";
import { WORK, workAt, strike, Act, Drops, Splash, thrown, climb, fallTime } from "../../remotion/action";
import type { Look } from "../../remotion/rig";
import timing from "../../remotion/public/limes/words.json";
import framing from "./framing.json";
import { Mat, Pt, I, ap, chain, tr, rot, sc } from "../../remotion/geom";
import { Group, collect, useRegister } from "../../remotion/stage";

loadMontserrat("normal", { weights: ["800", "900"], subsets: ["latin"] });

type Word = { w: string; start: number; end: number };
type Line = { text: string; start: number; end: number; words: Word[] };
export const LINES: Line[] = (timing as any).lines;
export const DURATION: number = (timing as any).duration;

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9']/g, "");
/** Global time of the n-th occurrence of `word` in line i (start of the word). Falls back to the line start. */
const at = (i: number, word: string, n = 0, edge: "start" | "end" = "start") => {
  const hits = LINES[i].words.filter((w) => norm(w.w) === norm(word));
  const h = hits[n] ?? hits[0];
  return h ? h[edge] : LINES[i].start;
};
const sceneStart = (i: number) => (i === 0 ? 0 : LINES[i].start - 0.05);
const sceneEnd = (i: number) => (i + 1 < LINES.length ? LINES[i + 1].start - 0.05 : DURATION + 1);

// ---------------------------------------------------------------- camera
// Every scene's camera is a matrix in the shared hierarchy. tools/validate.mjs measures what each scene shows and writes a
// per-scene correction to framing.json (fill the safe area, nothing important cut off, faces clear of the captions); the
// camera applies it on top of the scene's own move, so the shot keeps its motion and the framing is fixed automatically.
const SceneCtx = React.createContext(0);
const FRAMING = framing as unknown as Record<string, Mat>;
/** fill: how much of the safe height the scene's subjects should span (0.5 for people; diagrams ask for more). */
const Cam: React.FC<{ z?: number; x?: number; y?: number; shake?: number; fill?: number; t: number; children: React.ReactNode }> =
  ({ z = 1, x = W / 2, y = H / 2, shake = 0, fill, t, children }) => {
  const scene = React.useContext(SceneCtx);
  const sx = Math.sin(t * 47) * shake * 14, sy = Math.cos(t * 39) * shake * 14;
  const fix = FRAMING[String(scene)] ?? I;
  useRegister({ kind: "check", id: "cam", meta: { scene, fill } });
  return <Group m={chain(fix, tr(W / 2 + sx, H / 2 + sy), sc(z), tr(-x, -y))}>{children}</Group>;
};
/** A positioned, turned and scaled child in the shared hierarchy. */
const X: React.FC<{ x?: number; y?: number; r?: number; s?: number; children: React.ReactNode }> = ({ x = 0, y = 0, r = 0, s = 1, children }) =>
  <Group m={chain(tr(x, y), rot(r), sc(s))}>{children}</Group>;
const FULL = { x: -BLEED, y: -BLEED, width: W + 2 * BLEED, height: H + 2 * BLEED };

// ---------------------------------------------------------------- people of this story
const GIRL: Look = { skin: "#f1c6a3", shirt: "#f3b8b0", pants: "#4f6f9e", hat: "none", hair: "#7a3e1d", ponytail: "#e66a5b", apron: "#f7f3ea", size: 1.0 };
const SICK = (k: number): Look => ({ skin: SICK_SKIN, shirt: ["#a9c3d6", "#d9c9a3", "#b7a9cf"][k % 3], shirt2: k % 2 ? undefined : "#7c93a8", pants: "#5b5149", hat: "none", hair: ["#3a2a1c", "#8a5a2e", "#1f1f1f"][k % 3], size: 1.15 });
const WELL = (k: number): Look => ({ ...SICK(k), skin: ["#e9b892", "#c98d64", "#f2c39b"][k % 3] });
const CAPTAIN = LOOKS.captain, OLD = LOOKS.mate;

/** Day on deck: calm sea, sun, the ship's rail. children are out at sea, behind the rail. */
const DayDeck: React.FC<{ t: number; mood?: "calm" | "dawn"; children?: React.ReactNode }> = ({ t, mood = "calm", children }) => (
  <g>
    <Sky t={t} mood={mood} sunY={560} />
    <g transform={`rotate(${Math.sin(t * 1.1) * 1.2} ${W / 2} 1300)`}>
      <Sea t={t} y={900} rough={0.2} smooth={0.6} day />
      {children}
      <ShipDeck t={t} rain={0} />
    </g>
  </g>
);
/** A sick sailor in a hammock: lying on their back, pale, eyes dizzy, chest rising and falling; the hammock lays them on
 *  its canvas by gravity (galley.tsx), so they rest on it exactly. */
const sleeperOf = (k: number, t: number, well = 0, w = 440) => ({ x: w / 2 - 16, y: 0, look: well > 0.5 ? WELL(k) : SICK(k), t, mood: (well > 0.5 ? "proud" : "dizzy") as "proud" | "dizzy", armL: 20, armR: 30, scale: 0.66, id: `sick${k}`, nod: Math.sin(t * 1.6 + k) * 2 });
const SickInHammock: React.FC<{ x: number; y: number; k: number; t: number; well?: number; w?: number }> = ({ x, y, k, t, well = 0, w = 440 }) => (
  <Hammock x={x} y={y} t={t} w={w} id={`hammock${k}`}
    sleeper={sleeperOf(k, t, well, w)} />
);

// ---------------------------------------------------------------- scenes (one per sentence)
type SP = { t: number; i: number };

// 0  She poured lime juice into every sick sailor's water, and the captain called it poison.
const S0: React.FC<SP> = ({ t }) => {
  const capIn = step(t, at(0, "captain") - 0.3, 0.6);
  const point = step(t, at(0, "poison") - 0.15, 0.3);
  // she squeezes the cut lime right over the barrel's opening: a hand on each half, and the juice leaves the lime's own
  // underside and lands in the water below it, on "poured"
  const bx = 640, by = 1150, bs = 0.9, lx = bx, ly = 955, ls = 0.85;
  const squeeze = 1 + 0.05 * Math.sin(t * 7);
  const [gl, gr] = limeGrips(lx, ly, ls, 0, 1);
  const under = (side: number): Pt => [lx + side * 40 * ls, ly + 44 * ls];
  const mouth = { x0: bx - 60 * bs, x1: bx + 60 * bs, y: by - 101 * bs };
  return (
    <Cam z={lerp(0.98, 1.04, ease(t / 4))} y={960} t={t}>
      <BelowDeck t={t} />
      <SickInHammock x={560} y={560} k={0} t={t} />
      <Barrel x={bx} y={by} s={bs} label="WATER" />
      <Drops id="juice" from={[under(-1), under(1)]} into={mouth} t={t} at={Math.max(0, at(0, "poured") - fallTime(mouth.y - under(1)[1]))} every={0.2} />
      <Group m={chain(tr(lx, ly), sc(1, squeeze), tr(-lx, -ly))}><Lime x={lx} y={ly} s={ls} cut={1} /></Group>
      <Person {...reachBoth({ x: 0, y: 1250, look: GIRL, t, mood: "calm", lean: 4 }, gr, gl)} id="girl" />
      <Person x={lerp(1180, 905, ease(capIn))} y={1260} look={CAPTAIN} t={t} face={-1} mood="angry" legs={1 - capIn} armR={lerp(10, 95, point)} id="captain" />
    </Cam>
  );
};

// 1  You see, half the crew can't stand, their teeth are falling out, and land is weeks away.
const S1: React.FC<SP> = ({ t }) => {
  const away = pop(t, at(1, "weeks") - 0.1, 0.4);
  // on "teeth" he feels his mouth and a tooth drops out of it, down to the floor
  const T = at(1, "teeth");
  const man = { x: 720, y: 1250, look: SICK(1), t, face: -1 as const, mood: "dizzy" as const, lean: 8, armL: 8, armR: 14, nod: 6, mouth: 0.5 * step(t, T - 0.2, 0.2) };
  const mouth = personAnchor(man, "mouth");
  const u = clamp((t - T) / 0.55), fall = u * u;
  const tooth: Pt = [mouth[0] - 46 * u, lerp(mouth[1] + 6, 1246, fall)];
  return (
    <Cam z={lerp(1.12, 1.0, ease((t - sceneStart(1)) / 4))} y={820} t={t}>
      <BelowDeck t={t} />
      <SickInHammock x={300} y={560} k={1} t={t} />
      <SickInHammock x={720} y={680} k={2} t={t} />
      <SickInHammock x={320} y={930} k={0} t={t} />
      <Person {...handsTo(man, step(t, T - 0.35, 0.3) , [mouth[0] - 30, mouth[1] + 34])} id="standing-sick" />
      {/* gone before it reaches the captions, so nothing ever sticks out from behind the words */}
      {t > T && tooth[1] < 1165 && (
        <X x={tooth[0]} y={tooth[1]} r={u * 400} s={1.5}>
          <path d="M -8 -8 Q 0 -13 8 -8 Q 10 0 6 10 Q 3 12 2 3 Q 0 0 -2 3 Q -3 12 -6 10 Q -10 0 -8 -8 Z" fill="#fffdf2" stroke="#d9cfae" strokeWidth={1.5} />
        </X>
      )}
      <Act id="tooth" effect="tooth falling" t={t} at={T} tool={t < T + 0.05 ? [mouth[0], mouth[1] + 6] : tooth} target={[mouth[0], mouth[1] + 6]} k={u} />
      <Chip x={CX} y={330} text="LAND: WEEKS AWAY" k={away} />
    </Cam>
  );
};

// 2  The captain is scared he'll catch it, so he locks the sick men under the deck.
const S2: React.FC<SP> = ({ t }) => {
  // he takes the lid by its edge on "locks", pushes it over, lets go, and it falls shut by its own weight
  const T = at(2, "locks"), hx = 330, hy = 1215, hs = 1.5;
  const open = t < T ? 1 : t < T + 0.25 ? lerp(1, 0.8, ease((t - T) / 0.25)) : lerp(0.8, 0, clamp((t - T - 0.25) / 0.2) ** 2);
  const slam = T + 0.45;
  const edge: Pt = [hx + 118 * hs, hy + 52 * hs * lidK(open)];
  const u = step(t, T - 0.4, 0.38) * (1 - step(t, T + 0.25, 0.4));
  const lidEdgeNow: Pt = t < T + 0.25 ? edge : [hx + 118 * hs, hy + 52 * hs * lidK(0.8)];
  const scared = step(t, at(2, "scared") - 0.1, 0.3);
  const cap = handsTo({ x: lerp(720, 625, step(t, T - 0.7, 0.6)), y: 1285, look: CAPTAIN, t, face: -1, mood: t < T - 0.5 ? "scared" : "angry", armR: lerp(20, 60, scared), armL: 15, legs: t > T - 0.7 && t < T - 0.1 ? 0.6 : 0 }, u, lidEdgeNow);
  const thud = clamp(1 - Math.abs(t - slam) * 6);
  return (
    <Cam z={1.05} y={980} t={t} shake={thud * 0.35}>
      <DayDeck t={t} />
      <Hatch x={hx} y={hy} open={open} bolt={step(t, slam, 0.12)} s={hs} />
      <Person {...cap} id="captain" />
      <Act id="lid" effect="closing" t={t} at={T} until={T + 0.22} tool={personAnchor(cap, "handR")} target={edge} k={1 - open} />
    </Cam>
  );
};

// 3  But the cook's daughter has noticed something strange.
const S3: React.FC<SP> = ({ t }) => (
  <Cam z={lerp(1.0, 1.15, ease(t / 3))} y={900} t={t}>
    <Galley t={t} />
    <Crate x={760} y={1060} s={0.8} />
    <Person x={420} y={1250} look={GIRL} t={t} mood="calm" nod={lerp(0, -6, step(t, at(3, "noticed"), 0.5))} armR={30} id="girl" />
    {t > at(3, "strange") - 0.1 && <Bulb x={430} y={560} s={0.8 * pop(t, at(3, "strange") - 0.1, 0.4)} t={t} />}
  </Cam>
);

// 4  The sailors who steal fruit from her kitchen never get sick.
const S4: React.FC<SP> = ({ t }) => {
  // he takes the top lime out of the crate on "steal" and bites into it on "never": it is always in his hand in between
  const T = at(4, "steal"), B = at(4, "never"), cx = 640, cy = 1060, cs = 0.8, ls = 0.62;
  const top: Pt = [cx + 60 * cs, cy - 98 * cs];
  const man = { x: 800, y: 1260, look: WELL(0), t, face: -1 as const, mood: "proud" as const, lean: 8 * step(t, T - 0.4, 0.35) * (1 - step(t, T + 0.1, 0.4)),
    mouth: t > B - 0.25 && t < B + 0.05 ? 0.8 : t >= B + 0.05 ? 0.25 + 0.2 * Math.sin(t * 14) : 0 };
  const m = personAnchor(man, "mouth");
  const atMouth: Pt = [m[0] - 50 * ls, m[1] + 4], chest: Pt = [m[0] - 70, m[1] + 105];
  const lift = step(t, T + 0.05, 0.4), eat = step(t, B - 0.32, 0.32) * (1 - step(t, B + 0.3, 0.4));
  const p: Pt = [lerp(lerp(top[0], chest[0], lift), atMouth[0], eat), lerp(lerp(top[1], chest[1], lift), atMouth[1], eat)];
  const grip: Pt = [p[0] + 16, p[1] + 24];
  const hand = handsTo(man, step(t, T - 0.4, 0.38), grip);
  return (
    <Cam z={1.05} y={930} t={t}>
      <Galley t={t} />
      <Crate x={cx} y={cy} s={cs} full={6 / 7} />
      <Person {...hand} id="thief" />
      <Lime x={p[0]} y={p[1]} s={ls} bite={clamp((t - B) / 0.12)} />
      <Act id="steal" effect="lime leaving the crate" t={t} at={T} tool={[personAnchor(hand, "handR")[0] - 16, personAnchor(hand, "handR")[1] - 24]} target={top} k={lift} />
      <Act id="bite" effect="bite" t={t} at={B} until={B + 0.2} tool={[p[0] + 50 * ls, p[1] - 4]} target={m} k={clamp((t - B) / 0.12)} />
      <Person x={250} y={1250} look={GIRL} t={t} mood="calm" armL={10} armR={20} nod={-4} id="girl" />
    </Cam>
  );
};

// 5  An old sailor laughs: "Fruit can't save a dying man!"
const S5: React.FC<SP> = ({ t }) => {
  const laugh = t > at(5, "laughs") - 0.05 && t < at(5, "Fruit") - 0.05;
  return (
    <Cam z={lerp(1.08, 1.18, ease((t - at(5, "An")) / 3))} y={900} t={t}>
      <Galley t={t} />
      <Person x={720} y={1270} look={OLD} t={t} face={-1} mood={laugh ? "laugh" : "angry"} mouth={laugh ? 0 : Math.abs(Math.sin(t * 13)) * 0.6} armR={laugh ? 40 : 75} armL={laugh ? 30 : 20} id="old" />
      <Person x={290} y={1250} look={GIRL} t={t} mood="calm" armR={15} nod={-4} id="girl" />
    </Cam>
  );
};

// 6  She cuts the limes open anyway.
const S6: React.FC<SP> = ({ t }) => {
  // one cut: the blade comes down along a line through the lime's middle, its tip enters the rind on "cuts", and the two
  // halves part along that same line exactly as deep as the blade has gone
  const T = at(6, "cuts"), C: Pt = [620, 1046], tilt = -6, ks = 0.72;
  const a = (tilt * Math.PI) / 180, d: Pt = [Math.sin(a), Math.cos(a)];
  const through = clamp((t - T) / 0.13), out = step(t, T + 0.5, 0.4);
  const v = t < T ? -47 - 28 * strike(t, T) : lerp(lerp(-47, 46, through), -70, out);
  const tip: Pt = [C[0] + d[0] * v, C[1] + d[1] * v];
  const m = workAt(WORK.knifeTip, tip, 180 - tilt, ks);
  const cut = clamp((t - T) / 0.22), turn = -tilt * (1 - step(t, T + 0.15, 0.4));
  const [gl] = limeGrips(C[0], C[1], 1, turn, cut);
  const v2 = Math.max(-47, Math.min(46, v));
  return (
    <Cam z={1.35} y={960} x={560} t={t}>
      <Galley t={t} />
      <rect x={480} y={1092} width={320} height={34} rx={10} fill={PAL.wood3} />
      <rect x={480} y={1092} width={320} height={7} rx={3} fill="#f2c08f" opacity={0.6} />
      {/* she stands behind the table: only what is above its top shows */}
      <defs><clipPath id="aboveTable"><rect x={-BLEED} y={-BLEED} width={W + 2 * BLEED} height={BLEED + 1121} /></clipPath></defs>
      <g clipPath="url(#aboveTable)">
        <Person {...hold({ x: 505, y: 1262, look: GIRL, t, mood: "proud", lean: 10 }, ap(m, [0, 14]), [gl[0] - 16, gl[1]])} id="girl" />
      </g>
      {/* her fingers are behind the half she steadies, so both cut faces are in plain view */}
      <Lime x={C[0]} y={C[1]} s={1.0} cut={cut} r={turn} />
      <Group m={m}><Knife /></Group>
      <Act id="cut" effect="cut" t={t} at={T} until={T + 0.45} tool={tip} target={[C[0] + d[0] * v2, C[1] + d[1] * v2]} k={cut} />
    </Cam>
  );
};

// 7  Every night, she secretly gives lime juice to the six sickest men.
const S7: React.FC<SP> = ({ t }) => {
  // she walks to a sick man and holds the cup so that its lip is on his mouth, then tips it, on "gives"
  const T = at(7, "gives"), t0 = sceneStart(7), hx = 640, hy = 900, k = 1;
  const M = sleeperAnchor(hx, hy, t, sleeperOf(k, t), "mouth");
  const walk = clamp((t - t0) / Math.max(0.5, T - 0.35 - t0));
  const gx = lerp(60, M[0] - 160, ease(walk)), u = step(t, T - 0.35, 0.35);
  const carry: Pt = [gx + 135, 925];
  const lip: Pt = [lerp(carry[0], M[0], u), lerp(carry[1], M[1], u) - 30 * Math.sin(u * Math.PI)];
  const tip = 58 * step(t, T - 0.12, 0.3), m = workAt(WORK.cupLip, lip, tip, 0.8);
  return (
    <Cam z={1.0} y={900} t={t}>
      <BelowDeck t={t} night={1} />
      <SickInHammock x={330} y={560} k={2} t={t} />
      <SickInHammock x={hx} y={hy} k={k} t={t} />
      <Person {...hold({ x: gx, y: 1250, look: GIRL, t, legs: walk > 0 && walk < 1 ? 0.7 : 0, lean: walk < 1 ? 5 : 8, armL: 12, mood: "calm" }, ap(m, [-6, -10]))} id="girl" />
      <Group m={m}><Cup t={t} /></Group>
      <Act id="drink" effect="drinking" t={t} at={T} until={T + 0.8} tool={ap(m, WORK.cupLip)} target={M} k={clamp((t - T) / 0.2)} />
    </Cam>
  );
};

// 8  And for three days, nothing changes.
const S8: React.FC<SP> = ({ t }) => {
  const d = [at(8, "for"), at(8, "three"), at(8, "days")].filter((v, i, a) => a.indexOf(v) === i);
  const day = t < at(8, "three") ? 1 : t < at(8, "days") + 0.3 ? 2 : 3;
  return (
    <Cam z={1.08} y={860} t={t}>
      <BelowDeck t={t} />
      <SickInHammock x={CX} y={760} k={2} t={t} w={460} />
      <Chip x={CX} y={440} text={`DAY ${day}`} k={pop(t, (d[day - 1] ?? d[0]) - 0.05, 0.3)} key={day} />
    </Cam>
  );
};

// 9  On the fourth day, the captain catches her and throws the limes into the sea.
const S9: React.FC<SP> = ({ t }) => {
  // he takes the crate out of her hands on "catches", heaves it over the rail on "throws" (his hands stay on it until it
  // leaves them), and the splash comes up where and when it hits the water, on "sea"
  const T1 = at(9, "catches"), T2 = Math.max(at(9, "throws"), T1 + 0.6), T3 = Math.max(at(9, "sea"), T2 + 0.6);
  const held: Pt = [400, 1010], his: Pt = [500, 985], low: Pt = [515, 1035], away: Pt = [500, 900], sea: Pt = [462, 1000];
  const pull = step(t, T1, 0.35), dip = step(t, T2 - 0.35, 0.22), heave = clamp((t - T2 + 0.13) / 0.13) ** 2;
  const mix = (a: Pt, b: Pt, u: number): Pt => [lerp(a[0], b[0], u), lerp(a[1], b[1], u)];
  const flying = t >= T2;
  const c: Pt = flying ? thrown(t, T2, away, T3, sea, 260) : mix(mix(mix(held, his, pull), low, dip), away, heave);
  const u = clamp((t - T2) / (T3 - T2)), s = flying ? lerp(0.6, 0.4, u) : 0.6;
  const last = flying ? away : c;
  const capX = lerp(900, 640, step(t, sceneStart(9), Math.max(0.4, T1 - sceneStart(9) - 0.1)));
  const capPose = { x: capX, y: 1270, look: CAPTAIN, t, face: -1 as const, mood: "angry" as const, lean: flying ? 6 : 0, legs: t < T1 - 0.1 ? 0.7 : 0, armR: 12, armL: 25 };
  // the near hand takes it first; the far hand joins as he pulls it in
  const farRest = personAnchor(capPose, "handL"), far = mix(farRest, [last[0] + 66, last[1] + 34], pull);
  const cap = handsTo(capPose, step(t, T1 - 0.3, 0.3) * (1 - step(t, T2 + 0.05, 0.4)), [last[0] + 74, last[1] + 14], far);
  const girl = handsTo({ x: 262, y: 1250, look: GIRL, t, mood: "scared", lean: 8 * (1 - step(t, T1, 0.4)), armL: 20, armR: lerp(30, 60, step(t, T2 - 0.1, 0.3)) - 45 * step(t, T3 - 0.4, 0.3) }, 1 - step(t, T1 + 0.06, 0.3),
    t < T1 + 0.06 ? [c[0] - 74, c[1] + 14] : [held[0] - 74, held[1] + 14], t < T1 + 0.06 ? [c[0] - 70, c[1] + 38] : [held[0] - 70, held[1] + 38]);
  const crate = <Crate x={c[0]} y={c[1]} s={s} r={-200 * u} />;
  return (
    <Cam z={1.0} y={940} t={t}>
      <DayDeck t={t}>
        {/* once it has left his hands it is beyond the rail, over the water, and sinks where it lands */}
        {flying && t < T3 && crate}
        <Splash id="splash" x={sea[0]} y={sea[1]} t={t} at={T3} tool={c} s={1.1} />
      </DayDeck>
      <Person {...girl} id="girl" />
      {!flying && crate}
      <Person {...cap} id="captain" />
      <Act id="takes the crate" effect="crate moving" t={t} at={T1} until={T1 + 0.3} tool={personAnchor(cap, "handR")} target={[last[0] + 74, last[1] + 14]} k={pull} />
    </Cam>
  );
};

// 10  The whole crew is angry, because that was the last fresh food on the ship.
const S10: React.FC<SP> = ({ t }) => (
  <Cam z={1.05} y={940} t={t}>
    <DayDeck t={t} />
    <Person x={760} y={1270} look={OLD} t={t} face={-1} mood="angry" armR={lerp(20, 85, step(t, at(10, "angry") - 0.1, 0.3))} mouth={Math.abs(Math.sin(t * 12)) * 0.5} id="old" />
    <Person x={560} y={1260} look={WELL(2)} t={t} face={-1} mood="angry" armL={30} armR={lerp(30, 70, step(t, at(10, "last") - 0.1, 0.3))} scale={0.9} id="crew" />
    <Person x={230} y={1250} look={GIRL} t={t} mood="scared" nod={8} armL={8} armR={8} id="girl" />
  </Cam>
);

// 11  But that night, someone climbs up the ladder.
const S11: React.FC<SP> = ({ t }) => {
  // a figure in shadow climbs rung by rung (hands on real rungs, feet on real rungs): we don't know who it is yet
  const T = at(11, "climbs"), top = 520, bottom = 1250, rung = (n: number) => top + 50 + (7 - n) * 90;
  const c = climb(clamp((t - T) / 0.6, 0, 3), CX, rung, 4);
  const dark = "#2a2230";
  const man = hold({ x: CX - 6, y: c.y, crouch: c.bend, look: { ...SICK(1), skin: dark, shirt: dark, shirt2: undefined, pants: dark, hair: dark }, t, face: 1, back: true }, c.handR, c.handL);
  return (
    <Cam z={1.05} y={880} t={t}>
      <BelowDeck t={t} night={1} lantern={0.7} />
      <Ladder x={CX} top={top} bottom={bottom} glow={0.4} />
      <Person {...man} id="climber" />
    </Cam>
  );
};

// 12  It's one of the sick men, and he can walk again.
const S12: React.FC<SP> = ({ t }) => {
  // the thing the voice says, seen: he walks across the room by himself, up to her
  const joy = t > at(12, "walk") - 0.05;
  const end = at(12, "again", 0, "end"), w = clamp((t - sceneStart(12)) / Math.max(1, end - sceneStart(12)));
  return (
    <Cam z={lerp(1.05, 1.15, ease((t - sceneStart(12)) / 3))} y={900} t={t}>
      <BelowDeck t={t} night={1} lantern={1} />
      <Person x={lerp(860, 600, w)} y={1260} look={WELL(1)} t={t} face={-1} mood={joy ? "laugh" : "proud"} legs={w < 1 ? 0.8 : 0} armL={joy ? lerp(10, 120, step(t, at(12, "walk"), 0.4)) : 10} armR={20} id="sailor" />
      <Person x={270} y={1250} look={GIRL} t={t} mood={joy ? "laugh" : "scared"} armL={20} armR={lerp(10, 70, step(t, at(12, "walk"), 0.4))} id="girl" />
    </Cam>
  );
};

// 13  By morning, all six of them are healthy again.
const S13: React.FC<SP> = ({ t }) => {
  const xs = [150, 290, 430, 570, 710, 850];
  return (
    <Cam z={1.0} y={960} t={t}>
      <DayDeck t={t} mood="dawn" />
      {xs.map((x, k) => (
        <Person key={k} x={x} y={1240 + (k % 2) * 30} look={WELL(k)} t={t + k * 0.3} mood="proud" armL={lerp(10, 150, step(t, at(13, "healthy") + k * 0.06, 0.4))} armR={lerp(10, 140, step(t, at(13, "healthy") + k * 0.08, 0.4))} scale={0.7} face={k < 3 ? 1 : -1} id={`six${k}`} />
      ))}
      <Chip x={CX} y={340} text="ALL SIX" k={pop(t, at(13, "six") - 0.05, 0.35)} />
    </Cam>
  );
};

// 14  So how can a sour fruit cure a sickness that killed more sailors than storms and battles?
const S14: React.FC<SP> = ({ t }) => {
  const flash = Math.max(0, 1 - Math.abs(t - at(14, "storms")) * 4);
  return (
    <Cam t={t} z={1.0}>
      <rect {...FULL} fill={PAL.stormSky} />
      <Sky t={t} mood="storm" flash={flash} rain={0.5} />
      <Sea t={t} y={1150} rough={0.8} />
      <Ship x={CX + 160} y={1140} s={0.6} rot={Math.sin(t * 1.4) * 8} flagT={t} />
      <Lime x={CX - 200} y={880} s={1.6 * pop(t, at(14, "sour") - 0.05, 0.4)} r={Math.sin(t * 2) * 6} />
      <Reg kind="label" id="question" pts={[[CX - 90, 380], [CX + 90, 610]]} />
      <text x={CX} y={600} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={300} fill={LIME.skin}
        stroke={PAL.ink} strokeWidth={14} paintOrder="stroke"
        transform={`translate(${CX} 600) scale(${pop(t, at(14, "how"))}) translate(${-CX} -600)`}>?</text>
    </Cam>
  );
};

/** The science page: a soft pastel lab background shared by 15-18. */
const LabBg: React.FC<{ t: number }> = ({ t }) => (
  <g>
    <rect {...FULL} fill="#eaf5ef" />
    {[...Array(9)].map((_, k) => <circle key={k} cx={(k * 173) % 1200 - 60} cy={(k * 331) % 1900} r={40 + (k % 3) * 30} fill="#d6ece2" opacity={0.6 + 0.2 * Math.sin(t + k)} />)}
  </g>
);

// 15  Well, your body needs vitamin C to hold itself together.
const S15: React.FC<SP> = ({ t }) => (
  <Cam fill={0.8} t={t}>
    <LabBg t={t} />
    <Person x={CX} y={1250} look={WELL(0)} t={t} mood="proud" armL={lerp(10, 30, step(t, at(15, "hold"), 0.4))} armR={lerp(10, 30, step(t, at(15, "hold"), 0.4))} scale={1.05} id="body" />
    <Meter x={CX + 250} y={440} s={0.62 * pop(t, at(15, "vitamin") - 0.1, 0.4)} k={step(t, at(15, "vitamin"), 1.0)} label="VITAMIN C" labelK={step(t, at(15, "vitamin"), 0.3)} />
  </Cam>
);

// 16  It helps make the glue that holds your skin and teeth in place.
const S16: React.FC<SP> = ({ t }) => (
  <Cam fill={0.8} t={t}>
    <LabBg t={t} />
    <GlueMesh t={t} strength={1} s={0.95 * (0.7 + 0.3 * step(t, at(16, "glue") - 0.2, 0.5))} tint={t > at(16, "teeth") - 0.05 ? "#f7e3cf" : "#f3c3a6"} />
  </Cam>
);

// 17  Sailors ate only dry bread and salty meat for months, with almost no vitamin C.
const S17: React.FC<SP> = ({ t }) => (
  <Cam fill={0.8} t={t}>
    <LabBg t={t} />
    <ShipFood x={CX} y={lerp(1150, 1080, step(t, at(17, "bread") - 0.1, 0.4))} s={1.15} />
    <Meter x={CX} y={560} s={0.85} k={lerp(0.9, 0.04, step(t, at(17, "almost"), 0.8))} label="VITAMIN C" labelK={step(t, at(17, "vitamin") - 0.05, 0.3)} />
  </Cam>
);

// 18  Without it, that glue falls apart, and a little lime juice fixes it.
const S18: React.FC<SP> = ({ t }) => {
  // the juice drips from the lime right above the skin, soaks in where it lands, spreads from there, and the glue closes
  const fall = step(t, at(18, "falls"), 0.8), T = at(18, "juice"), F = at(18, "fixes");
  const show = step(t, at(18, "lime") - 0.35, 0.3), lx = CX, ly = 400, ls = 0.95, soak = 560;
  const under = (side: number): Pt => [lx + side * 40 * ls, ly + 44 * ls];
  const start = T - fallTime(soak - under(1)[1]);
  const wet = step(t, T, 0.25), fix = step(t, F, 0.7);
  return (
    <Cam fill={0.8} t={t}>
      <LabBg t={t} />
      <GlueMesh t={t} strength={clamp(1 - fall + fix)} vitC={wet} vitFrom={[lx, soak]} s={0.7} cy={820} />
      {show > 0.01 && <Drops id="juice" from={[under(-1), under(1)]} into={{ x0: CX - 120, x1: CX + 120, y: soak }} t={t} at={start} every={0.2} r={9} />}
      {show > 0.01 && <X x={lx} y={ly} s={show}><Lime x={0} y={0} s={ls} cut={1} /></X>}
    </Cam>
  );
};

// 19  Years later, every navy ship carried limes, and nobody laughed at fruit again.
const S19: React.FC<SP> = ({ t }) => (
  <Cam z={1.0} y={960} t={t}>
    <Sky t={t} mood="calm" sunY={520} />
    <Sea t={t} y={900} rough={0.15} smooth={1} day />
    {/* navy ships out on the water, each one arriving on "every" */}
    {[[160, 880, 0.32], [880, 870, 0.3], [520, 905, 0.38]].map(([x, y, s], k) => (
      <g key={k} opacity={step(t, at(19, "every") + k * 0.2, 0.4)}>
        <Ship x={x} y={y + Math.sin(t * 1.2 + k) * 4} s={s} rot={Math.sin(t * 1.2 + k) * 3} flagT={t + k} />
      </g>
    ))}
    <ShipDeck t={t} rain={0} />
    <Crate x={300} y={1180} s={0.75 * pop(t, at(19, "carried") - 0.05, 0.4)} />
    {/* the old sailor who laughed at fruit, now holding a lime himself */}
    <Person x={680} y={1270} look={OLD} t={t} face={-1} mood="proud" armR={lerp(10, 80, step(t, at(19, "laughed") - 0.1, 0.4))}
      holdR={<Lime x={0} y={-20} s={0.7} />} id="old" />
  </Cam>
);

// 20  And the captain who called it poison? Now he eats a lime every morning.
const S20: React.FC<SP> = ({ t }) => {
  // the lime goes to his mouth and the bite comes out of it there, on "eats"
  const B = at(20, "eats"), ls = 0.7, sour = t > at(20, "lime") + 0.1;
  const man = { x: 660, y: 1270, look: CAPTAIN, t, face: -1 as const, mood: (sour && t < B + 1.3 ? "dizzy" : "calm") as "dizzy" | "calm",
    mouth: t > B - 0.25 && t < B + 0.05 ? 0.8 : t >= B + 0.05 ? 0.25 + 0.2 * Math.sin(t * 14) : 0 };
  const m = personAnchor(man, "mouth");
  const near: Pt = [m[0] - 50 * ls, m[1] + 4], low: Pt = [m[0] - 120, m[1] + 170];
  const eat = step(t, B - 0.35, 0.35) * (1 - step(t, B + 0.35, 0.5));
  const p: Pt = [lerp(low[0], near[0], eat), lerp(low[1], near[1], eat)];
  return (
    <Cam z={1.1} y={960} t={t}>
      <DayDeck t={t} mood="dawn" />
      <Person {...hold(man, [p[0] + 14, p[1] + 26])} id="captain" />
      <Lime x={p[0]} y={p[1]} s={ls} bite={clamp((t - B) / 0.12)} />
      <Act id="bite" effect="bite" t={t} at={B} until={B + 0.2} tool={[p[0] + 50 * ls, p[1] - 4]} target={m} k={clamp((t - B) / 0.12)} />
      <Person x={230} y={1250} look={GIRL} t={t} mood={sour ? "laugh" : "proud"} armR={20} id="girl" />
    </Cam>
  );
};

const SCENES = [S0, S1, S2, S3, S4, S5, S6, S7, S8, S9, S10, S11, S12, S13, S14, S15, S16, S17, S18, S19, S20];

// ---------------------------------------------------------------- captions: the spoken words, word by word
const Captions: React.FC<{ t: number }> = ({ t }) => {
  const li = LINES.findIndex((l, i) => t >= (i === 0 ? 0 : l.start - 0.05) && t < (LINES[i + 1]?.start ?? 1e9) - 0.05);
  if (li < 0) return null;
  const words = LINES[li].words;
  // chunks of up to 3 words, broken after punctuation
  const chunks: Word[][] = [];
  let cur: Word[] = [];
  words.forEach((w) => { cur.push(w); if (cur.length === 3 || /[.,!?:;]$/.test(w.w)) { chunks.push(cur); cur = []; } });
  if (cur.length) chunks.push(cur);
  let ci = chunks.findIndex((c) => t < c[c.length - 1].end + 0.02);
  if (ci < 0) ci = chunks.length - 1;
  if (t < chunks[0][0].start) ci = 0;
  const chunk = chunks[ci];
  const k = pop(t, chunk[0].start - 0.04, 0.18);
  const y = 1340;
  const len = chunk.map((w) => w.w).join(" ").length;
  const fs = Math.min(84, (SAFE.right - SAFE.left - 20) / (len * 0.6));
  const half = (len * fs * 0.62) / 2;
  useRegister({ kind: "caption", id: "caption", pts: [[CX - half, y - fs * 0.8], [CX + half, y + fs * 0.25]] });
  return (
    <g transform={`translate(${CX} ${y}) scale(${0.85 + 0.15 * k}) translate(${-CX} ${-y})`}>
      <text x={CX} y={y} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={fs}
        stroke={PAL.ink} strokeWidth={fs * 0.24} strokeLinejoin="round" paintOrder="stroke" fill="#ffffff">
        {chunk.map((w, j) => (
          <tspan key={j} fill={t >= w.start && t < (chunk[j + 1]?.start ?? w.end + 0.3) ? PAL.oil : "#ffffff"}>
            {(j ? " " : "") + w.w.replace(/^"|"$/g, "").toUpperCase()}
          </tspan>
        ))}
      </text>
    </g>
  );
};

/** Rendered last: hands this frame's registered outlines and rig checks to tools/validate.mjs through the browser log. */
const Flush: React.FC<{ frame: number; scene: number }> = ({ frame, scene }) => {
  const recs = collect.stop();
  console.log("VALIDATE " + JSON.stringify({ frame, scene, recs }));
  return null;
};

export const Short: React.FC<{ captions?: boolean; validate?: boolean }> = ({ captions = true, validate = false }) => {
  const frame = useCurrentFrame();
  if (validate) collect.start();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  let i = LINES.findIndex((_, k) => t >= sceneStart(k) && t < sceneEnd(k));
  if (i < 0) i = LINES.length - 1;
  const Scene = SCENES[i];
  return (
    <AbsoluteFill style={{ backgroundColor: "#3d2a1f" }}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`}>
        <SceneCtx.Provider value={i}>
          <Scene t={t} i={i} />
        </SceneCtx.Provider>
        {captions && <Captions t={t} />}
        {validate && <Flush frame={frame} scene={i} />}
      </svg>
      <Audio src={staticFile("limes/mix.wav")} />
    </AbsoluteFill>
  );
};
