// Renders every Nth frame of a story with validation on and returns what each frame registered (outlines, anchors, checks).
import { bundle } from "@remotion/bundler";
import { renderFrames, selectComposition } from "@remotion/renderer";
import fs from "fs";
import os from "os";
import path from "path";

export async function collectFrames(id, { every = 8 } = {}) {
  const serveUrl = await bundle({ entryPoint: path.resolve("remotion/index.ts"), publicDir: path.resolve("remotion/public"), enableCaching: false });
  const browserExecutable = process.env.BROWSER || (fs.existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : null);
  const inputProps = { captions: true, validate: true };
  const composition = await selectComposition({ serveUrl, id, browserExecutable, inputProps });
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "validate-"));
  const frames = new Map();
  await renderFrames({
    composition, serveUrl, inputProps, browserExecutable, outputDir, imageFormat: "jpeg", scale: 0.1, everyNthFrame: every,
    concurrency: Number(process.env.CONCURRENCY || 4), logLevel: "error",
    onStart: () => {}, onFrameUpdate: () => {},
    onBrowserLog: (log) => {
      const m = /^VALIDATE (.*)$/s.exec(log.text);
      if (m) { const d = JSON.parse(m[1]); frames.set(d.frame, d); }
    },
  });
  fs.rmSync(outputDir, { recursive: true, force: true });
  return { fps: composition.fps, frames: [...frames.values()].sort((a, b) => a.frame - b.frame) };
}
