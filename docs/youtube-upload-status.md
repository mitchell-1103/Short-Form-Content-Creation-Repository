# YouTube upload limit status (reusable, 2026-12-19)

Every dashboard that uploads to YouTube should show how many uploads are left today. Mitch's rule: say it universally, always visible, and show the exact refusal reason when something is refused.

## Why
YouTube's API quota is **10,000 units a day per Google Cloud project**; an upload costs **1,600** (about 6 a day). It **resets at midnight Pacific (3 AM New York)**, not on a rolling 24 hours. Quota is shared by everything that uses the same Google Cloud project (OAuth client); a dashboard for another channel can only be counted correctly if it uses a different project or logs every upload itself.

## The data (status.json `limits.uploads`)
Built by `pipeline/upload_status.py` from `jobs/*.json` `outputs.youtube_uploads` (publish.py appends a time for every upload):

```json
{"used": 3, "budget": 6, "remaining": 3, "blocked": false,
 "resets_at": "2026-12-20T08:00:00Z", "resets_text": "3:00 AM New York",
 "text": "YouTube uploads today: 3 of 6, resets 3:00 AM New York"}
```
`budget` comes from `templates/automation.json` `daily_upload_budget` (raise it only after the YouTube API audit raises the quota).

## Copy-paste snippet for another dashboard (plain JS, no dependencies)
```html
<span id="upchip" class="chip">YouTube uploads …</span>
<div id="upbar" style="display:none"></div>
<script>
function renderUploads(u) {            // u = status.limits.uploads
  if (!u) return;
  upchip.textContent = `YouTube uploads today: ${u.used} of ${u.budget}`;
  upchip.title = `Resets ${u.resets_text}. ${u.remaining} left.`;
  upchip.style.background = u.blocked ? "#5b1d1d" : u.remaining <= 1 ? "#4a3a12" : "";
  upbar.style.display = u.blocked ? "" : "none";
  upbar.textContent = u.blocked ? `YouTube upload limit reached (${u.used} of ${u.budget}). Uploading actions are refused until ${u.resets_text}.` : "";
}
</script>
```
For a repo without `pipeline/upload_status.py`, copy that file (stdlib only) and call `upload_status.status(list_of_job_dicts, budget)`.

## Refusals are never silent
`pipeline/issuebot.py` `budget_refusal` answers a refused Pick/Retry/Restart with the reason and the reset time; the dashboard card shows it ("Your last request was refused, nothing changed: ...").
