# A model went red. What now?

Written for the person running the app, not for a programmer. Work down it in order; most failures
are answered by the first two steps.

---

## 1. Read what the site actually said

**Hover the red card.** The full error appears in a dark bubble — not the shortened version on the
card itself, the whole thing the site returned. That sentence decides everything below.

A card that is **tan rather than red** is a different thing: the job finished and produced nothing.
That is the site's to explain, not ours, and it is worth passing on.

---

## 2. Decide whose problem it is

This is the only judgement call, and the wording usually settles it.

**It is the site's** if the message describes something about the model or the service:

- "This model is temporarily unavailable"
- "Your plan does not include…"
- "The service is temporarily unavailable"
- anything naming a subscription tier, a quota, or a capability the model does not have
- the job succeeded but produced no output at all (the tan card)

**It is ours** if the message describes something about what we sent:

- "Unsupported file type. Supported formats: …"
- "We couldn't detect your complete upper body"
- "Your audio needs to be at least 3 seconds long"
- "Cannot be combined with …"
- anything naming a field, a file, or a value

The app tries to repair its own mistakes automatically — a wrong format, a too-short clip, an
option that does not exist on that model — and retries. If one of those reached you anyway, the
repair did not cover that case, and that is worth telling me.

**A message naming a content type is always ours**, and it is worth knowing why. On 19 August
FFMpeg API (Compose) — an opaque failure for months — was fixed entirely from what the site
kept telling us, once anyone read it in order:

| what the site said | what it meant |
|---|---|
| "every required field is filled" *and* "a required field is empty", in the same run | our own diagnostic could not describe a nested form and said nothing; the click loop was right |
| "the form still wants: Timestamp" | a row added after our fill ran, so nobody filled it |
| 'Validation failed for field "Tracks", item No.: 1' | the audio track had been handed a picture |
| "Invalid content type: application/octet-stream. Expected: image/" | and the video track had been handed a video — a Compose track is composed FROM STILL IMAGES, so its Type names the output stream, not the input file |

Four rejections, four different bugs, all ours, none of them the site's. It generates now. If a
model has been failing for a long time with a vague message, the useful question is usually not
"what is wrong with the site" but "what is the last specific thing it said".

**"Something went wrong", with nothing else**, is now treated as a real failure and uses up one of
the model's three attempts. It used to retry for the whole run. If you see a model fail three times
with only that message, the site is refusing it and will not say why — that is one for the team.

---

## 3. What to send the web team

Everything they need is on the card and in the run log. A useful report is four lines:

```text
Model:       Bytedance - Seedance v2 (Edit)
Environment: Development
When:        13 Aug, 10:42
Error:       <the full text from the hover bubble>
```

Add the link if the card has one — clicking a finished card opens that generation on the site, and
the team can see the job itself.

If it failed more than once, say so. Three attempts with the same message is a much stronger signal
than one, and the app has already established that it is not a blip.

### Ones already established as the site's, on dev, 19 August 2026

**A removed favourite comes back (dev build `dev-ssm_v3.15.6`, 20 August 2026).** Unstar a model and the star goes out; the favourite is still there afterwards. Confirmed on the site by the owner, who had seen it behaving correctly earlier the same morning — so treat it as a regression in that build rather than as long-standing. What was measured while chasing it, all of which belongs in a report: a full pass of the picker straight after unstarring showed ZERO lit stars, and a fresh page load showed the same star lit again; `/api/account/models` never changed throughout, still nine records with their original February and July `favoritedAt` timestamps including models just unstarred, so that endpoint is a historical record and must not be read as the current list; and it is NOT caching on our side, which was the first suspicion and was ruled out explicitly — same build string before and after, zero service workers, zero cache buckets, HTTP cache cleared, hard reload with a cache-buster, one star still lit. The app is right to keep reporting those favourites: it reads a freshly loaded page and reports what the site serves.

Each was checked against the site's OWN record through `/api/account/generations`, not just the
card — so what is written here is the site's account of its own job, and the "attempts" column
counts what the site logged rather than what we saw.

| Model | The site's own words | What the record shows |
|---|---|---|
| **Bria v3.2** | `Access denied. Please check your account details and try again.` | 11 of the last 12 failed, every one **instantly** (under 6 seconds). Nothing was attempted and refused — it was refused before it started. This reads as a permission or entitlement on the account rather than anything about the request. |
| **Bria - Fibo BBQ (Preview)** | `We're encountering a technical hiccup. Please try again shortly.` | 12 of the last 12 failed, each after about 6 seconds. Not intermittent — it has not produced anything. |
| **Qwen Image v3** | `We're having trouble processing your request.` | Queued and started in the same second, then **sixteen minutes** before failing. Every attempt looks identical. Sixteen minutes to fail is worth their attention on its own: nothing here can wait that long, so the app gives up and reports it unverified. |
| **LTX 2 (Fast)** | `We're experiencing a temporary technical issue.` | Fails on settings the site itself accepts — 8 seconds at 1080p is inside every published limit and still fails. Note that SOME of its failures were ours and are now fixed: over 10 seconds it needs 25 FPS and 1080p, which the app now sets. What remains is the transient. |

**Three Kling effects work on v1.6 and not on v1 or v1.5 (20 August 2026).** `Kling Video v1 [Standard] Effects` and `Kling Video v1.5 [Pro] Effects` each failed all three attempts with *"The feature you're trying to use isn't supported yet. Please refer to our help documentation for a list of supported features and how to use them."* — a message that names no feature. All four Effects models publish the SAME eight options in `effect_scene` (hug, kiss, heart_gesture, squish, expansion, fuzzyfuzzy, bloombloom, dizzydizzy), and `Kling Video v1.6 [Pro] Effects` and `v1.6 [Standard] Effects` both succeeded in the same run. The owner then established by hand which three are refused: **kiss, hug and heart_gesture**. So the dropdown on v1 and v1.5 offers effects those two backends do not implement — the form is ahead of the model. The app deliberately does NOT learn to avoid them; a failure the team can see is the point. From this run onward a rejection of this shape carries the setting we chose, so the report says which effect rather than "a feature".

A useful thing to say alongside these: the app retried each of them to its ceiling. Bria v3.2 and
Fibo BBQ have produced nothing at all on dev, which is a different claim from "it sometimes fails".

---

## 4. If you think it generated twice

Real credits, so it is worth being sure. Open the submissions ledger:

```text
%LOCALAPPDATA%\OTOY Automation\logs\submissions.jsonl
```

Search for `DOUBLE`. Every press of Create is written there *before* it happens, with which part
of the app pressed it and how long since the last one — so if two jobs really were created for one
model, there is a line naming both job ids and the gap between them. **A `DOUBLE` line is proof something was submitted twice. The absence of one is NOT proof it
was not.** Each model-and-submission pair reports at most once, on purpose, so a run that
doubles the same model repeatedly leaves a single line rather than one per occurrence — and
the detector matches on the site's name for the model, which up to four catalogue entries can
share. Treat it as a fast yes, never as a no. When you need a no, count the job ids for that
model in the ledger.

Two things look like a double and are not:

- **Several pictures from one generation.** Some models return three or four images per prompt and
  the site files each as its own record. They share one job id — one job, one charge.
- **Edit Verification.** When it is on, every model that succeeded is deliberately run a second
  time through its Edit form. Those are marked `"phase": "edit"` in the ledger and reported
  separately in Slack.

The ledger is append-only and survives upgrades and uninstalls, so it is still readable days later.

---

## 5. Watching what actually happened

**A failed run keeps its video.** The browser records itself for the whole run, and the recording is
kept when a model fails and deleted when everything succeeds — so if something went wrong there is a
film of it. It is the fastest way to settle "was that us or the site", because you can watch the
form being filled.

```text
%LOCALAPPDATA%\Programs\OTOY Automation\test-results\videos
```

Ten are kept, and the trim happens when a run STARTS rather than when one ends — deliberately,
so a crash leaves its film behind. Two consequences: right after a run you may see more than
ten, and the one you want disappears at the beginning of the next run, not the end of this
one. Copy it out before starting anything else.

Note the `Programs\` in that path. Two different folders have almost the same name and it matters
which one you open — see the note at the end of section 6.

---

## 6. Making a model try again

A model that keeps failing is **not** skipped — every model is attempted every run on purpose,
so the web team keeps hearing about it. To clear what the app has learned about it, open the
learned-knowledge file, find the model's entry, and delete it:

```text
%LOCALAPPDATA%\Programs\OTOY Automation\model_hints.json
```

**There is one of these per environment, and they are separate files.** Editing the wrong one looks
like it worked and changes nothing, because the run never reads it:

| Environment | File |
|---|---|
| Dev | `model_hints.json` |
| Beta-Prod | `model_hints_betaprod.json` |
| Prod | `model_hints_prod.json` |

All three sit in that same folder. If you are running from the repo instead of an install, they sit
in the repo folder — the app keeps its learned knowledge beside itself either way.

### The two folders that are nearly the same name

This trips people up, so it is worth being precise. The app has data in two places:

| Folder | What is in it |
|---|---|
| `%LOCALAPPDATA%\Programs\OTOY Automation\` | The app itself, and everything it learns: the hints files above, the run videos, the model catalogue |
| `%LOCALAPPDATA%\OTOY Automation\` | Your saved login, the submissions ledger from section 4, and a `logs\` folder — which is where the console output goes, one pair of files per launch, 35 of them here today. It is not a two-file folder, and `logs\` is often the thing you actually want |

The second one exists precisely because uninstalling wipes the first, and a login you had to retype
after every upgrade was worse than the disk space. If you open a folder and the file you want is not
there, you are almost certainly in the other one.

The hints file holds anything the app has learned about that model — accepted file formats, a longer
timeout, a value the site rejected. Deleting the entry forgets all of it, which is what you want
when the site has changed and the old knowledge is now wrong.
