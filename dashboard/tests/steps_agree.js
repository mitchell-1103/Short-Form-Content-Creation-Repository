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
const run = (id, status, minAgo = 2, conclusion = null, event = "workflow_dispatch") => ({id, event, status, conclusion, created_at: ago(minAgo), run_started_at: ago(minAgo)});
const READY2 = c("github-actions[bot]", "**job-0002 is ready for your review.**\n\nhttps://www.youtube.com/shorts/NEWPREVIEW1\n**Title:** Why did Nvidia", 1);
const doneBuild = (st = "success") => ({jobs: [{name: "command", status: "completed", conclusion: "skipped", steps: []}, {name: "build", status: "completed", conclusion: st, steps: []}]});
const researchRun = {jobs: [{name: "command", status: "completed", conclusion: "skipped", steps: []}, {name: "research", status: "in_progress", steps: [{name: "Research (researcher agent)", status: "in_progress"}]}, {name: "build", status: "completed", conclusion: "skipped", steps: []}]};
const SNAP4 = {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"};
const jobsOf = (st, step) => ({jobs: [{name: "command", status: "completed", steps: []}, {name: "research", status: "completed", conclusion: "skipped", steps: []},
  {name: "build", status: st, conclusion: null, steps: step ? [{name: step, status: "in_progress"}] : []}, {name: "publish", status: "completed", conclusion: "skipped", steps: []}]});
const SCEN = [
  {name: "pick waiting", snap: {step: 2, stage: "research", status: "awaiting", allowed: ["pick", "cancel"], who: "you", label: "Waiting for your pick"}, thread: [], expect: 2},
  {name: "building", snap: {step: 3, stage: "assets", status: "running", allowed: ["cancel"], who: "pipeline", label: "Building"}, thread: [PICK, BUILD], expect: 3},
  {name: "preview ready", barColor: "daily", snap: {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"}, thread: [PICK, BUILD, READY], expect: 4},
  {name: "rebuild running over a stale preview", snap: {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"}, thread: [PICK, BUILD, READY], runs: [run(777, "in_progress")], jobs: jobsOf("in_progress", "Build the video (script, assets, edit, cover, review)"), expect: 3},
  {name: "GitHub run list fails (e.g. rate limit): paused, not guessed", snap: SNAP4, thread: [PICK, BUILD, READY], runsStatus: 403, expect: 4, approve: "disabled"},
  {name: "run just started, its jobs unreadable: paused", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [run(779, "in_progress")], jobsStatus: 500, expect: 4, approve: "disabled"},
  {name: "research run for a new day does not touch the preview", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [run(780, "in_progress")], jobs: researchRun, expect: 4, approve: "enabled"},
  {name: "newest build finished WITHOUT a new preview: paused", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [run(781, "completed", 2, "success")], jobs: doneBuild(), expect: 4, approve: "disabled"},
  {name: "newest build finished and posted its new preview", snap: SNAP4, thread: [PICK, BUILD, READY, READY2], runs: [run(782, "completed", 4, "success")], jobs: doneBuild(), expect: 4, approve: "enabled"},
  {name: "cancelled rebuild is ignored", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [run(783, "completed", 2, "cancelled")], jobs: doneBuild("cancelled"), expect: 4, approve: "enabled"},
  {name: "only approve/reject replies ran: normal", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [run(784, "completed", 2, "success", "issue_comment")], expect: 4, approve: "enabled"},
  {name: "ANOTHER video's rebuild running does not touch this preview", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [{...run(790, "in_progress"), display_title: "job-0009 · Build again"}], jobs: jobsOf("in_progress", "Build the video (script, assets, edit, cover, review)"), expect: 4, approve: "enabled"},
  {name: "THIS video's named rebuild running over its stale preview", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [{...run(791, "in_progress"), display_title: "job-0002 · Build again"}], jobs: jobsOf("in_progress", "Build the video (script, assets, edit, cover, review)"), expect: 3},
  {name: "video menu: the chosen second video shows its own step", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0003",
    workflows: [{job: "job-0003", title: "Why did Tesla", step: 2, of: 8, label: "Waiting for your pick", who: "you", next: "Pick one story from the list.", allowed: ["pick", "cancel"], issue: 61, stage: "research", status: "awaiting"}, "CUR"], expect: 2},
  {name: "notification: another video waits for its pick -> banner + menu bell, this video unchanged", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 2, of: 8, label: "Waiting for your pick", who: "you", next: "Pick", allowed: ["pick", "cancel"], issue: 61, stage: "research", status: "awaiting"}], thread61: [], ping: /🔔 W3_Daily: Pick a story/, expect: 4, approve: "enabled"},
  {name: "no false alarm: that pick was already sent from the phone", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 2, of: 8, label: "Waiting for your pick", who: "you", next: "Pick", allowed: ["pick", "cancel"], issue: 61, stage: "research", status: "awaiting"}], thread61: [c("mitchell-1103", "pick 2", 1)], ping: null, expect: 4, approve: "enabled"},
  {name: "INSTANT video approved: public at once -> step 8, never 'scheduled'", snap: {step: 5, stage: "publish", status: "running", allowed: ["cancel"], who: "pipeline", label: "Scheduling it on YouTube", mode: "instant"},
    thread: [PICK, BUILD, READY, c("mitchell-1103", "approve", 3), c("github-actions[bot]", "Done. https://www.youtube.com/shorts/JV3v7HXrocQ is uploaded (public).", 1)], expect: 8, approve: "none"},
  {name: "+ New video: lands on the new video at once (Step 1, finding stories), other video untouched", snap: SNAP4, thread: [PICK, BUILD, READY], newPending: true, barColor: "live",
    runs: [{...run(795, "in_progress"), display_title: "Daily Shorts · New workflow"}], jobs: researchRun, expect: 1, approve: "none"},
  {name: "+ New video, GitHub has no run yet (lag): placeholder shows and the researcher is already working, no reload", snap: SNAP4, thread: [PICK, BUILD, READY], newPending: true, runs: [], agentOn: "researcher", expect: 1, approve: "none"},
  {name: "+ New video: once the server knows job-0006, it replaces the placeholder and stays selected", snap: SNAP4, thread: [PICK, BUILD, READY], newPending: true,
    workflows: ["CUR", {job: "job-0006", title: "Research", step: 2, of: 8, label: "Pick a story", who: "you", next: "Tap Pick", allowed: ["pick"], issue: 61, stage: "research", status: "awaiting", mode: "instant", created_at: new Date(now).toISOString()}], expect: 2, sel6: true},
  {name: "rebuild queued over a stale preview", snap: {step: 4, stage: "review", status: "awaiting", allowed: ["approve", "reject", "cancel"], who: "you", label: "Preview ready"}, thread: [PICK, BUILD, READY], runs: [run(778, "queued")], jobs: jobsOf("queued", ""), expect: 3},
  {name: "no false alarm: that video was rejected from the phone (snapshot still says approve)", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 4, of: 8, label: "Preview ready", who: "you", next: "Watch", allowed: ["approve", "reject"], issue: 61, stage: "review", status: "awaiting"}], thread61: [c("mitchell-1103", "pick 2", 30), c("github-actions[bot]", "**job-0003 is ready for your review.**\n\nhttps://www.youtube.com/shorts/ABC\n**Title:** Tesla", 20), c("mitchell-1103", "reject", 1)], ping: null, expect: 4, approve: "enabled"},
  {name: "no false alarm: that video was rejected (bot confirmed)", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 4, of: 8, label: "Preview ready", who: "you", next: "Watch", allowed: ["approve", "reject"], issue: 61, stage: "review", status: "awaiting"}], thread61: [c("github-actions[bot]", "**job-0003 is ready for your review.**\n\nhttps://www.youtube.com/shorts/ABC\n**Title:** Tesla", 20), c("mitchell-1103", "reject", 2), c("github-actions[bot]", "Rejected. Nothing was published.", 1)], ping: null, expect: 4, approve: "enabled"},
  {name: "no false alarm: snapshot says rejected", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 4, of: 8, label: "Preview ready", who: "you", next: "Watch", allowed: ["approve", "reject"], issue: 61, stage: "review", status: "rejected"}], thread61: [], ping: null, expect: 4, approve: "enabled"},
  {name: "no guessing from the old snapshot when that video's thread can't be read", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 4, of: 8, label: "Preview ready", who: "you", next: "Watch", allowed: ["approve", "reject"], issue: 61, stage: "review", status: "awaiting"}], thread61Status: 500, ping: null, expect: 4, approve: "enabled"},
  // ---- Video panel matrix (Mitch, 2026-12-20): the embedded video is ONLY the newest build, matching the step; else a plain state ----
  // pv = the Make-preview file for job-0002 (min = how long ago it was built; none = no file; notime = file without a time). video = what must show.
  {name: "VIDEO pick step with an old preview file: no video", snap: {step: 2, stage: "research", status: "awaiting", allowed: ["pick", "cancel"], who: "you", label: "Waiting for your pick"}, thread: [], pv: {min: 600}, video: "none", expect: 2},
  {name: "VIDEO building with an old preview file: building state, no old video", snap: {step: 3, stage: "assets", status: "running", allowed: ["cancel"], who: "pipeline", label: "Building"}, thread: [PICK, BUILD], pv: {min: 600}, video: "building", expect: 3},
  {name: "VIDEO rebuild running over a stale preview: building state", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [run(777, "in_progress")], jobs: jobsOf("in_progress", "Build the video (script, assets, edit, cover, review)"), pv: {min: 600}, video: "building", expect: 3},
  {name: "VIDEO preview ready, file built just before the ready post: plays", snap: SNAP4, thread: [PICK, BUILD, READY], pv: {min: 12}, video: "video", expect: 4, approve: "enabled"},
  {name: "VIDEO preview ready, file is hours older than the newest build: not embedded, YouTube link", snap: {...SNAP4, uploaded_at: ago(10)}, thread: [PICK, BUILD, READY], pv: {min: 480}, video: "youtube", expect: 4, approve: "enabled"},
  {name: "VIDEO newest build posted after the file: old file hidden", snap: SNAP4, thread: [PICK, BUILD, READY, READY2], runs: [run(782, "completed", 4, "success")], jobs: doneBuild(), pv: {min: 300}, video: "youtube", expect: 4, approve: "enabled"},
  {name: "VIDEO preview ready, no preview file: nothing, no empty player", snap: SNAP4, thread: [PICK, BUILD, READY], pv: {none: true}, video: "none", expect: 4, approve: "enabled"},
  {name: "VIDEO preview file without a time: cannot prove newest, not shown", snap: SNAP4, thread: [PICK, BUILD, READY], pv: {notime: true}, video: "none", expect: 4, approve: "enabled"},
  {name: "VIDEO paused (run list fails): old file still follows the same rule", snap: SNAP4, thread: [PICK, BUILD, READY], runsStatus: 403, pv: {min: 12}, video: "video", expect: 4, approve: "disabled"},
  {name: "VIDEO approved, Instant public: old preview file not shown on the live step", snap: {step: 5, stage: "publish", status: "running", allowed: ["cancel"], who: "pipeline", label: "Scheduling it on YouTube", mode: "instant", uploaded_at: ago(2)},
    thread: [PICK, BUILD, READY, c("mitchell-1103", "approve", 3), c("github-actions[bot]", "Done. https://www.youtube.com/shorts/JV3v7HXrocQ is uploaded (public).", 1)], pv: {min: 600}, video: "youtube", expect: 8, approve: "none"},
  {name: "VIDEO rejected: the rejected build is not shown", snap: SNAP4, thread: [PICK, BUILD, READY, c("mitchell-1103", "reject", 3), c("github-actions[bot]", "Rejected. Nothing was published.", 2)], pv: {min: 12}, video: "none", expect: 0, approve: "none"},
  {name: "VIDEO cancelled: no video", snap: SNAP4, thread: [PICK, BUILD, READY, c("github-actions[bot]", "Cancelled. Nothing was published.", 2)], pv: {min: 12}, video: "none", expect: 0, approve: "none"},
  {name: "VIDEO file will not load: panel says so instead of a blank player", snap: SNAP4, thread: [PICK, BUILD, READY], pv: {min: 12, broken: true}, video: "failed", expect: 4, approve: "enabled"},
  // ---- Daily route + Daily/Live together (Mitch, 2026-12-20): scheduled, approved with a time, rebuild, menu switching ----
  {name: "DAILY VIDEO approved, upload in progress (step 5): old preview file hidden", snap: {step: 5, stage: "publish", status: "running", allowed: ["cancel"], who: "pipeline", label: "Posting to YouTube", uploaded_at: ago(1)},
    thread: [PICK, BUILD, READY, c("mitchell-1103", "approve 4pm", 3), c("github-actions[bot]", "Approved. Uploading.", 2)], pv: {min: 600}, video: "youtube", expect: 5, approve: "disabled"},
  {name: "DAILY VIDEO scheduled with a publish time (step 6): no stale embed, link to the YouTube video", snap: {step: 6, stage: "publish", status: "done", allowed: ["cancel"], who: "pipeline", label: "Scheduled", uploaded_at: ago(1), publish_at: new Date(now + 6 * 3600000).toISOString(), publish_at_source: "youtube"},
    thread: [PICK, BUILD, READY, c("mitchell-1103", "approve 4pm", 3), c("github-actions[bot]", "Done. https://www.youtube.com/shorts/JV3v7HXrocQ is uploaded and goes public at " + new Date(now + 6 * 3600000).toISOString().replace(/\.\d+Z/, "Z") + " (UTC).", 1)], pv: {min: 600}, video: "youtube", expect: 6, approve: "disabled"},
  {name: "DAILY VIDEO scheduled, same build as the preview file: nothing stale", snap: {step: 6, stage: "publish", status: "done", allowed: ["cancel"], who: "pipeline", label: "Scheduled", publish_at: new Date(now + 6 * 3600000).toISOString(), publish_at_source: "youtube"},
    thread: [PICK, BUILD, READY, c("mitchell-1103", "approve 4pm", 3), c("github-actions[bot]", "Done. https://www.youtube.com/shorts/JV3v7HXrocQ is uploaded and goes public at " + new Date(now + 6 * 3600000).toISOString().replace(/\.\d+Z/, "Z") + " (UTC).", 1)], pv: {min: 12}, video: "video", expect: 6, approve: "disabled"},
  {name: "DAILY VIDEO rebuild queued over a stale preview: building state", snap: SNAP4, thread: [PICK, BUILD, READY], runs: [{...run(778, "queued"), display_title: "job-0002 · Build again"}], jobs: jobsOf("queued", ""), pv: {min: 600}, video: "building", expect: 3},
  {name: "DAILY VIDEO + LIVE video both present, Daily selected: Daily's own preview plays", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002", pv: {min: 12}, video: "video", expect: 4, approve: "enabled",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 4, of: 8, label: "Preview ready", who: "you", next: "Watch", allowed: ["approve", "reject"], issue: 61, stage: "review", status: "awaiting", mode: "instant"}], thread61: [PICK, BUILD, c("github-actions[bot]", "**job-0003 is ready for your review.**\n\nhttps://www.youtube.com/shorts/LIVEPREV01\n**Title:** Why did Tesla", 5)]},
  {name: "DAILY + LIVE both present, Live selected: Daily's preview never leaks onto it", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0003", pv: {min: 12}, video: "none", expect: 4, approve: "enabled",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 4, of: 8, label: "Preview ready", who: "you", next: "Watch", allowed: ["approve", "reject"], issue: 61, stage: "review", status: "awaiting", mode: "instant"}], thread61: [PICK, BUILD, c("github-actions[bot]", "**job-0003 is ready for your review.**\n\nhttps://www.youtube.com/shorts/LIVEPREV01\n**Title:** Why did Tesla", 5)]},
  {name: "DAILY + LIVE both present, Live is building, Daily selected: Daily keeps its own newest video", snap: SNAP4, thread: [PICK, BUILD, READY], sel: "job-0002", pv: {min: 12}, video: "video", expect: 4, approve: "enabled",
    workflows: ["CUR", {job: "job-0003", title: "Why did Tesla", step: 3, of: 8, label: "Building", who: "pipeline", next: "Wait", allowed: ["cancel"], issue: 61, stage: "assets", status: "running", mode: "instant"}], thread61: [PICK, BUILD]},
  // ---- AUTO video (Mitch, 2026-12-30): purple, no pick, no approve, still shows its current step ----
  {name: "AUTO video choosing its story (step 2): nothing to pick", snap: {step: 2, stage: "research", status: "awaiting", allowed: [], who: "pipeline", label: "Choosing the story by itself", mode: "auto", issue: null, issue_url: null}, thread: [], expect: 2, approve: "none", barColor: "auto"},
  {name: "AUTO video building (step 3): purple bar", snap: {step: 3, stage: "assets", status: "running", allowed: [], who: "pipeline", label: "Building video (assets)", mode: "auto", issue: null, issue_url: null}, thread: [], expect: 3, approve: "none", barColor: "auto"},
  {name: "AUTO video checked and publishing by itself (step 4): no approve button", snap: {step: 4, stage: "review", status: "awaiting", allowed: [], who: "pipeline", label: "Checking, then publishing by itself", mode: "auto", issue: null, issue_url: null}, thread: [], expect: 4, approve: "none", barColor: "auto"},
  {name: "AUTO video scheduled for noon (step 6)", snap: {step: 6, stage: "publish", status: "done", allowed: [], who: "pipeline", label: "Scheduled", mode: "auto", issue: null, issue_url: null, publish_at: new Date(now + 3600000).toISOString()}, thread: [], expect: 6, approve: "none", barColor: "auto"},
];
(async () => {
  const b = await chromium.launch(); let bad = 0;
  const srv = require("http").createServer((q, r) => { const u = q.url.split("?")[0]; try { r.setHeader("content-type", u.endsWith(".json") ? "application/json" : "text/html"); r.end(u === "/status.json" ? JSON.stringify(FIX) : fs.readFileSync(PAGE)); } catch (e) { r.statusCode = 404; r.end(); } }).listen(0);
  const url = "http://localhost:" + srv.address().port + "/";
  for (const sc of SCEN) {
    if (process.env.ONLY && !sc.name.includes(process.env.ONLY)) continue;
    const p = await b.newPage({viewport: {width: 1000, height: 900}});
    FIX.current = {...FIX.current, ...sc.snap}; FIX.generated_at = new Date().toISOString();
    FIX.workflows = sc.workflows ? sc.workflows.map(w => w === "CUR" ? FIX.current : w) : [FIX.current];
    { const j0 = FIX.jobs.find(x => x.id === "job-0002"); const pv = sc.pv;
      delete j0.preview_video_url; delete j0.preview_video_at; delete j0.preview_poster_url; delete FIX.current.uploaded_at;
      if (sc.snap.uploaded_at) FIX.current.uploaded_at = sc.snap.uploaded_at;
      if (pv && !pv.none) { j0.preview_video_url = "http://localhost/pv-job-0002.mp4"; if (!pv.notime) j0.preview_video_at = ago(pv.min); } }
    FIX.limits = {max_active: 3, active: FIX.workflows.length, upload_budget: 6};
    if (!(sc.pv && sc.pv.broken)) await p.addInitScript(() => document.addEventListener("error", e => { if (e.target && e.target.tagName === "VIDEO") e.stopImmediatePropagation(); }, true));   // fake file: only the "broken" scenario lets the load error through
    await p.addInitScript(([sel, np]) => { localStorage.setItem("shorts_gh_token", "t"); if (sel) localStorage.setItem("shorts_wf", sel); else localStorage.removeItem("shorts_wf");
      if (np) { localStorage.setItem("shorts_wf_new", JSON.stringify({at: np})); localStorage.setItem("shorts_wf", "__new"); } else localStorage.removeItem("shorts_wf_new"); }, [sc.sel || "", sc.newPending ? now - 90000 : 0]);
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (/\/runs\/\d+\/jobs/.test(u)) return sc.jobsStatus ? r.fulfill({status: sc.jobsStatus, json: {}, headers: cors}) : r.fulfill({json: sc.jobs || {jobs: []}, headers: cors});
      if (u.includes("daily-shorts.yml/runs")) return sc.runsStatus ? r.fulfill({status: sc.runsStatus, json: {}, headers: cors}) : r.fulfill({json: {workflow_runs: sc.runs || []}, headers: cors});
      if (u.includes("/issues/59/comments")) return r.fulfill({json: sc.thread, headers: cors});
      if (u.includes("/issues/61/comments")) return sc.thread61Status ? r.fulfill({status: sc.thread61Status, json: {}, headers: cors}) : r.fulfill({json: sc.thread61 || [], headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.route("http://localhost/pv-job-0002.mp4", r => r.fulfill({status: 404, body: "no"}));
    await p.goto(url); await p.waitForTimeout(1800);
    const seen = {};
    // invariant for EVERY scenario: a video is only embedded on steps 4 to 8, never for a rejected/cancelled/building/pick state
    { const vids = await p.locator("#cur video").count(), box = (await p.locator("#cur .pvbox").allTextContents()).join(" ");
      const got = vids ? "video" : /could not load/.test(box) ? "failed" : /Building the new video/.test(box) ? "building" : /is on YouTube, private/.test(box) ? "youtube" : "none";
      const stepOk = !vids || (+sc.expect >= 4);
      const want = sc.video || (vids ? got : "none");
      if (!stepOk || (sc.video && got !== sc.video && !(sc.video === "failed" && got === "failed")) || (sc.video === "video" && !vids)) { console.log("FAIL", sc.name, "video panel", got, "wanted", sc.video, "step", sc.expect); bad++; } }
    if (sc.newPending) { const v = await p.inputValue("#wfsel"), t = await p.textContent("#cur");
      const okn = sc.sel6 ? v === "job-0006" && /Step 2 of 8/.test(t) : v === "__new_p" && /Step 1 of 8: Finding stories/.test(t) && /New video/.test(t);
      if (!okn) { console.log("FAIL", sc.name, "new", v, t.slice(0, 120)); bad++; } }
    if (sc.agentOn) { const on = await p.$$eval("#crew .ag.on", e => e.map(x => x.className)); if (!on.some(c => c.includes("a-" + sc.agentOn))) { console.log("FAIL", sc.name, "agent not working", on); bad++; } }
    if ("ping" in sc) { const t = await p.textContent("#pings"), menu = await p.textContent("#wfsel"), title = await p.title();
      const okp = sc.ping ? sc.ping.test(t) && /🔔 W3_Daily · [^\n]*(Your turn|Needs you)/.test(menu) && /^\(1\) /.test(title) : !t.trim() && !/🔔|Needs you/.test(menu) && !/^\(\d+\)/.test(title);
      if (!okp) { console.log("FAIL", sc.name, "pings", JSON.stringify({t, menu, title})); bad++; } }
    if (sc.sel) { const v = await p.inputValue("#wfsel"), menu = await p.textContent("#wfsel");
      if (v !== sc.sel || !/\+ New video/.test(menu)) { console.log("FAIL", sc.name, "menu", v, menu); bad++; } }
    seen["Now line"] = (/Step (\d) of 8/.exec(await p.textContent("#cur div.now")) || [])[1];
    seen["bar"] = await p.evaluate(() => { const b = document.querySelector("#cur .prog"); return b ? b.getAttribute("aria-valuenow") : null; });
    // the bar must LOOK filled only up to the step: measured fill width, and the empty part keeps the dark track colour
    seen["bar fill"] = await p.evaluate(() => { const b = document.querySelector("#cur .prog"), f = b && b.querySelector("span"); if (!b) return null;
      if (getComputedStyle(b).backgroundColor !== "rgb(29, 35, 53)") return "track painted over";
      return String(Math.round(f.getBoundingClientRect().width / b.getBoundingClientRect().width * 8)); });
    const barCls = await p.evaluate(() => { const b = document.querySelector("#cur .prog"); return b ? b.className : ""; });
    if (barCls && sc.barColor && !barCls.includes("pg-" + sc.barColor)) { console.log("FAIL", sc.name, "bar colour", barCls); bad++; }
    if (!(await p.evaluate(() => [...document.querySelectorAll("#cur .pill.done i")].every((x, i) => x.textContent === "✓" + (i + 1))))) seen["done pill number"] = "missing";
    seen["pill"] = await p.evaluate(() => { const ps = [...document.querySelectorAll("#cur .pill")], i = ps.findIndex(x => x.classList.contains("now")); return i < 0 ? null : String(i + 1); });
    const needs = await p.textContent("#needs"); const m = /step (\d) of 8/.exec(needs); if (m) seen["locked-pick line"] = m[1];
    const ap = p.locator('#cur button:has-text("Approve")'); const approve = !(await ap.count()) ? "none" : (await ap.isDisabled()) ? "disabled" : "enabled";
    const cancel = p.locator('#cur button:has-text("Cancel video")');
    if (await cancel.count() && !(await cancel.isDisabled())) { await cancel.click(); await p.waitForTimeout(500);
      const t = await p.textContent("#modalbox"); const mm = /step (\d) of 8/.exec(t); if (mm) seen["Cancel confirm"] = mm[1]; }
    if (sc.expect === 0 && seen["pill"] === null) delete seen["pill"];   // ended (rejected/cancelled) cards highlight no step
    const vals = Object.values(seen).map(String), wantApprove = sc.approve || (sc.expect === 4 ? "enabled" : sc.expect === 3 ? "disabled" : approve);
    const ok = vals.length >= 2 && vals.every(v => v === String(sc.expect)) && approve === wantApprove; seen.approve = approve;
    console.log(ok ? "OK  " : "FAIL", sc.name, "expect", sc.expect, JSON.stringify(seen)); if (!ok) bad++;
    await p.close();
  }
  // The "Last workflow run" light: a fully skipped / cancelled run is never red; a real failure is red with an exact fix.
  for (const sc of [{name: "last run skipped (comment on a pull request): not red", runs: [run(801, "completed", 5, "skipped", "issue_comment")], state: "ok", red: false},
                    {name: "last run cancelled: not red", runs: [run(802, "completed", 5, "cancelled")], state: "ok", red: false},
                    {name: "skipped run on top of a good one: green", runs: [run(803, "completed", 5, "skipped", "issue_comment"), run(804, "completed", 50, "success")], state: "ok", red: false},
                    {name: "real failure: red, with a retry fix (not 'read the red step')", runs: [run(805, "completed", 5, "failure")], state: "fail", fix: /retry/, red: true}]) {
    const p = await b.newPage({viewport: {width: 1000, height: 900}});
    FIX.current = {...FIX.current, ...SNAP4}; FIX.generated_at = ago(1);
    await p.addInitScript(() => localStorage.setItem("shorts_gh_token", "t"));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (/\/runs\/\d+\/jobs/.test(u)) return r.fulfill({json: {jobs: []}, headers: cors});
      if (u.includes("daily-shorts.yml/runs")) return r.fulfill({json: {workflow_runs: sc.runs}, headers: cors});
      if (u.includes("/issues/59/comments")) return r.fulfill({json: [PICK, BUILD, READY], headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    const tile = p.locator(".tile", {hasText: "Last workflow run"}), cls = await tile.getAttribute("class"), txt = await tile.textContent(), bn = await p.textContent("#banner");
    const ok = cls.includes(sc.state) && (!sc.fix || sc.fix.test(txt)) && !/red step/.test(txt + bn) && /Last workflow run/.test(bn) === sc.red;
    console.log(ok ? "OK  " : "FAIL", sc.name, JSON.stringify({cls, banner: bn.slice(0, 60)})); if (!ok) bad++;
    await p.close();
  }
  // (This block pins the page's clock to 18:00 UTC: "did the 7 AM run happen" depends on the time of day, and the test must not.)
  const _d = new Date(); let FIXED = Date.UTC(_d.getUTCFullYear(), _d.getUTCMonth(), _d.getUTCDate(), 18); if (FIXED > Date.now()) FIXED -= 86400000;
  const fagos = m => new Date(FIXED - m * 60000).toISOString(), frun = (id, status, minAgo, conclusion = null, event = "workflow_dispatch") => ({id, event, status, conclusion, created_at: fagos(minAgo), run_started_at: fagos(minAgo)});
  // No false alarms: today's research is judged by its OUTCOME. A late duplicate run that failed must not turn the tiles red.
  for (const sc of [{name: "today's job exists, late schedule run failed: 7 AM tile green (DONE), banner clean", rt: {job: "job-0005", created_at: fagos(300)}, runs: [frun(810, "completed", 5, "failure", "schedule")], timer: "ok", word: /DONE/, banner: false},
                    {name: "no job today and the run failed: 7 AM tile red with a Start research fix", rt: null, runs: [frun(811, "completed", 5, "failure", "schedule")], timer: "fail", word: /FAILED|MISSED/, banner: true, fix: /Start research now/},
                    {name: "wrong advice guarded: job in review, a red tile says Start research now -> it is replaced and links to the run", rt: {job: "job-0002", created_at: fagos(300)}, runs: [frun(813, "completed", 5, "failure")],
                     last: {run_id: 813, state: "fail", detail: "x", fix: "Tap 'Start research now' (top bar) to run research again", url: "https://github.com/o/r/actions/runs/813"}, lastState: "fail", noStart: true},
                    {name: "a real failure links straight to the run (Direct)", rt: null, runs: [frun(814, "completed", 5, "failure")],
                     last: {run_id: 814, state: "fail", detail: "x", fix: "Reply `retry` on the job's issue", url: "https://github.com/o/r/actions/runs/814"}, lastState: "fail", link: /Open the run/},
                    {name: "server judged that failed run a harmless duplicate: Last workflow run stays green", rt: {job: "job-0005", created_at: fagos(300)}, runs: [frun(812, "completed", 5, "failure", "schedule")], last: {run_id: 812, state: "ok", detail: "A late duplicate research run failed", fix: null}, lastState: "ok"}]) {
    const p = await b.newPage({viewport: {width: 1000, height: 900}}), F = JSON.parse(JSON.stringify(FIX));
    F.current = {...F.current, ...SNAP4}; F.generated_at = fagos(1); F.research_today = sc.rt;
    if (sc.last) F.checks = F.checks.map(c => c.id === "lastrun" ? {...c, ...sc.last} : c);
    await p.addInitScript(() => localStorage.setItem("shorts_gh_token", "t")); await p.clock.setFixedTime(new Date(FIXED));
    await p.route("**/status.json*", r => r.fulfill({json: F}));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (/\/runs\/\d+\/jobs/.test(u)) return r.fulfill({json: {jobs: []}, headers: cors});
      if (u.includes("daily-shorts.yml/runs")) return r.fulfill({json: {workflow_runs: sc.runs}, headers: cors});
      if (u.includes("/issues/59/comments")) return r.fulfill({json: [PICK, BUILD, READY], headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    const bn = await p.textContent("#banner"); let ok = true; const info = {};
    if (sc.timer) { const t = p.locator(".tile", {hasText: "7 AM auto-run"}), cls = await t.getAttribute("class"), txt = await t.textContent(); info.timer = cls;
      ok = ok && cls.includes(sc.timer) && (!sc.word || sc.word.test(txt)) && (!sc.fix || sc.fix.test(txt)) && /7 AM auto-run/.test(bn) === !!sc.banner; }
    if (sc.lastState) { const t = p.locator(".tile", {hasText: "Last workflow run"}); const cls = await t.getAttribute("class"), txt = await t.textContent(); info.last = cls;
      ok = ok && cls.includes(sc.lastState) && (sc.noStart ? !/Tap 'Start research now'/.test(txt + bn) && /second copy/.test(txt) : sc.link ? true : !/Last workflow run/.test(bn)) && (!sc.link || sc.link.test(txt)); }
    console.log(ok ? "OK  " : "FAIL", sc.name, JSON.stringify(info)); if (!ok) bad++;
    await p.close();
  }
  // To-do: only when something is outstanding; open pull requests show up live; a closed (done) item is hidden.
  for (const sc of [{name: "to-do hidden when nothing is outstanding", todo: [], prs: [], want: false},
                    {name: "to-do item closed by its done_when rule (server says so) disappears; the page shows nothing", todo: [{id: "auto1", what: "Verify starter", status: "watch"}], prs: [], doneIds: {auto1: "a run exists"}, want: false},
                    {name: "to-do shows a watched item and an open PR, hides a done one", todo: [{what: "Verify starter", status: "watch", link: "https://x"}, {what: "Old thing", status: "watch", done: true}], prs: [{number: 7, title: "Fix it", html_url: "https://github.com/o/r/pull/7"}], want: true, has: [/Verify starter/, /PR 7: Fix it/, /To-do \(2\)/], not: /Old thing/}]) {
    const p = await b.newPage({viewport: {width: 1000, height: 900}}), F = JSON.parse(JSON.stringify(FIX)); F.generated_at = ago(1); if (sc.doneIds) F.todo_done = sc.doneIds;
    await p.route("**/status.json*", r => r.fulfill({json: F})); await p.route("**/todo.json*", r => r.fulfill({json: {items: sc.todo}}));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (u.includes("/pulls")) return r.fulfill({json: sc.prs, headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    const txt = await p.textContent("#todo"), shown = txt.trim().length > 0;
    const ok = shown === sc.want && (sc.has || []).every(x => x.test(txt)) && (!sc.not || !sc.not.test(txt));
    console.log(ok ? "OK  " : "FAIL", sc.name, JSON.stringify({shown})); if (!ok) bad++;
    await p.close();
  }
  // Never go stale while open: an old snapshot makes the page start a Status lights run itself; a fresh one does not; an action does.
  for (const sc of [{name: "snapshot 20 min old: page asks for a refresh itself", age: 20, token: true, want: 1},
                    {name: "snapshot 3 min old: no extra run", age: 3, token: true, want: 0},
                    {name: "snapshot 20 min old, no token: cannot ask", age: 20, token: false, want: 0},
                    {name: "snapshot 60 min old: STALE says it is refreshing", age: 60, token: true, want: 1, text: /Refreshing now/}]) {
    const posts = [], p = await b.newPage({viewport: {width: 1000, height: 900}});
    FIX.current = {...FIX.current, ...SNAP4}; FIX.generated_at = ago(sc.age);
    if (sc.token) await p.addInitScript(() => localStorage.setItem("shorts_gh_token", "t"));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (q.method() === "POST") { posts.push(u); return r.fulfill({status: 204, headers: cors}); }
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    const n = posts.filter(u => u.includes("status.yml/dispatches")).length, bn = await p.textContent("#banner");
    const ok = n === sc.want && (!sc.text || sc.text.test(bn));
    console.log(ok ? "OK  " : "FAIL", sc.name, JSON.stringify({dispatches: n})); if (!ok) bad++;
    await p.close();
  }
  {   // an action (Reject here) refreshes the page's snapshot right away
    const posts = [], p = await b.newPage({viewport: {width: 1000, height: 900}});
    FIX.current = {...FIX.current, ...SNAP4}; FIX.generated_at = ago(1);
    await p.addInitScript(() => localStorage.setItem("shorts_gh_token", "t"));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (q.method() === "POST") { posts.push(u); return r.fulfill({status: u.includes("/comments") ? 201 : 204, json: {}, headers: cors}); }
      if (u.includes("/issues/59/comments")) return r.fulfill({json: [PICK, BUILD, READY], headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    await p.click('#cur button:has-text("Reject")'); await p.waitForTimeout(500);
    const go = p.locator("#modalbox button.go, #modalbox button:has-text('Reject')"); if (await go.count()) await go.last().click();
    await p.waitForTimeout(1500);
    const ok = posts.some(u => u.includes("/comments")) && posts.some(u => u.includes("status.yml/dispatches"));
    console.log(ok ? "OK  " : "FAIL", "after an action the page asks for a fresh snapshot", JSON.stringify(posts.map(u => u.split("/").slice(-2).join("/")))); if (!ok) bad++;
    await p.close();
  }
  // A build starts AFTER the page loaded: the Approve click itself must re-check GitHub and send nothing.
  {
    const sc = {snap: SNAP4, thread: [PICK, BUILD, READY], runs: []}, posts = [];
    const p = await b.newPage({viewport: {width: 1000, height: 900}});
    FIX.current = {...FIX.current, ...sc.snap}; FIX.generated_at = new Date().toISOString();
    FIX.workflows = sc.workflows ? sc.workflows.map(w => w === "CUR" ? FIX.current : w) : [FIX.current];
    FIX.limits = {max_active: 3, active: FIX.workflows.length, upload_budget: 6};
    await p.addInitScript(([sel, np]) => { localStorage.setItem("shorts_gh_token", "t"); if (sel) localStorage.setItem("shorts_wf", sel); else localStorage.removeItem("shorts_wf");
      if (np) { localStorage.setItem("shorts_wf_new", JSON.stringify({at: np})); localStorage.setItem("shorts_wf", "__new"); } else localStorage.removeItem("shorts_wf_new"); }, [sc.sel || "", sc.newPending ? now - 90000 : 0]);
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (q.method() === "POST") { posts.push(u); return r.fulfill({status: 201, json: {}, headers: cors}); }
      if (/\/runs\/\d+\/jobs/.test(u)) return r.fulfill({json: jobsOf("in_progress", "Build the video (script, assets, edit, cover, review)"), headers: cors});
      if (u.includes("daily-shorts.yml/runs")) return r.fulfill({json: {workflow_runs: sc.runs}, headers: cors});
      if (u.includes("/issues/59/comments")) return r.fulfill({json: sc.thread, headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    sc.runs = [run(790, "in_progress")];   // the rebuild starts now, the page has not noticed yet
    await p.click('#cur button:has-text("Approve")'); await p.waitForTimeout(700);
    const t = await p.textContent("#modalbox"), ok = /Not now/.test(t) && posts.length === 0;
    console.log(ok ? "OK  " : "FAIL", "Approve clicked just after a build started: refused, nothing sent", JSON.stringify({posts: posts.length})); if (!ok) bad++;
    await p.close();
  }
  // Start status (Mitch, 2026-12-20): a start that cannot run shows a permanent status with reason + fix; it stays until the next start works.
  for (const sc of [{name: "+ New video refused by GitHub (403): status line on the page with the fix, stays after the toast", fn: "newWorkflow", status: 403, want: /Could not start: \+ New video[\s\S]*GitHub said 403[\s\S]*Actions: Read and write/},
                    {name: "Start research with no connection: status says so", fn: "startRun", status: 0, want: /Could not start: Start research[\s\S]*no connection/},
                    {name: "New Daily refused (403): status line", fn: "newDaily", status: 403, want: /Could not start: New Daily video[\s\S]*403/},
                    {name: "Make preview with a picked story refused (500): status line", fn: "makePreview", status: 500, want: /Could not start: Make preview[\s\S]*500/}]) {
    const p = await b.newPage({viewport: {width: 1000, height: 900}}); let dispatchStatus = sc.status, posts = 0;
    FIX.current = {...FIX.current, ...SNAP4, mode: "instant"}; FIX.generated_at = ago(1); FIX.workflows = [FIX.current]; FIX.limits = {max_active: 3, active: 1, upload_budget: 6};
    await p.addInitScript(() => localStorage.setItem("shorts_gh_token", "t"));
    await p.route("https://api.github.com/**", r => { const q = r.request(), u = q.url();
      if (q.method() === "OPTIONS") return r.fulfill({status: 204, headers: cors});
      if (q.method() === "POST") { posts++; return dispatchStatus === 0 ? r.abort() : r.fulfill({status: dispatchStatus, json: {}, headers: cors}); }
      if (u.includes("/issues/59/comments")) return r.fulfill({json: [PICK, BUILD, READY], headers: cors});
      return r.fulfill({json: u.includes("/issues") ? [] : {workflow_runs: []}, headers: cors}); });
    await p.route("https://www.youtube.com/**", r => r.abort());
    await p.goto(url); await p.waitForTimeout(1800);
    const go = async () => { await p.evaluate(f => { window[f](); }, sc.fn); await p.waitForTimeout(500); if (await p.locator("#mok").count()) await p.click("#mok"); await p.waitForTimeout(900); };
    await go(); await p.waitForTimeout(9500);   // the toast is gone by now, the status must remain
    const txt = await p.textContent("#startstat"), toastGone = await p.evaluate(() => getComputedStyle(document.getElementById("toast")).display === "none");
    await p.reload(); await p.waitForTimeout(1800); const afterReload = await p.textContent("#startstat");
    dispatchStatus = 204; await go(); const cleared = (await p.textContent("#startstat")).trim() === "";
    const ok = sc.want.test(txt) && toastGone && sc.want.test(afterReload) && cleared && posts >= 2;
    console.log(ok ? "OK  " : "FAIL", sc.name, JSON.stringify({txt: txt.slice(0, 90), toastGone, kept: sc.want.test(afterReload), cleared, posts})); if (!ok) bad++;
    await p.close();
  }
  srv.close(); await b.close(); process.exit(bad ? 1 : 0);
})();
