// "The Barrel That Calmed the Storm": every scene starts on its sentence's first word and every event lands on the
// word that names it (times come from words.json, made from the real narration by Whisper).
import React from "react";
import { AbsoluteFill, Audio, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { loadFont as loadMontserrat } from "@remotion/google-fonts/Montserrat";
import {
  W, H, SAFE, CX, PAL, BLEED, Reg, LOOKS, restOnFloor, reachBoth, Sky, Sea, Ship, Barrel, Axe, Bulb, Person, personAnchor, reach, BARREL_HAT, FlyingHat, ShipDeck, OilStream, OilSlick, Breaker, GiantWave, waveLift, waveTilt, Cloud, seaY,
  clamp, ease, easeOut, step, pop, lerp,
} from "../../remotion/art";
import timing from "../../remotion/public/barrel/words.json";
import framing from "./framing.json";
import { Mat, Pt, I, ap, chain, tr, rot, sc } from "../../remotion/geom";
import { Group, collect, useRegister } from "../../remotion/stage";
import { Chip } from "../../remotion/galley";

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
/** Where people stand and lie on the deck (their soles are at this height). */
const DECK_FLOOR = 1262;
const FULL = { x: -BLEED, y: -BLEED, width: W + 2 * BLEED, height: H + 2 * BLEED };

// ---------------------------------------------------------------- shared sets
/** On deck, at the ship's side, in the storm. The sea is behind the rail. */
const Deck: React.FC<{ t: number; rough?: number; smooth?: number; rain?: number; flash?: number; oilGlow?: number; tilt?: number }> =
  ({ t, rough = 0.9, smooth = 0, rain = 1, flash = 0, oilGlow = 0, tilt = 0 }) => (
  <g>
    <Sky t={t} mood="storm" rain={rain} flash={flash} />
    <g transform={`rotate(${Math.sin(t * 1.3) * 3 * (1 - smooth) + tilt} ${W / 2} 1300)`}>
      <Sea t={t} y={820} rough={rough} smooth={smooth} oilGlow={oilGlow} />
      <ShipDeck t={t} rain={rain} />
    </g>
  </g>
);
/** Where a barrel's mouth is, for a barrel at (x, y) turned r degrees and scaled s: liquid pours from the real opening. */
const barrelMouth = (x: number, y: number, r: number, s: number, side = 1): Pt => ap(chain(tr(x, y), rot(r), sc(s)), [side * 55, -100]);

/** Wide shot of the little ship on the sea. */
const Wide: React.FC<{ t: number; rough: number; smooth?: number; day?: boolean; rain?: number; foamCut?: number; shipS?: number; lift?: number; mood?: "storm" | "dawn" | "calm" }> =
  ({ t, rough, smooth = 0, day = false, rain = 0, foamCut = 0, shipS = 1.0, lift = 0, mood }) => {
  // the hull sits IN the water: its keel (80 px below the ship's origin) rides 36 px under the front wave's surface
  const sy = seaY(t + 0.7, CX, 1330, rough, smooth) - 44 - lift;
  const rot = Math.sin(t * 1.4 + 1) * 9 * rough * (1 - smooth);
  return (
    <g>
      <Sky t={t} mood={mood ?? (day ? "calm" : "storm")} rain={rain} />
      <Sea t={t} y={1260} rough={rough * 0.6} smooth={smooth} day={day} foamCut={foamCut} />
      <Ship x={CX} y={sy} s={shipS} rot={rot} flagT={t} />
      <Sea t={t + 0.7} y={1330} rough={rough} smooth={smooth} day={day} foamCut={foamCut} />
    </g>
  );
};

// ---------------------------------------------------------------- scenes (one per sentence)
type SP = { t: number; i: number };

// 0  He poured the cook's last barrel of oil into a storm to save the ship.
const S0: React.FC<SP> = ({ t }) => {
  const tip = step(t, at(0, "poured"), 0.5);
  const flash = Math.max(0, 1 - Math.abs(t - at(0, "storm")) * 5);
  const pour = clamp((t - at(0, "poured") - 0.3) / 0.4);
  return (
    <Cam z={lerp(1.05, 1.18, ease(t / 4))} y={980} t={t} shake={flash * 0.6}>
      <Deck t={t} flash={flash} oilGlow={step(t, at(0, "oil"), 0.6)} />
      {pour > 0 && (() => { const m = barrelMouth(640, 1000, lerp(0, 105, tip), 0.95); return <OilStream from={m} to={[m[0] + 70, 1120]} t={t} k={pour} />; })()}
      <X x={640} y={1000} r={lerp(0, 105, tip)}><Barrel x={0} y={0} s={0.95} /></X>
      <Person x={430} y={1240} look={LOOKS.boy} t={t} armR={lerp(40, 80, tip)} armL={lerp(30, 70, tip)} mood="scared" lean={-6} />
    </Cam>
  );
};

// 1  You see, the little ship is three days from land, and every wave is taller than her mast.
const S1: React.FC<SP> = ({ t }) => {
  const days = pop(t, at(1, "three"));
  const wave = step(t, at(1, "taller") - 0.2, 0.9);
  return (
    <g>
      <Cam z={lerp(1.0, 0.92, ease((t - sceneStart(1)) / 5))} t={t}>
        <Wide t={t} rough={0.95} rain={0.8} />
        {/* the giant wave behind, taller than the mast, curling at its top */}
        <GiantWave cx={CX + 120} base={1300} h={1020 * wave} width={360} breaking={clamp(wave * 1.5 - 0.5)} t={t} />
      </Cam>
      {/* the words the voice is saying, as one clean label: nothing is drawn across a label (Mitch, 2026-12-28) */}
      <Chip x={CX} y={400} text="3 DAYS FROM LAND" k={days * (1 - step(t, at(1, "every") - 0.1, 0.3))} />
    </g>
  );
};

// 2  The captain grabs an axe to cut down the mast.
const S2: React.FC<SP> = ({ t }) => {
  const grab = step(t, at(2, "grabs"), 0.4);
  const raise = step(t, at(2, "chop"), 0.4);
  const wob = Math.sin(t * 7) * 2.5 * step(t, at(2, "sail"), 0.3);
  return (
    <Cam z={1.12} y={1000} t={t}>
      <Deck t={t} />
      <Group m={chain(tr(760, 1230), rot(wob), tr(-760, -1230))}>
        <Reg kind="prop" id="mast" pts={[[740, 300], [1010, 1240]]} />
        <rect x={740} y={300} width={44} height={940} rx={16} fill={PAL.wood2} />
        <path d="M 780 360 Q 1010 640 780 980 Z" fill={PAL.sail} />
      </Group>
      {/* the axe never leaves his hand: "grabs" lifts it, "chop" raises it high */}
      <Person x={400} y={1260} look={LOOKS.captain} t={t} mood="angry" armR={lerp(4, lerp(60, 160, raise), grab)}
        holdR={<Axe x={0} y={0} rot={lerp(-170, -90, grab)} s={1.1} />} />
    </Cam>
  );
};

// 3  But the cabin boy has a different plan.
const S3: React.FC<SP> = ({ t }) => {
  const bulb = pop(t, at(3, "plan"), 0.4);
  return (
    <Cam z={1.2} y={900} x={CX} t={t}>
      <Deck t={t} />
      <Person x={CX} y={1260} look={LOOKS.boy} t={t} mood={bulb > 0.3 ? "proud" : "calm"} armR={lerp(10, 150, bulb)} />
      {bulb > 0.01 && <Bulb x={CX + 10} y={560} s={0.7 * bulb} t={t} />}
    </Cam>
  );
};

// 4  He rolls the barrel to the edge, and the first mate laughs so hard his hat flies overboard.
const S4: React.FC<SP> = ({ t }) => {
  const roll = step(t, at(4, "rolls"), (at(4, "edge", 0, "end") - at(4, "rolls")) || 1);
  const laughK = step(t, at(4, "laughs") - 0.1, 0.35);
  const laugh = laughK > 0.4;
  const fly = clamp((t - at(4, "flies")) / 1.1);
  const bx = lerp(340, 640, roll);
  // both hands on the barrel's side, at its middle: the rig picks the arm angles and where he stands
  // the hands push the upper half of the barrel's side, where a standing, leaning boy can really reach
  const side: [number, number] = [bx - 0.95 * 88, 1120];
  const walk = clamp(roll * 8) * (1 - clamp((roll - 0.85) / 0.15));   // he eases into his steps and settles at the edge
  // one hand flat on the barrel's side pushes it; the other arm swings back for balance, as people push a rolling thing
  const boyPush = { ...reach({ x: 0, y: 1260, look: LOOKS.boy, t, lean: 18, legs: walk, armL: -25 }, "armR", side), id: "boy" };
  const mate = { x: 860, y: 1270, look: LOOKS.mate, t, face: -1 as const };
  const [hx, hy] = personAnchor({ ...mate, hatOff: false }, "hatBase");
  return (
    <Cam z={1.0} y={1000} t={t}>
      <Deck t={t} />
      {/* the boy stands where his hand touches the barrel's side: placed from his own hand anchor, not a guessed offset */}
      <Person {...boyPush} />
      <Barrel x={bx} y={1165} s={0.95} rot={roll * 720} />
      <Person x={860} y={1270} look={LOOKS.mate} t={t} face={-1} mood={laugh ? "laugh" : "calm"} hatOff={fly > 0} armR={lerp(10, 120, laughK)} armL={lerp(10, 40, laughK)} lean={-6 * laughK} />
      {fly > 0 && fly < 1 && <FlyingHat x={lerp(hx, 1180, fly)} y={hy - Math.sin(fly * Math.PI) * 300 + fly * 200} rot={fly * 720} color={LOOKS.mate.hatColor!} />}
    </Cam>
  );
};

// 5  "Feeding the sea won't calm it, boy!"
const S5: React.FC<SP> = ({ t, i }) => {
  const L = LINES[i];
  const talking = L.words.some((w) => t >= w.start && t <= w.end);
  const mouth = talking ? 0.35 + Math.abs(Math.sin(t * 22)) * 0.6 : 0;
  return (
    <Cam z={1.15} y={880} x={CX + 40} t={t}>
      <Deck t={t} />
      <Person x={CX + 60} y={1290} look={LOOKS.mate} t={t} face={-1} mood="angry" hatOff mouth={mouth} armR={100} />
    </Cam>
  );
};

// 6  The boy tips it anyway.
const S6: React.FC<SP> = ({ t }) => {
  const tip = step(t, at(6, "pours"), 0.5);
  return (
    <Cam z={1.25} y={1000} x={600} t={t}>
      <Deck t={t} />
      <X x={700} y={1010} r={lerp(0, 100, tip)}><Barrel x={0} y={0} s={0.9} /></X>
      {tip > 0.6 && (() => { const m = barrelMouth(700, 1010, lerp(0, 100, tip), 0.9); return <OilStream from={m} to={[m[0] + 70, 1130]} t={t} k={clamp((tip - 0.6) / 0.3)} />; })()}
      <Person x={480} y={1250} look={LOOKS.boy} t={t} mood="proud" armR={lerp(40, 85, tip)} armL={lerp(30, 70, tip)} lean={-8} />
    </Cam>
  );
};

// 7  A thin golden ribbon slides onto the black water.
const S7: React.FC<SP> = ({ t }) => {
  const k = step(t, at(7, "slides"), 1.4);
  return (
    <Cam t={t}>
      <rect {...FULL} fill="#0f2233" />
      <Sea t={t} y={700} rough={0.7} />
      <rect {...FULL} fill="#06121c" opacity={0.35} />
      <X x={CX - 90} y={330} r={115}><Barrel x={0} y={0} s={1.0} /></X>
      <Reg kind="prop" id="oil" pts={[[CX - 440, 420], [CX + 440, 964]]} />
      <OilSlick cx={CX} cy={900} rx={60 + 380 * k} ry={14 + 50 * k} t={t} />
      <OilStream from={barrelMouth(CX - 90, 330, 115, 1.0)} to={[CX, 895]} t={t} width={24} />
    </Cam>
  );
};

// 8  And nothing happens.  (head fake: the world holds still)
const S8: React.FC<SP> = ({ t }) => {
  const frozen = sceneStart(8) + 0.2;
  return (
    <Cam t={t}>
      <rect {...FULL} fill="#0f2233" />
      <Sea t={frozen} y={700} rough={0.7} />
      <rect {...FULL} fill="#06121c" opacity={0.45} />
      <Reg kind="prop" id="oil" pts={[[CX - 440, 540], [CX + 440, 964]]} />
      <OilSlick cx={CX} cy={900} rx={440} ry={64} t={frozen} opacity={0.6} />
      {[0, 1, 2].map((d) => <circle key={d} cx={CX - 70 + d * 70} cy={560} r={18} fill="#fff" opacity={clamp((t - sceneStart(8) - 0.25 * d) / 0.2)} />)}
    </Cam>
  );
};

// 9  A wave smashes over the side and knocks him flat.
const S9: React.FC<SP> = ({ t }) => {
  // the wave stands up from the scene's start, its lip falls on "crashes ... over", the water hits him on "knocks"
  const key: [number, number][] = [[sceneStart(9), 0], [at(9, "crashes"), 0.4], [at(9, "side", 0, "end"), 0.58], [at(9, "knocks"), 0.66], [at(9, "flat", 0, "end") + 0.9, 1]];
  let k = 0;
  for (let j = 1; j < key.length; j++) if (t >= key[j - 1][0]) k = lerp(key[j - 1][1], key[j][1], clamp((t - key[j - 1][0]) / Math.max(0.01, key[j][0] - key[j - 1][0])));
  const flat = step(t, at(9, "knocks"), 0.45);
  const brace = step(t, at(9, "crashes") - 0.2, 0.4) * (1 - flat);
  // he stands under the lip; the water knocks him onto his back toward the left, feet sliding a little
  const boy0 = { x: lerp(700, 730, flat), y: 1250, look: LOOKS.boy, t, lie: flat,
    mood: (flat > 0.5 ? "dizzy" : "scared") as "dizzy" | "scared", armR: lerp(lerp(20, 120, brace), 170, flat), armL: lerp(lerp(15, 100, brace), 160, flat),
    lean: -10 * brace, nod: 8 * brace };
  // gravity: he lands with his back ON the deck (contact from his real outline), never sunk into it or floating
  const landed = restOnFloor({ ...boy0, lie: 1 }, DECK_FLOOR);
  const boy = flat > 0.99 ? landed : { ...boy0, y: lerp(1250, landed.y, flat) };
  return (
    <Cam z={1.1} y={1000} t={t} shake={k > 0.55 && k < 0.75 ? 0.8 : 0}>
      <Deck t={t} />
      <Breaker x={900} base={1062} deck={1250} k={k} layer="back" />
      <Person {...boy} />
      <Breaker x={900} base={1062} deck={1250} k={k} layer="front" />
    </Cam>
  );
};

// 10  The crew turns back to their axes.
const S10: React.FC<SP> = ({ t }) => {
  const turnK = step(t, at(10, "turns"), 0.3);
  const ax = step(t, at(10, "axes"), 0.4);
  return (
    <Cam z={1.0} y={1000} t={t}>
      <Deck t={t} />
      <Person {...restOnFloor({ x: 480, y: 1262, look: LOOKS.boy, t, mood: "dizzy", lie: 1, scale: 0.8, armR: 170, armL: 160, id: "boy" }, DECK_FLOOR)} />
      <Person x={330} y={1250} look={LOOKS.captain} t={t} face={lerp(1, -1, turnK)} armR={lerp(10, 150, ax)} mood="angry" holdR={<Axe x={0} y={0} rot={-90} s={1.1} />} />
      <Person x={760} y={1260} look={LOOKS.mate} t={t} face={lerp(1, -1, turnK)} hatOff armR={lerp(10, 150, ax)} mood="angry" holdR={<Axe x={0} y={0} rot={-90} s={1.2} />} />
    </Cam>
  );
};

// 11  Then the hissing stops.
const S11: React.FC<SP> = ({ t }) => {
  const stop = step(t, at(11, "stops"), 0.5);
  return (
    <Cam z={1.0} y={1000} t={t}>
      <Deck t={t} rain={1 - stop} rough={lerp(0.9, 0.6, stop)} smooth={stop * 0.4} oilGlow={0.6} />
      <Person x={330} y={1250} look={LOOKS.captain} t={t} face={-1} armR={150} mood={stop > 0.5 ? "scared" : "angry"} holdR={<Axe x={0} y={0} rot={-90} s={1.1} />} />
      <Person x={760} y={1260} look={LOOKS.mate} t={t} face={-1} hatOff armR={150} mood={stop > 0.5 ? "scared" : "angry"} holdR={<Axe x={0} y={0} rot={-90} s={1.2} />} />
    </Cam>
  );
};

// 12  Then the white foam around the ship goes smooth, like a sheet being ironed.
const S12: React.FC<SP> = ({ t }) => {
  const sm = step(t, at(12, "smooth") - 0.2, 0.8);
  const iron = clamp((t - at(12, "glass") + 0.5) / 1.1);
  return (
    <g>
      <Cam z={1.0} t={t}>
        <Wide t={t} rough={0.8} smooth={sm} foamCut={iron} />
      </Cam>
      {iron > 0 && iron < 1 && (
        <g transform={`translate(${lerp(-120, 1200, iron)} 1250)`}>
          <path d="M -130 40 L 130 40 Q 150 -20 60 -50 L -100 -50 Z" fill="#e9eef3" />
          <path d="M -70 -50 Q -60 -120 40 -110 L 70 -50" stroke="#6b7c8f" strokeWidth={22} fill="none" strokeLinecap="round" />
        </g>
      )}
    </g>
  );
};

// 13  Then the biggest wave of the night rises, three masts tall, and rolls under them without breaking.
const S13: React.FC<SP> = ({ t }) => {
  const rise = step(t, at(13, "rises") - 0.1, 1.0);
  const under = clamp((t - at(13, "rolls")) / Math.max(0.8, at(13, "breaking", 0, "end") - at(13, "rolls")));
  const h = 1150 * rise;
  const crestX = lerp(CX + 330, -700, ease(under));
  const shipLift = waveLift(CX, crestX, h, 520);
  const ms = pop(t, at(13, "three"));
  return (
    <Cam z={lerp(0.95, 0.85, rise)} t={t}>
      <Sky t={t} mood="storm" />
      {/* one smooth swell (the oil keeps it from breaking): the ship rides its exact surface */}
      <GiantWave cx={crestX} base={1290} h={h} width={520} t={t} />
      <Sea t={t} y={1300} rough={0.5} smooth={0.8} />
      {/* the ship tilts with the slope of the water under it */}
      <Ship x={CX} y={1250 - shipLift} s={0.8} rot={Math.max(-24, Math.min(24, waveTilt(CX, crestX, h, 520) * 0.6))} flagT={t} />
      {/* three mast-heights ruler, on "three masts" */}
      {ms > 0.01 && under < 0.15 && [0, 1, 2].map((k) => (
        <g key={k} opacity={clamp(ms * 3 - k)}>
          <g transform={`translate(${crestX + 40} ${1400 - (k + 1) * 380})`}><rect x={-8} y={0} width={16} height={360} rx={8} fill={PAL.wood2} /><path d="M 10 20 Q 110 160 10 300 Z" fill={PAL.sail} /></g>
        </g>
      ))}
    </Cam>
  );
};

// 14  But how can oil stop the ocean?   (the question said aloud)
const S14: React.FC<SP> = ({ t }) => (
  <Cam t={t}>
    <rect {...FULL} fill={PAL.stormSky} />
    <Sea t={t} y={1150} rough={0.4} smooth={0.8} oilGlow={1} />
    <Ship x={CX} y={1130} s={0.8} flagT={t} />
    <Reg kind="label" id="question" pts={[[CX - 90, 480], [CX + 90, 710]]} />
    <text x={CX} y={700} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={300} fill={PAL.oil}
      transform={`translate(${CX} 700) scale(${pop(t, at(14, "how"))}) translate(${-CX} -700)`}>?</text>
  </Cam>
);

// 15-18  The mechanism, as a cutaway of the water surface.
const Lab: React.FC<{ t: number; amp: number; oil: number; windSlide: number; breakK: number; label?: string; labelK?: number }> =
  ({ t, amp, oil, windSlide, breakK }) => {
  const y0 = 960;
  let d = `M ${-BLEED} ${H + BLEED} L ${-BLEED} ${y0}`;
  const crest: [number, number][] = [];
  for (let x = -BLEED; x <= W + BLEED; x += 10) {
    const big = Math.sin(x / 160 + t * 1.6) * amp * 140;
    const small = Math.sin(x / 22 + t * 6) * 26 * (1 - oil);
    const yy = y0 + big + small;
    d += ` L ${x} ${yy.toFixed(1)}`;
    crest.push([x, yy]);
  }
  d += ` L ${W + BLEED} ${H + BLEED} Z`;
  return (
    <g>
      <Sky t={t} mood="calm" sunY={430} />
      <defs>
        <linearGradient id="labSea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#9fdcd3" /><stop offset="0.2" stopColor={PAL.daySea} /><stop offset="1" stopColor="#3f8585" /></linearGradient>
      </defs>
      <path d={d} fill="url(#labSea)" />
      <path d={crest.map(([x, y], i) => `${i ? "L" : "M"} ${x} ${y + 3}`).join(" ")} stroke="#d6f3ee" strokeWidth={5} fill="none" opacity={0.8} />
      {oil > 0 && <path d={crest.map(([x, y], i) => `${i ? "L" : "M"} ${x} ${y}`).join(" ")} stroke={PAL.oil} strokeWidth={10 + 22 * oil} fill="none" opacity={oil} />}
      {breakK > 0 && crest.filter((_, i) => i % 32 === 10).map(([x, y], i) => (
        <path key={i} d={`M ${x - 60} ${y} Q ${x} ${y - 120 * breakK} ${x + 70} ${y - 30 * breakK} Q ${x + 20} ${y - 40} ${x + 10} ${y}`} fill={PAL.foam} opacity={breakK} />
      ))}
      <Reg kind="prop" id="surface" meta={{ bleed: true }}
        pts={[[-20, Math.min(...crest.map((c) => c[1])) - 120 * breakK - 20], [W + 20, Math.max(...crest.map((c) => c[1])) + 40]]} />
      {/* wind: a cloud blowing from the left */}
      <X x={285} y={560} s={2.1 + Math.sin(t * 4) * 0.05}>
        <Reg kind="prop" id="wind" pts={[[-96, -92], [112, 46]]} />
        <Cloud x={0} y={0} s={0.8} fill="#ffffff" />
        <circle cx={-10} cy={-14} r={9} fill={PAL.ink} /><circle cx={40} cy={-14} r={9} fill={PAL.ink} />
        <circle cx={-34} cy={8} r={12} fill="#f7c6cf" /><circle cx={66} cy={8} r={12} fill="#f7c6cf" />
        <ellipse cx={82} cy={14} rx={10} ry={12} fill={PAL.ink} />
      </X>
      <Reg kind="prop" id="gusts" pts={[[240, 660], [820, 960]]} />
      {[0, 1, 2].map((k) => {
        const p = ((t * 0.9 + k / 3) % 1);
        const x = 400 + p * 420;
        const yDip = windSlide > 0.5 ? 0 : Math.sin(p * Math.PI) * 120;
        return <path key={k} d={`M ${x - 160} ${700 + k * 70 + yDip} Q ${x - 80} ${690 + k * 70 + yDip} ${x} ${700 + k * 70 + yDip}`} fill="none" stroke="#6fb3c8" strokeWidth={22} strokeLinecap="round" opacity={0.25 + 0.75 * Math.sin(p * Math.PI)} />;
      })}
    </g>
  );
};

const S15: React.FC<SP> = ({ t }) => <Cam fill={0.8} t={t}><Lab t={t} amp={0.02} oil={0} windSlide={1} breakK={0} /></Cam>;
const S16: React.FC<SP> = ({ t }) => {
  const grow = step(t, at(16, "pulls"), 1.6);
  const br = step(t, at(16, "break"), 0.4);
  const zoom = 1.25 - 0.25 * grow;
  return <Cam z={zoom} y={1000} fill={0.8} t={t}><Lab t={t} amp={0.04 + grow * 0.6} oil={0} windSlide={0} breakK={br} /></Cam>;
};
const S17: React.FC<SP> = ({ t }) => {
  const spread = step(t, at(17, "spreads"), 1.0);
  const flat = step(t, at(17, "flat"), 0.8);
  const bub = pop(t, at(17, "soap"));
  return (
    <g>
      <Cam z={1.2} y={1000} fill={0.8} t={t}><Lab t={t} amp={0.08} oil={Math.max(spread, flat)} windSlide={0} breakK={0} /></Cam>
      {bub > 0.01 && (
        <g transform={`translate(${CX + 170} 560) scale(${bub})`}>
          <circle r={170} fill="#e8f7ff" opacity={0.6} stroke="#6fb3c8" strokeWidth={10} />
          <path d="M -60 -50 Q -40 -80 0 -90" stroke="#ffffff" strokeWidth={14} strokeLinecap="round" fill="none" />
        </g>
      )}
    </g>
  );
};
const S18: React.FC<SP> = ({ t }) => {
  const hills = step(t, at(18, "roll"), 0.8);
  return <Cam z={1.0} fill={0.8} t={t}><Lab t={t} amp={0.35 + 0.2 * hills} oil={1} windSlide={1} breakK={0} /></Cam>;
};

// 19  By sunrise the sea is calm, the mast still stands, and the captain puts his axe away.
const S19: React.FC<SP> = ({ t }) => {
  const sun = step(t, sceneStart(19), 1.4);
  const away = step(t, at(19, "away") - 0.4, 0.6);
  return (
    <Cam t={t}>
      <Sky t={t} mood="calm" sunY={lerp(900, 560, sun)} />
      <Sea t={t} y={1100} rough={0.15} smooth={1} day />
      <Ship x={CX + 230} y={seaY(t, CX + 230, 1100, 0.15, 1) + 20} s={0.55} flagT={t} />
      <Person x={330} y={1300} look={LOOKS.captain} t={t} mood="proud" armR={lerp(120, 10, away)}
        holdR={away < 0.9 ? <Axe x={0} y={0} rot={-90 + away * 90} s={1.1} /> : undefined} />
    </Cam>
  );
};

// 20  And the first mate has a new hat: the empty oil barrel.   (ends on the hook's barrel, so the short loops)
const S20: React.FC<SP> = ({ t }) => {
  const hat = pop(t, at(20, "hat"), 0.35);
  return (
    <Cam z={1.15} y={980} t={t}>
      <Sky t={t} mood="calm" sunY={560} />
      <Sea t={t} y={900} rough={0.15} smooth={1} day />
      <ShipDeck t={t} rain={0} />
      <Person x={CX + 60} y={1270} look={hat > 0.5 ? { ...LOOKS.mate, hat: "barrel" } : LOOKS.mate} t={t} mood="angry" hatOff={hat <= 0.5} />
      {/* falls at exactly the size and spot it has as his hat, so it lands without a jump */}
      {hat <= 0.5 && (() => {
        const [lx, ly] = personAnchor({ x: CX + 60, y: 1270, look: { ...LOOKS.mate, hat: "barrel" }, t }, "hatTop");
        return <Barrel x={lx} y={lerp(120, ly, Math.min(1, hat * 2))} s={BARREL_HAT.scale * (LOOKS.mate.size ?? 1)} />;
      })()}
      <Person x={200} y={1280} look={LOOKS.boy} t={t} mood="laugh" scale={0.85} />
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
    <AbsoluteFill style={{ backgroundColor: PAL.stormSky }}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`}>
        <SceneCtx.Provider value={i}>
          <Scene t={t} i={i} />
        </SceneCtx.Provider>
        {captions && <Captions t={t} />}
        {validate && <Flush frame={frame} scene={i} />}
      </svg>
      <Audio src={staticFile("barrel/mix.wav")} />
    </AbsoluteFill>
  );
};
