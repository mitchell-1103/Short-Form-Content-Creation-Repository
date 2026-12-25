// Renders one still per sentence (the middle of each), plus any extra frames, and a contact sheet, for review.
import { bundle } from "@remotion/bundler";
import { renderStill, selectComposition } from "@remotion/renderer";
import fs from "fs";
import path from "path";
const [id, ...extra] = process.argv.slice(2);
const words = JSON.parse(fs.readFileSync(`remotion/public/${id}/words.json`, "utf8"));
const frames = process.env.ONLY ? extra.map(Number) : [...words.lines.map((l) => Math.round(((l.start + l.end) / 2) * 30)), ...extra.map(Number)];
const serveUrl = await bundle({ entryPoint: path.resolve("remotion/index.ts"), publicDir: path.resolve("remotion/public"), enableCaching: false });
const browserExecutable = process.env.BROWSER || (fs.existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : null);
const composition = await selectComposition({ serveUrl, id, browserExecutable });
fs.mkdirSync(`out/${id}/stills`, { recursive: true });
for (const f of frames) {
  await renderStill({ composition, serveUrl, frame: f, output: `out/${id}/stills/f${String(f).padStart(5, "0")}.png`, browserExecutable, scale: Number(process.env.SCALE || 0.4) });
}
console.log(`stills: ${frames.join(" ")}`);
