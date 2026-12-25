// Flat-vector art kit for the bedtime shorts: everything is drawn in SVG from code (no stock art, no copied characters).
// Coordinates are in a 1080x1920 frame. Every piece takes `t` (seconds) so it can move on its own.
import React from "react";

export const W = 1080, H = 1920;
// Platform safe zone (templates/brand.json of Mitch's shorts repo): top 13 %, bottom 28 %, left 6 %, right 14 %.
export const SAFE = { top: 250, bottom: 1920 - 538, left: 65, right: 1080 - 151 };
export const CX = (SAFE.left + SAFE.right) / 2; // centred column inside the safe zone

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
      <rect x={0} y={0} width={W} height={H} fill={top} />
      <rect x={0} y={700} width={W} height={H - 700} fill={mid} />
      {!storm && <circle cx={780} cy={sunY} r={150} fill={PAL.sun} />}
      {storm && <circle cx={820} cy={360} r={70} fill="#dfe6f3" opacity={0.25} />}
      {clouds.map(([x, y, s], i) => (
        <Cloud key={i} x={((x as number) + t * (storm ? 22 : 8) * (i % 2 ? 1 : 0.6)) % 1300 - 110} y={y as number} s={s as number}
          fill={storm ? PAL.stormCloud : "#ffffff"} />
      ))}
      {rain > 0 && <Rain t={t} amount={rain} />}
      {flash > 0 && <rect x={0} y={0} width={W} height={H} fill="#ffffff" opacity={flash * 0.55} />}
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
  for (let i = 0; i < 70; i++) {
    const x0 = (i * 137.5) % W, sp = 1500 + (i % 7) * 120;
    const y = ((i * 263 + t * sp) % (H + 200)) - 100;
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
        let d = `M -20 ${H + 20} L -20 ${base}`;
        const pts: [number, number][] = [];
        for (let x = -20; x <= W + 20; x += 20) {
          const yy = base + Math.sin(x / 170 + t * (1.4 + k * 0.3) + k * 2) * amp
            + Math.sin(x / 47 + t * 3.1 + k) * chop;
          pts.push([x, yy]);
          d += ` L ${x} ${yy.toFixed(1)}`;
        }
        d += ` L ${W + 20} ${H + 20} Z`;
        const foam = k === 0 && rough * (1 - smooth) > 0.25 && foamCut < 1;
        return (
          <g key={k}>
            <path d={d} fill={col[k]} />
            {foam && pts.filter((_, i) => i % 9 === 4).map(([fx, fy], i) => (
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
  <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${s})`}>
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
  </g>
);

// ---------------------------------------------------------------- props
export const Barrel: React.FC<{ x: number; y: number; s?: number; rot?: number; empty?: boolean }> = ({ x, y, s = 1, rot = 0 }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${s})`}>
    <path d="M -70 -100 Q -95 0 -70 100 L 70 100 Q 95 0 70 -100 Z" fill={PAL.wood3} />
    <path d="M -25 -100 Q -32 0 -25 100 L 25 100 Q 32 0 25 -100 Z" fill={PAL.wood} opacity={0.5} />
    <rect x={-86} y={-58} width={172} height={18} rx={6} fill="#5d6b7a" />
    <rect x={-86} y={40} width={172} height={18} rx={6} fill="#5d6b7a" />
    <ellipse cx={0} cy={-100} rx={70} ry={16} fill={PAL.wood2} />
    <text x={0} y={18} textAnchor="middle" fontFamily="Montserrat" fontWeight={900} fontSize={44} fill={PAL.wood2}>OIL</text>
  </g>
);

export const Axe: React.FC<{ x: number; y: number; rot?: number; s?: number }> = ({ x, y, rot = 0, s = 1 }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${s})`}>
    <rect x={-8} y={-150} width={16} height={190} rx={8} fill={PAL.wood2} />
    <path d="M 4 -150 L 70 -175 Q 86 -130 70 -90 L 4 -112 Z" fill="#b9c4d0" />
    <path d="M 62 -172 Q 78 -130 62 -93" stroke="#e8eef3" strokeWidth={6} fill="none" />
  </g>
);

export const Bulb: React.FC<{ x: number; y: number; s: number }> = ({ x, y, s }) => (
  <g transform={`translate(${x} ${y}) scale(${s})`}>
    {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
      <rect key={a} x={-5} y={-125} width={10} height={30} rx={5} fill={PAL.sun} transform={`rotate(${a})`} />
    ))}
    <circle cx={0} cy={0} r={70} fill="#ffe58a" />
    <rect x={-30} y={60} width={60} height={34} rx={8} fill="#8b97a8" />
  </g>
);

// ---------------------------------------------------------------- people
export type Look = { skin: string; skin2?: string; shirt: string; shirt2?: string; pants: string; hat?: "cap" | "bandana" | "captain" | "barrel" | "none";
  hatColor?: string; beard?: string; hair?: string; size?: number; belly?: number };

export const LOOKS: Record<string, Look> = {
  boy: { skin: PAL.skin, shirt: "#f4f1ea", shirt2: "#e66a5b", pants: "#3f6e9c", hat: "bandana", hatColor: "#e66a5b", hair: "#5a3a22", size: 1.08 },
  captain: { skin: "#e9b892", shirt: "#2f4f86", pants: "#24324f", hat: "captain", hatColor: "#24324f", beard: "#d9d4cc", size: 1.3 },
  mate: { skin: "#c98d64", shirt: "#4f9a7a", pants: "#6b4a2f", hat: "cap", hatColor: "#e3a33b", beard: "#3a2a1c", size: 1.42, belly: 1 },
};

/** A flat vector person. Pose angles in degrees: arm 0 = hanging, 90 = straight forward. mouth 0..1 open.
 *  Rig rules (Mitch, 2026-12-25: nothing may look misaligned, even in motion):
 *  - the whole upper body (torso, neck, head, both arms) moves as ONE group, so joints never drift apart while breathing
 *    or shaking with laughter;
 *  - each shoe sits inside its leg's group, so it turns with the leg;
 *  - beard, hair and the lower edge of every hat are clipped to the face outline, so their edges follow the face exactly;
 *  - arms hang from the shoulder line of the torso (its own width), with the sleeve tucked into the torso. */
export const Person: React.FC<{
  x: number; y: number; look: Look; t: number; face?: 1 | -1; armL?: number; armR?: number; mouth?: number;
  mood?: "calm" | "scared" | "laugh" | "angry" | "proud" | "dizzy"; lean?: number; lie?: number; hatOff?: boolean; legs?: number; scale?: number;
  holdR?: React.ReactNode;
}> = ({ x, y, look, t, face = 1, armL = 10, armR = 10, mouth = 0, mood = "calm", lean = 0, lie = 0, hatOff = false, legs = 0, scale = 1, holdR }) => {
  const id = React.useId().replace(/:/g, "");
  const s = (look.size ?? 1) * scale;
  const breathe = Math.sin(t * 2.2) * 3;
  const blink = (t % 3.7) < 0.12 ? 0.12 : 1;
  const bw = 120 + (look.belly ? 40 : 0);
  const mouthOpen = mood === "laugh" ? 0.8 + Math.abs(Math.sin(t * 18)) * 0.2 : mood === "scared" ? 0.7 : mouth;
  const shake = mood === "laugh" ? Math.sin(t * 30) * 4 : 0;
  const legSw = Math.sin(t * 12) * legs * 28;
  const shoulderX = bw / 2 - 18;
  const skin2 = look.skin2 ?? PAL.skin2;
  const RX = 76, RY = 82; // face outline
  const Leg: React.FC<{ hx: number; a: number }> = ({ hx, a }) => (
    <g transform={`translate(${hx} -150) rotate(${a})`}>
      <rect x={-17} y={-6} width={34} height={156} rx={16} fill={look.pants} />
      <path d="M -20 136 Q -20 118 0 118 L 22 118 Q 46 120 46 140 L 46 150 L -20 150 Z" fill="#3b2a20" />
    </g>
  );
  const Arm: React.FC<{ sx: number; a: number; hold?: React.ReactNode }> = ({ sx, a, hold }) => (
    <g transform={`translate(${sx} -300) rotate(${-a})`}>
      <rect x={-17} y={-17} width={34} height={157} rx={17} fill={look.shirt} />
      <circle cx={0} cy={140} r={19} fill={look.skin} />
      {hold && <g transform="translate(0 140)">{hold}</g>}
    </g>
  );
  return (
    <g transform={`translate(${x} ${y}) rotate(${lie * -90}) scale(${face * s} ${s})`}>
      <defs>
        <clipPath id={`f${id}`}><ellipse cx={0} cy={0} rx={RX} ry={RY} /></clipPath>
        <clipPath id={`h${id}`}><ellipse cx={0} cy={0} rx={RX + 4} ry={RY + 5} /></clipPath>
        <clipPath id={`b${id}`}><rect x={-bw / 2} y={-330} width={bw} height={200} rx={50} /></clipPath>
      </defs>
      <g transform={`rotate(${lean})`}>
        <ellipse cx={8} cy={4} rx={90} ry={16} fill="#000" opacity={0.15 * (1 - lie)} />
        <Leg hx={-21} a={legSw} />
        <Leg hx={23} a={-legSw} />
        {/* upper body: one group, one offset */}
        <g transform={`translate(0 ${breathe + shake})`}>
          <Arm sx={-shoulderX} a={armL} />
          <rect x={-20} y={-352} width={40} height={40} fill={skin2} />
          <rect x={-bw / 2} y={-330} width={bw} height={200} rx={50} fill={look.shirt} />
          {look.shirt2 && <g clipPath={`url(#b${id})`}>{[0, 1, 2].map((i) => <rect key={i} x={-bw / 2} y={-300 + i * 50} width={bw} height={18} fill={look.shirt2} />)}</g>}
          {look.hat === "captain" && [0, 1, 2].map((i) => <circle key={i} cx={14} cy={-300 + i * 45} r={7} fill="#f2c14e" />)}
          <rect x={-bw / 2} y={-160} width={bw} height={26} rx={10} fill="#3b2a20" />
          <g transform="translate(4 -400)">
            <ellipse cx={RX - 4} cy={8} rx={14} ry={20} fill={skin2} />
            <ellipse cx={0} cy={0} rx={RX} ry={RY} fill={look.skin} />
            <g clipPath={`url(#f${id})`}>
              {look.hair && <path d="M -90 -4 Q -60 -48 0 -46 Q 60 -48 90 -4 L 90 -100 L -90 -100 Z" fill={look.hair} />}
              {look.beard && <path d="M -90 2 Q -60 52 0 50 Q 64 52 90 2 L 90 100 L -90 100 Z" fill={look.beard} />}
            </g>
            {mood === "dizzy" ? (
              <g stroke={PAL.ink} strokeWidth={6} strokeLinecap="round">
                <path d="M 8 -22 l 22 22 M 30 -22 l -22 22" /><path d="M -40 -22 l 22 22 M -18 -22 l -22 22" />
              </g>
            ) : (
              <g>
                <ellipse cx={22} cy={-12} rx={20} ry={24 * blink * (mood === "scared" ? 1.15 : 1)} fill="#fff" />
                <ellipse cx={-26} cy={-12} rx={18} ry={22 * blink * (mood === "scared" ? 1.15 : 1)} fill="#fff" />
                <circle cx={28} cy={-10} r={10 * blink} fill={PAL.ink} />
                <circle cx={-20} cy={-10} r={9 * blink} fill={PAL.ink} />
                {mood === "laugh" && <path d="M 2 -14 Q 22 -34 42 -14 M -44 -14 Q -26 -32 -8 -14" stroke={PAL.ink} strokeWidth={7} fill={look.skin} strokeLinecap="round" />}
                {mood === "angry" && <path d="M 0 -44 L 42 -34 M -46 -34 L -8 -44" stroke={PAL.ink} strokeWidth={8} strokeLinecap="round" />}
                {mood !== "angry" && mood !== "laugh" && <path d={`M 4 ${-46 - (mood === "scared" ? 8 : 0)} Q 22 -56 42 -46 M -44 -46 Q -26 -54 -8 -46`} stroke={look.hair ?? PAL.ink} strokeWidth={6} fill="none" strokeLinecap="round" />}
              </g>
            )}
            <ellipse cx={8} cy={36} rx={mood === "proud" ? 24 : 16 + mouthOpen * 6} ry={mood === "proud" ? 6 : 4 + mouthOpen * 18} fill={mouthOpen > 0.1 ? "#7a2a2a" : PAL.ink} />
            {mouthOpen > 0.3 && <ellipse cx={8} cy={28 - mouthOpen * 3} rx={12} ry={4} fill="#fff" />}
            {!hatOff && look.hat === "bandana" && (
              <g>
                <path d="M -78 -40 L -122 -20 L -112 -60 Z" fill={look.hatColor} />
                <g clipPath={`url(#h${id})`}><path d="M -90 -24 Q 0 -44 90 -24 L 90 -100 L -90 -100 Z" fill={look.hatColor} /></g>
              </g>
            )}
            {!hatOff && look.hat === "cap" && (
              <g>
                <g clipPath={`url(#h${id})`}><path d="M -90 -30 Q 0 -46 90 -30 L 90 -100 L -90 -100 Z" fill={look.hatColor} /></g>
                <path d={`M ${RX - 14} -38 Q ${RX + 50} -40 ${RX + 52} -26 Q ${RX + 20} -22 ${RX - 14} -24 Z`} fill={look.hatColor} />
              </g>
            )}
            {!hatOff && look.hat === "captain" && (
              <g>
                <path d="M -70 -62 Q 0 -150 70 -62 Z" fill={look.hatColor} />
                <rect x={-84} y={-66} width={168} height={34} rx={14} fill="#f4f1ea" />
                <rect x={-90} y={-40} width={180} height={14} rx={7} fill={PAL.ink} />
                <circle cx={0} cy={-84} r={14} fill="#f2c14e" />
              </g>
            )}
            {look.hat === "barrel" && <g transform={`translate(0 ${-RY - 80}) scale(0.85)`}><Barrel x={0} y={0} /></g>}
          </g>
          <Arm sx={shoulderX} a={armR} hold={holdR} />
        </g>
      </g>
    </g>
  );
};

export const FlyingHat: React.FC<{ x: number; y: number; rot: number; color: string }> = ({ x, y, rot, color }) => (
  <g transform={`translate(${x} ${y}) rotate(${rot})`}>
    <path d="M -74 30 Q -70 -40 4 -40 Q 76 -40 78 30 Z" fill={color} /><rect x={20} y={20} width={90} height={18} rx={9} fill={color} />
  </g>
);

export const Splash: React.FC<{ x: number; y: number; k: number }> = ({ x, y, k }) => {
  if (k <= 0 || k >= 1) return null;
  const r = easeOut(k);
  return (
    <g transform={`translate(${x} ${y})`} opacity={1 - Math.max(0, k - 0.6) / 0.4}>
      <path d={`M -400 0 Q -300 ${-500 * r} 0 ${-760 * r} Q 300 ${-500 * r} 400 0 Z`} fill={PAL.foam} />
      {[...Array(10)].map((_, i) => (
        <circle key={i} cx={Math.cos(i * 0.7) * 420 * r} cy={-Math.abs(Math.sin(i * 1.3)) * 700 * r} r={26 + (i % 3) * 10} fill={PAL.foam} />
      ))}
    </g>
  );
};
