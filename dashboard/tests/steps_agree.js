// Every part of the status page must show the SAME step. Loads the real page with fake GitHub data for each situation and
// compares: the "Step N of 8" line, the highlighted step pill, the locked-pick line ("Now at step N of 8") and the Cancel
// confirm box. Fails (exit 1) if any two disagree. Needs node + playwright; pipeline/tests/test_dashboard_steps.py runs it.
const {chromium} = require("playwright");
const fs = require("fs"), path = require("path");
const HERE = __dirname, PAGE = path.join(HERE, "..", "status", "index.html"), FIX = JSON.parse(fs.readFileSync(path.join(HERE, "status-fixture.json"), "utf8"));
const cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"};
const now = Date.now(), ago = m => new Date(now - m * 60000).toISOString();
const c = (login, body, min) => ({user: {login}, body, created_at: ago(min)});
const PICK = c("mitchell-1103", "pick 1", 30), BUILD = c("github-actions[bot]", "Picked #1: Nvidia. Building the video now; I'll post the preview here.", 29);
const READY = c("github-actions[bot]", "**job-0002 is ready for your review.**\n\nhttps://www.youtube.com/shorts/JV3v7HXrocQ\n**Title:** Why did Nvidia", 10);
const run = (id, status) => ({id, event: "workflow_dispatch", status, created_at: ago(2), run_started_at: ago(2)});
const jobsOf = (st, step) => ({jobs: [{name: "command", status: "completed", steps: []}, {name: "research", status: "completed", conclusion: "skipped", steps: []},
  {name: "build", status: st, conclusion: null, steps: step ? [{name: step, status: "in_progress"}] : []}, {name: "publish", status: "completed", conclusion: "skipped", steps: []}]});
const SCEN = [
  {name: "pick waiting", snap: {step: 2, stage: "research", status: "awaiting", allowed: ["pick", "cancel"], who: "you", label: "Waiting for your pick"}, thread: [], expect: 2},
  {name: "building", snap: {step: 3, stage: "assets", status: "running", allowed: ["cancel"], who: "pipeline", label: "Building"}, thread: [PICK, BUILD], expect: 3},
  {name: "preview ready", snap: {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"}, thread: [PICK, BUILD, READY], expect: 4},
  {name: "rebuild running over a stale preview", snap: {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"}, thread: [PICK, BUILD, READY], runs: [run(777, "in_progress")], jobs: jobsOf("in_progress", "Build the video (script, assets, edit, cover, review)"), expect: 3},
  {name: "rebuild queued over a stale preview", snap: {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"}, thread: [PICK, BUILD, READY], runs: [run(778, "queued")], jobs: jobsOf("queued", ""), expect: 3},
];
(async () => {
  const b = await chromium.launch(); let bad = 0;
  const srv = require("http").createServer((q, r) => { const u = q.url.split("?")[0]; try { r.setHeader("content-type", u.endsWith(".json") ? "application/json" : "text/html"); r.end(u === "/status.json" ? JSON.stringify(FIX) : fs.readFileSync(PAGE)); } catch (e) { r.statusCode = 404; r.end(); } }).listen(0);
  const url = "http://localhost:" + srv.address().port + "/";
  for (const sc of SCEN) {
    const p = await b.newPage({viewport: {width: 1000, height: 900}});
    FIX.current = {...FIX.current, ...sc.snap}; FIX.generated_at = new Date().toISOString();
    await p.addInitScript(() => localStorage.setItem("shorts_gh_token", "t"));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (/\/runs\/\d+\/jobs/.test(u)) return r.fulfill({json: sc.jobs || {jobs: []}, headers: cors});
      if (u.includes("daily-shorts.yml/runs")) return r.fulfill({json: {workflow_runs: sc.runs || []}, headers: cors});
      if (u.includes("/issues/59/comments")) return r.fulfill({json: sc.thread, headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    const seen = {};
    seen["Now line"] = (/Step (\d) of 8/.exec(await p.textContent("#cur div.now")) || [])[1];
    seen["pill"] = await p.evaluate(() => { const ps = [...document.querySelectorAll("#cur .pill")], i = ps.findIndex(x => x.classList.contains("now")); return i < 0 ? null : String(i + 1); });
    const needs = await p.textContent("#needs"); const m = /step (\d) of 8/.exec(needs); if (m) seen["locked-pick line"] = m[1];
    const cancel = p.locator('#cur button:has-text("Cancel workflow")');
    if (await cancel.count() && !(await cancel.isDisabled())) { await cancel.click(); await p.waitForTimeout(500);
      const t = await p.textContent("#modalbox"); const mm = /step (\d) of 8/.exec(t); if (mm) seen["Cancel confirm"] = mm[1]; }
    const vals = Object.values(seen).map(String), ok = vals.length >= 2 && vals.every(v => v === String(sc.expect));
    console.log(ok ? "OK  " : "FAIL", sc.name, "expect", sc.expect, JSON.stringify(seen)); if (!ok) bad++;
    await p.close();
  }
  srv.close(); await b.close(); process.exit(bad ? 1 : 0);
})();
