// Shared geometry for every illustration (Mitch, 2026-12-25: "make every illustration geometrically coherent").
// All shapes are built from these primitives and placed with 2D affine matrices, so a child is always positioned from its
// parent's real anchor points and outline, never from a separately guessed number.

export type Pt = [number, number];
/** Affine matrix [a, b, c, d, e, f]: x' = a x + c y + e, y' = b x + d y + f (same order as SVG matrix()). */
export type Mat = [number, number, number, number, number, number];

export const I: Mat = [1, 0, 0, 1, 0, 0];
export const mul = (m: Mat, n: Mat): Mat => [
  m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
  m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
  m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5],
];
export const tr = (x: number, y: number): Mat => [1, 0, 0, 1, x, y];
export const rot = (deg: number): Mat => { const r = (deg * Math.PI) / 180, c = Math.cos(r), s = Math.sin(r); return [c, s, -s, c, 0, 0]; };
export const sc = (x: number, y = x): Mat => [x, 0, 0, y, 0, 0];
/** Chain: chain(A, B, C) = A * B * C (apply C first). */
export const chain = (...ms: Mat[]): Mat => ms.reduce((a, b) => mul(a, b), I);
/** The inverse of an affine matrix (to bring a point from a parent's space into a child's). */
export const inv = (m: Mat): Mat => {
  const d = m[0] * m[3] - m[1] * m[2];
  return [m[3] / d, -m[1] / d, -m[2] / d, m[0] / d, (m[2] * m[5] - m[3] * m[4]) / d, (m[1] * m[4] - m[0] * m[5]) / d];
};
export const ap = (m: Mat, p: Pt): Pt => [m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5]];
export const apAll = (m: Mat, ps: Pt[]): Pt[] => ps.map((p) => ap(m, p));
export const svgMat = (m: Mat) => `matrix(${m.map((v) => +v.toFixed(4)).join(" ")})`;
export const dist = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1]);

// ---------------------------------------------------------------- ellipses: the outline every head part follows
export type Ellipse = { cx: number; cy: number; rx: number; ry: number };
/** Point on the ellipse at angle a (degrees; 0 = right, 90 = bottom, as in screen coordinates). */
export const onEllipse = (e: Ellipse, a: number, grow = 0): Pt => {
  const r = (a * Math.PI) / 180;
  return [e.cx + (e.rx + grow) * Math.cos(r), e.cy + (e.ry + grow) * Math.sin(r)];
};
/** Points along the ellipse from angle a0 to a1 (degrees), optionally grown outward by `grow` px. */
export const arc = (e: Ellipse, a0: number, a1: number, grow = 0, n = 48): Pt[] => {
  const out: Pt[] = [];
  for (let i = 0; i <= n; i++) out.push(onEllipse(e, a0 + ((a1 - a0) * i) / n, grow));
  return out;
};
export const ellipsePoly = (e: Ellipse, n = 72) => arc(e, 0, 360, 0, n).slice(0, -1);
/** The y of the ellipse's outline at x, lower (+1) or upper (-1) half. */
export const ellipseYAt = (e: Ellipse, x: number, half: 1 | -1) => {
  const u = Math.max(-1, Math.min(1, (x - e.cx) / e.rx));
  return e.cy + half * e.ry * Math.sqrt(1 - u * u);
};

// ---------------------------------------------------------------- other shapes as point lists
export const roundRect = (x: number, y: number, w: number, h: number, r: number, n = 8): Pt[] => {
  r = Math.min(r, w / 2, h / 2);
  const pts: Pt[] = [];
  const corner = (cx: number, cy: number, a0: number) => {
    for (let i = 0; i <= n; i++) { const a = ((a0 + (90 * i) / n) * Math.PI) / 180; pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]); }
  };
  corner(x + w - r, y + r, -90); corner(x + w - r, y + h - r, 0); corner(x + r, y + h - r, 90); corner(x + r, y + r, 180);
  return pts;
};
/** A capsule (limb) from a to b with radius r. */
export const capsule = (a: Pt, b: Pt, r: number, n = 12): Pt[] => {
  const ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
  const pts: Pt[] = [];
  for (let i = 0; i <= n; i++) { const t = ang - Math.PI / 2 - (Math.PI * i) / n; pts.push([a[0] + r * Math.cos(t), a[1] + r * Math.sin(t)]); }
  for (let i = 0; i <= n; i++) { const t = ang + Math.PI / 2 - (Math.PI * i) / n; pts.push([b[0] + r * Math.cos(t), b[1] + r * Math.sin(t)]); }
  return pts;
};
/** Smooth closed path through points (Catmull-Rom to cubic Bezier), or a straight polygon. */
export const pathOf = (pts: Pt[], closed = true, smooth = false): string => {
  if (!pts.length) return "";
  const f = (v: number) => +v.toFixed(2);
  if (!smooth) return "M " + pts.map((p) => `${f(p[0])} ${f(p[1])}`).join(" L ") + (closed ? " Z" : "");
  const n = pts.length, P = (i: number) => pts[closed ? (i + n) % n : Math.max(0, Math.min(n - 1, i))];
  let d = `M ${f(pts[0][0])} ${f(pts[0][1])}`;
  for (let i = 0; i < (closed ? n : n - 1); i++) {
    const p0 = P(i - 1), p1 = P(i), p2 = P(i + 1), p3 = P(i + 2);
    const c1: Pt = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2: Pt = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C ${f(c1[0])} ${f(c1[1])} ${f(c2[0])} ${f(c2[1])} ${f(p2[0])} ${f(p2[1])}`;
  }
  return d + (closed ? " Z" : "");
};

// ---------------------------------------------------------------- boxes
export type Box = { x0: number; y0: number; x1: number; y1: number };
export const bbox = (pts: Pt[]): Box => {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; }
  return { x0, y0, x1, y1 };
};
export const union = (bs: Box[]): Box | null => (bs.length ? {
  x0: Math.min(...bs.map((b) => b.x0)), y0: Math.min(...bs.map((b) => b.y0)),
  x1: Math.max(...bs.map((b) => b.x1)), y1: Math.max(...bs.map((b) => b.y1)),
} : null);
export const overlap = (a: Box, b: Box) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
export const area = (b: Box) => Math.max(0, b.x1 - b.x0) * Math.max(0, b.y1 - b.y0);
export const inside = (b: Box, c: Box, tol = 0) => b.x0 >= c.x0 - tol && b.y0 >= c.y0 - tol && b.x1 <= c.x1 + tol && b.y1 <= c.y1 + tol;
