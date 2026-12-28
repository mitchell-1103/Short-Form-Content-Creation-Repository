// "The Limes That Saved the Crew": every scene starts on its sentence's first word and every event lands on the
// word that names it (times come from words.json, made from the real narration by Whisper).
import React from "react";
import { AbsoluteFill, Audio, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { loadFont as loadMontserrat } from "@remotion/google-fonts/Montserrat";
import {
  W, H, SAFE, CX, PAL, BLEED, Reg, LOOKS, Sky, Sea, Ship, Barrel, Bulb, Person, reach, reachBoth, ShipDeck,
  clamp, ease, easeOut, step, pop, lerp,
} from "../../remotion/art";
import { BelowDeck, Hammock, Ladder, Hatch, Galley, Lime, Crate, Cup, Knife, ShipFood, GlueMesh, Meter, Chip, LIME, SICK_SKIN, limeGrips } from "../../remotion/galley";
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

/** Day on deck: calm sea, sun, the ship's rail. */
const DayDeck: React.FC<{ t: number; mood?: "calm" | "dawn" }> = ({ t, mood = "calm" }) => (
  <g>
    <Sky t={t} mood={mood} sunY={560} />
    <g transform={`rotate(${Math.sin(t * 1.1) * 1.2} ${W / 2} 1300)`}>
      <Sea t={t} y={900} rough={0.2} smooth={0.6} day />
      <ShipDeck t={t} rain={0} />
    </g>
  </g>
);
/** A sick sailor in a hammock: lying on their back, pale, eyes dizzy, chest rising and falling; the hammock lays them on
 *  its canvas by gravity (galley.tsx), so they rest on it exactly. */
const SickInHammock: React.FC<{ x: number; y: number; k: number; t: number; well?: number; w?: number }> = ({ x, y, k, t, well = 0, w = 440 }) => (
  <Hammock x={x} y={y} t={t} w={w} id={`hammock${k}`}
    sleeper={{ x: w / 2 - 16, y: 0, look: well > 0.5 ? WELL(k) : SICK(k), t, mood: well > 0.5 ? "proud" : "dizzy", armL: 20, armR: 30, scale: 0.66, id: `sick${k}`, nod: Math.sin(t * 1.6 + k) * 2 }} />
);

// ---------------------------------------------------------------- scenes (one per sentence)
type SP = { t: number; i: number };

// 0  She poured lime juice into every sick sailor's water, and the captain called it poison.
const S0: React.FC<SP> = ({ t }) => {
  const pour = step(t, at(0, "poured"), 0.5);
  const capIn = step(t, at(0, "captain") - 0.3, 0.6);
  const point = step(t, at(0, "poison") - 0.15, 0.3);
  const cut = 0.8;
  return (
    <Cam z={lerp(0.98, 1.04, ease(t / 4))} y={960} t={t}>
      <BelowDeck t={t} />
      <SickInHammock x={560} y={560} k={0} t={t} />
      <Barrel x={640} y={1150} s={0.9} label="WATER" />
      {/* juice drips from the lime half she squeezes over the water barrel */}
      {(() => {
        // she squeezes the cut lime over the water barrel: one hand on each half, so both halves are held
        const lx = lerp(560, 640, pour), ly = lerp(1000, 960, pour), lr = lerp(0, 25, pour);
        const [gl, gr] = limeGrips(lx, ly, 0.85, lr, cut);
        return (
          <>
            <Lime x={lx} y={ly} s={0.85} cut={cut} t={t} drip={pour} r={lr} />
            <Person {...reachBoth({ x: 0, y: 1250, look: GIRL, t, mood: "calm", lean: 4 }, gr, gl)} id="girl" />
          </>
        );
      })()}
      <Person x={lerp(1180, 790, ease(capIn))} y={1260} look={CAPTAIN} t={t} face={-1} mood="angry" legs={1 - capIn} armR={lerp(10, 95, point)} id="captain" />
    </Cam>
  );
};

// 1  You see, half the crew can't stand, their gums are bleeding, and land is weeks away.
const S1: React.FC<SP> = ({ t }) => {
  const away = pop(t, at(1, "weeks") - 0.1, 0.4);
  return (
    <Cam z={lerp(1.12, 1.0, ease(t / 4))} y={820} t={t}>
      <BelowDeck t={t} />
      <SickInHammock x={300} y={560} k={1} t={t} />
      <SickInHammock x={720} y={680} k={2} t={t} />
      <SickInHammock x={320} y={930} k={0} t={t} />
      <Person x={760} y={1250} look={SICK(1)} t={t} mood="dizzy" lean={10} armL={5} armR={12} nod={10} id="standing-sick" />
      <Chip x={CX} y={330} text="LAND: WEEKS AWAY" k={away} />
    </Cam>
  );
};

// 2  The captain blames bad air, so he locks the sick men below deck.
const S2: React.FC<SP> = ({ t }) => {
  const shut = step(t, at(2, "locks"), 0.35);
  const bolt = step(t, at(2, "below"), 0.3);
  const thud = Math.max(0, 1 - Math.abs(t - at(2, "locks") - 0.35) * 6);
  return (
    <Cam z={1.05} y={980} t={t} shake={thud * 0.35}>
      <DayDeck t={t} />
      <Hatch x={330} y={1215} open={1 - shut} bolt={bolt} s={1.5} />
      <Person x={720} y={1270} look={CAPTAIN} t={t} face={-1} mood="angry" armR={lerp(20, 70, step(t, at(2, "blames"), 0.4)) - 40 * shut} armL={15} id="captain" />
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

// 4  The only sailors who never get sick steal fruit from her kitchen.
const S4: React.FC<SP> = ({ t }) => {
  const grab = step(t, at(4, "steal") - 0.1, 0.35);
  const back = step(t, at(4, "kitchen"), 0.4);
  const lx = lerp(760, 830, grab), ly = lerp(990, 900, grab);
  return (
    <Cam z={1.05} y={930} t={t}>
      <Galley t={t} />
      <Crate x={700} y={1060} s={0.8} full={0.85} />
      {/* the stolen lime rides in his hand from the crate into his pocket */}
      <Lime x={back > 0.6 ? lerp(lx, 900, back) : lx} y={back > 0.6 ? lerp(ly, 1060, back) : ly} s={0.65} />
      <Person {...reach({ x: 0, y: 1260, look: WELL(0), t, face: -1, mood: "proud", lean: lerp(0, 10, grab) - 10 * back }, "armR", [lx + 20, ly])} id="thief" />
      <Person x={260} y={1250} look={GIRL} t={t} mood="scared" armL={10} armR={20} id="girl" />
    </Cam>
  );
};

// 5  An old sailor laughs: "Fruit can't fix a dying man!"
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
  const chop = step(t, at(6, "cuts") - 0.15, 0.25);
  const open = step(t, at(6, "open") - 0.05, 0.4);
  return (
    <Cam z={1.2} y={980} x={520} t={t}>
      <Galley t={t} />
      <rect x={420} y={1090} width={300} height={34} rx={10} fill={PAL.wood3} />
      <Lime x={570} y={1050} s={1.0} cut={open} />
      {/* knife in the near hand, the other hand steadies the lime's left half */}
      <Person {...reachBoth({ x: 0, y: 1270, look: GIRL, t, mood: "proud", lean: 8 }, [628, lerp(890, 1000, chop) - lerp(0, 110, open)], limeGrips(570, 1050, 1.0, 0, open)[0])}
        holdR={<Knife r={180} s={0.8} />} id="girl" />
    </Cam>
  );
};

// 7  Every night, she sneaks lime water to the six sickest men.
const S7: React.FC<SP> = ({ t }) => {
  const t0 = at(7, "sneaks"), t1 = at(7, "sickest");
  const walk = clamp((t - t0) / Math.max(0.4, t1 - t0));
  const gx = lerp(180, 600, ease(walk));
  return (
    <Cam z={1.0} y={900} t={t}>
      <BelowDeck t={t} night={1} />
      <SickInHammock x={310} y={600} k={2} t={t} />
      <SickInHammock x={760} y={760} k={1} t={t} />
      <Person x={gx} y={1250} look={GIRL} t={t} legs={walk > 0 && walk < 1 ? 0.6 : 0} lean={walk < 1 ? 6 : 0}
        armR={lerp(40, 80, step(t, t1, 0.4))} holdR={<Cup r={0} s={0.9} t={t} />} mood="calm" id="girl" />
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
      <Chip x={CX} y={360} text={`DAY ${day}`} k={pop(t, (d[day - 1] ?? d[0]) - 0.05, 0.3)} key={day} />
    </Cam>
  );
};

// 9  On the fourth day, the captain catches her and throws the limes into the sea.
const S9: React.FC<SP> = ({ t }) => {
  const grab = step(t, at(9, "catches"), 0.35);
  const thr = clamp((t - at(9, "throws")) / 0.9);
  const splash = clamp((t - at(9, "sea") - 0.1) / 0.8);
  const cx = lerp(560, 760, thr), cy = 1040 - Math.sin(thr * Math.PI) * 320 + thr * 60;
  return (
    <Cam z={1.0} y={940} t={t}>
      <DayDeck t={t} />
      {splash > 0 && [0, 1, 2, 3, 4, 5].map((k) => (
        <ellipse key={k} cx={830 + (k - 2.5) * 40 * splash} cy={980 - Math.sin(splash * Math.PI) * (60 + k * 14)} rx={10} ry={16} fill="#eef6f7" opacity={1 - splash} />
      ))}
      {thr < 1 && <Crate x={cx} y={cy} s={0.6} r={thr * 160} full={1 - thr * 0.6} />}
      <Person {...reach({ x: 0, y: 1270, look: CAPTAIN, t, mood: "angry", lean: lerp(-4, 8, thr) }, "armR", [thr > 0 ? cx : 560, (thr > 0 ? cy : 1040) - 30])} id="captain" />
      <Person x={lerp(240, 190, grab)} y={1250} look={GIRL} t={t} mood="scared" armL={lerp(10, 60, grab)} armR={lerp(10, 70, thr)} id="girl" />
    </Cam>
  );
};

// 10  The crew says she wasted the last fresh food on board.
const S10: React.FC<SP> = ({ t }) => (
  <Cam z={1.05} y={940} t={t}>
    <DayDeck t={t} />
    <Person x={760} y={1270} look={OLD} t={t} face={-1} mood="angry" armR={lerp(20, 85, step(t, at(10, "wasted") - 0.1, 0.3))} mouth={Math.abs(Math.sin(t * 12)) * 0.5} id="old" />
    <Person x={560} y={1260} look={WELL(2)} t={t} face={-1} mood="angry" armL={30} armR={30} scale={0.9} id="crew" />
    <Person x={230} y={1250} look={GIRL} t={t} mood="scared" nod={8} armL={8} armR={8} id="girl" />
  </Cam>
);

// 11  But that night, someone climbs the ladder from below deck.
const S11: React.FC<SP> = ({ t }) => {
  const up = clamp((t - at(11, "climbs")) / 2.2);
  return (
    <Cam z={1.05} y={880} t={t}>
      <BelowDeck t={t} night={1} lantern={0.7} />
      <Ladder x={CX} top={520} bottom={1250} glow={0.4} />
      {/* a figure in shadow climbing rung by rung: only the silhouette, so we don't know who it is yet */}
      <g opacity={step(t, at(11, "someone"), 0.4)}>
        <Person x={CX + 10} y={lerp(1250, 1080, ease(up)) + Math.abs(Math.sin(up * 9)) * -10} look={{ ...SICK(1), skin: "#2a2230", shirt: "#2a2230", pants: "#2a2230", hair: "#2a2230" }}
          t={t} armL={lerp(140, 165, Math.abs(Math.sin(up * 9)))} armR={lerp(165, 140, Math.abs(Math.sin(up * 9)))} face={0.3} id="climber" />
      </g>
    </Cam>
  );
};

// 12  It's one of her six sailors, standing on his own, smiling with pink gums.
const S12: React.FC<SP> = ({ t }) => {
  const smile = t > at(12, "smiling") - 0.1;
  return (
    <Cam z={lerp(1.05, 1.15, ease(t / 4))} y={900} t={t}>
      <BelowDeck t={t} night={1} lantern={1} />
      <Person x={640} y={1260} look={WELL(1)} t={t} face={-1} mood={smile ? "laugh" : "proud"} armL={lerp(10, 120, step(t, at(12, "standing"), 0.5))} armR={20} id="sailor" />
      <Person x={290} y={1250} look={GIRL} t={t} mood={smile ? "laugh" : "scared"} armL={20} armR={lerp(10, 60, step(t, at(12, "smiling"), 0.4))} id="girl" />
    </Cam>
  );
};

// 13  By morning, all six are back on their feet.
const S13: React.FC<SP> = ({ t }) => {
  const xs = [150, 290, 430, 570, 710, 850];
  return (
    <Cam z={1.0} y={960} t={t}>
      <DayDeck t={t} mood="dawn" />
      {xs.map((x, k) => (
        <Person key={k} x={x} y={1240 + (k % 2) * 30} look={WELL(k)} t={t + k * 0.3} mood="proud" armL={lerp(10, 150, step(t, at(13, "feet") + k * 0.06, 0.4))} armR={lerp(10, 140, step(t, at(13, "feet") + k * 0.08, 0.4))} scale={0.7} face={k < 3 ? 1 : -1} id={`six${k}`} />
      ))}
      <Chip x={CX} y={340} text="ALL SIX" k={pop(t, at(13, "six") - 0.05, 0.35)} />
    </Cam>
  );
};

// 14  So how can a sour fruit beat a sickness that killed more sailors than storms and battles?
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

// 16  It's the glue that keeps your skin and gums strong.
const S16: React.FC<SP> = ({ t }) => (
  <Cam fill={0.8} t={t}>
    <LabBg t={t} />
    <GlueMesh t={t} strength={1} s={0.95 * (0.7 + 0.3 * step(t, at(16, "glue") - 0.2, 0.5))} tint={t > at(16, "gums") - 0.05 ? "#f2a3a8" : "#f3c3a6"} />
  </Cam>
);

// 17  Sailors ate dry bread and salted meat for months, with almost no vitamin C.
const S17: React.FC<SP> = ({ t }) => (
  <Cam fill={0.8} t={t}>
    <LabBg t={t} />
    <ShipFood x={CX} y={lerp(1150, 1080, step(t, at(17, "bread") - 0.1, 0.4))} s={1.15} />
    <Meter x={CX} y={560} s={0.85} k={lerp(0.9, 0.04, step(t, at(17, "almost"), 0.8))} label="VITAMIN C" labelK={step(t, at(17, "vitamin") - 0.05, 0.3)} />
  </Cam>
);

// 18  Without it, the glue falls apart, and a little lime juice puts it back.
const S18: React.FC<SP> = ({ t }) => {
  const fall = step(t, at(18, "falls"), 0.9);
  const fix = step(t, at(18, "back") - 0.1, 0.8);
  const juice = step(t, at(18, "juice") - 0.2, 0.3);
  return (
    <Cam fill={0.8} t={t}>
      <LabBg t={t} />
      <GlueMesh t={t} strength={clamp(1 - fall + fix)} vitC={juice} s={0.72} cy={820} />
      {juice > 0.01 && <Lime x={CX + 220} y={380} s={0.9 * juice} cut={1} t={t} drip={juice} r={30} />}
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

// 20  And the captain who called it poison? He eats a lime every morning.
const S20: React.FC<SP> = ({ t }) => {
  const bite = step(t, at(20, "eats") - 0.05, 0.3);
  const sour = t > at(20, "lime") + 0.1;
  return (
    <Cam z={1.1} y={960} t={t}>
      <DayDeck t={t} mood="dawn" />
      <Person {...reach({ x: 0, y: 1270, look: CAPTAIN, t, face: -1, mood: sour ? "dizzy" : "calm" }, "armR", [lerp(600, 520, bite), lerp(1000, 760, bite)])}
        holdR={<Lime x={0} y={-20} s={0.6} cut={bite > 0.5 ? 1 : 0} />} id="captain" />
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
