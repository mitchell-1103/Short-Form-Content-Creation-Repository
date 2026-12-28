// Renders every Nth frame of a story with validation on and returns what each frame registered (outlines, anchors, checks).
import { bundle } from "@remotion/bundler";
import { renderFrames, selectComposition } from "@remotion/renderer";
import fs from "fs";
import os from "os";
import path from "path";

/** every: sample every Nth frame. moments(frames, fps): frame numbers to look at one by one as well (the instant an action
 *  meets its effect, which a coarse sample would step over). */
export async function collectFrames(id, { every = 8, moments } = {}) {
  const serveUrl = await bundle({ entryPoint: path.resolve("remotion/index.ts"), publicDir: path.resolve("remotion/public"), enableCaching: false });
  const browserExecutable = process.env.BROWSER || (fs.existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : null);
  const inputProps = { captions: true, validate: true };
  const composition = await selectComposition({ serveUrl, id, browserExecutable, inputProps });
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "validate-"));
  const frames = new Map();
  const run = (opts) => renderFrames({
    composition, serveUrl, inputProps, browserExecutable, outputDir, imageFormat: "jpeg", scale: 0.1, ...opts,
    concurrency: Number(process.env.CONCURRENCY || 4), logLevel: "error",
    onStart: () => {}, onFrameUpdate: () => {},
    onBrowserLog: (log) => {
      const m = /^VALIDATE (.*)$/s.exec(log.text);
      if (m) { const d = JSON.parse(m[1]); frames.set(d.frame, d); }
    },
  });
  await run({ everyNthFrame: every });
  if (moments) {
    // neighbouring frames are one short render; a gap starts another
    const want = [...new Set(moments([...frames.values()], composition.fps))].filter((f) => f >= 0 && f < composition.durationInFrames).sort((a, b) => a - b);
    for (let i = 0; i < want.length;) {
      let j = i;
      while (j + 1 < want.length && want[j + 1] - want[j] <= 3) j++;
      await run({ frameRange: [want[i], want[j]] });
      i = j + 1;
    }
  }
  fs.rmSync(outputDir, { recursive: true, force: true });
  return { fps: composition.fps, frames: [...frames.values()].sort((a, b) => a.frame - b.frame) };
}
