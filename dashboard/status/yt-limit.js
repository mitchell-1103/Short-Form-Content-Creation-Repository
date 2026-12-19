// YouTube's daily upload limit, the same chip and the same greyed buttons on every dashboard that uploads to YouTube
// (Mitch, 2026-12-19). This file is identical in both repos (stock Shorts and AI-voice affiliate); keep it that way.
// Both channels sign in through one Google Cloud project, so they share ONE quota: 10,000 units a day, 1,600 per
// upload, about 6 uploads. It resets at midnight Pacific (3 AM Toronto). Each repo's status.json carries its own
// uploads today ("youtube_limit", pipeline/youtube_limit.py); this file adds the other repo's from its public status.json
// (the address is youtube_limit.shared_with, from the repo's settings).
(function () {
  let own = null, sister = null, sisterAt = 0;

  // midnight Pacific of the day `now` is in, as a Date (works across daylight saving)
  function dayStart(now) {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", {timeZone: "America/Los_Angeles", hourCycle: "h23",
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit"})
      .formatToParts(now).map(x => [x.type, x.value]));
    const wall = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour % 24, +p.minute, +p.second);
    const offset = Math.round((wall - now.getTime()) / 60000) * 60000;
    return new Date(Date.UTC(+p.year, +p.month - 1, +p.day) - offset);
  }
  const resetsAt = now => dayStart(new Date(dayStart(now).getTime() + 26 * 3600e3));
  const todayCount = (part, start) => (part && part.uploads || []).filter(t => new Date(t) >= start).length;
  const isToday = (t, start) => !!t && new Date(t) >= start;
  const fmtReset = d => d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}).replace(":00", "");

  async function load(ownPart) {
    own = ownPart || null;
    if (Date.now() - sisterAt < 60e3) return;   // the other channel's count: once a minute is plenty
    sisterAt = Date.now();
    const s = own && own.shared_with;   // {name, status_url}; null = this channel has its own Google project
    if (!s || !s.status_url) { sister = null; return; }
    try {
      const r = await fetch(s.status_url + "?t=" + Date.now(), {cache: "no-store"});   // GitHub Pages allows any origin
      const j = r.ok ? await r.json() : null;
      sister = j && j.youtube_limit ? {...j.youtube_limit, name: j.youtube_limit.name || s.name} : null;
    } catch (e) { sister = null; }
  }

  // Mirrors pipeline/youtube_limit.combine. null until status.json has the part (older build).
  function state(now = new Date()) {
    if (!own) return null;
    const start = dayStart(now), budget = +own.budget || 6, here = todayCount(own, start), there = todayCount(sister, start);
    const used = here + there, pending = (own.pending || []).length, reset = resetsAt(now), at = fmtReset(reset);
    const quota = isToday(own.quota_hit_at, start) || isToday(sister && sister.quota_hit_at, start);
    const channel = isToday(own.channel_hit_at, start);
    const hard = quota || channel, full = hard || used + pending >= budget, left = Math.max(0, budget - used - pending);
    const split = there ? ` (${here} here, ${there} on the ${sister.name || "other channel"})` : "";
    const why = quota ? `YouTube said today's upload limit is used up. Nothing can upload until ${at}.`
      : channel ? `YouTube said this channel hit its daily upload limit. Try again after ${at}.`
      : full ? `${used} of ${budget} uploads used today${split}${pending ? `, plus ${pending} on the way` : ""}. Uploads turn back on at ${at}.`
      : `${used} of ${budget} uploads used today${split}${pending ? `, ${pending} on the way` : ""}. Resets at ${at}.`;
    return {used, here, there, budget, pending, left, full, hard, quota, channel, reset, at, why, sisterSeen: !!sister,
            short: full ? `YouTube upload limit reached. Back at ${at}` : ""};
  }

  // Why an upload button must stay grey right now, or "" when it may be used.
  // uploads: the actions that end in a new YouTube upload. talks: actions that only talk to YouTube (an approve that
  // sets a publish time): off only when YouTube itself said the quota is gone.
  function blocked(action, uploads, talks) {
    const s = state();
    if (!s) return "";
    if ((uploads || []).includes(action) && s.full) return s.short;
    if ((talks || []).includes(action) && s.quota) return s.short;
    return "";
  }

  function chip() {
    const s = state();
    if (!s) return "";
    const cls = s.full ? "bad" : s.left <= 1 ? "warn" : "ok";
    const word = s.full ? `Upload limit hit · back ${s.at}` : `YouTube uploads ${s.used + s.pending}/${s.budget}`;
    return `<span class="ytl ${cls}" title="${s.why.replace(/"/g, "&quot;")}${s.sisterSeen ? "" : " (the other channel's count could not be read)"}">${word}</span>`;
  }

  window.YTL = {load, state, blocked, chip, dayStart, resetsAt};
})();
