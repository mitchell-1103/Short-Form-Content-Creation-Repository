// The stage: every drawn thing sits in a hierarchy of transforms (parent -> child), and any component can ask for its
// world matrix. When validation is on (tools/validate.ts), components register their real world-space outlines and
// anchor points here, so the checker measures exactly what is drawn.
import React from "react";
import { I, Mat, Pt, Box, mul, svgMat, apAll, ap, bbox } from "./geom";

export const MatCtx = React.createContext<Mat>(I);
export const useWorld = () => React.useContext(MatCtx);

/** A <g> whose transform is a matrix; children know their world matrix. */
export const Group: React.FC<{ m: Mat; opacity?: number; children?: React.ReactNode }> = ({ m, opacity, children }) => {
  const parent = useWorld();
  return (
    <g transform={svgMat(m)} opacity={opacity}>
      <MatCtx.Provider value={mul(parent, m)}>{children}</MatCtx.Provider>
    </g>
  );
};

export type Rec = {
  kind: "actor" | "face" | "upper" | "prop" | "subject" | "caption" | "check" | "label" | "grip" | "surface" | "rests" | "act" | "effect";
  id: string;
  box?: Box;
  anchors?: Record<string, Pt>;
  checks?: { name: string; ok: boolean; detail: string }[];
  meta?: Record<string, unknown>;
};
let REC: Rec[] | null = null;
export const collect = {
  start() { REC = []; },
  stop(): Rec[] { const r = REC ?? []; REC = null; return r; },
  get on() { return REC !== null; },
};
/** Register local-space points (outline) and anchors in world space. Cheap no-op unless validating. */
export const useRegister = (rec: Omit<Rec, "box" | "anchors"> & { pts?: Pt[]; anchors?: Record<string, Pt> }) => {
  const m = useWorld();
  if (!REC) return;
  const { pts, anchors, ...rest } = rec;
  REC.push({
    ...rest,
    box: pts && pts.length ? bbox(apAll(m, pts)) : undefined,
    anchors: anchors ? Object.fromEntries(Object.entries(anchors).map(([k, p]) => [k, ap(m, p)])) : undefined,
    meta: { ...(rest.meta ?? {}), scale: Math.hypot(m[0], m[1]), ...(rest.meta?.keep && pts ? { wpts: apAll(m, pts) } : {}) },
  });
};
