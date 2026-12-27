---
name: publish-video
description: Turn a raw local video (screen recording or otherwise) into a published YouTube upload on one of ReelManch's configured channels - redaction, narration, captions, thumbnail, scheduling, all in one pass. Use when the user gives a video path and a channel and wants it edited and uploaded.
---

# Publish a raw video to a ReelManch channel

**Only ask the user for two things: the video file path and the channel
key** (from `channels.yaml` - `reelmanch channels` lists them). Do not
ask anything else along the way - every other decision below has an
explicit default. Make the call yourself using the rules in each step,
and report what you decided (voice used, schedule chosen, distinct
title, etc.) in the final summary instead of stopping mid-run to ask.
The only exception is something no rule below covers and that would be
genuinely reckless to guess (e.g. the source file doesn't look like it
belongs on the named channel at all) - even then, prefer flagging it in
the final summary over interrupting, unless it's the kind of mistake
that's expensive to undo (a live channel, a real upload).

Every step below was learned the hard way on a real upload - each has a
one-line "why" pointing at the mistake it prevents. Don't skip the
verification steps to save time; they're what catches real bugs.

## 0. Output location

All generated files (redacted video, narration audio, captioned video,
thumbnail) go in a `Youtube/` subfolder next to the source video - create
it if it doesn't exist, reuse it if it does. Never scatter outputs into
the source folder itself or a temp dir.

## 1. Probe and actually watch the video

```
ffprobe -show_entries format=duration -of default=nw=1:nk=1 <file>   # duration - use format=duration, not
                                                                       # stream=duration (unreliable with an
                                                                       # attached-picture stream)
ffmpeg -i <file> -af volumedetect -f null -                          # mean/max volume - near -90dB means
                                                                       # effectively silent, needs narration
```

Decode the whole clip sequentially at low fps for frame review, not
repeated `-ss <t> -i` seeks - **single seeks are unreliable on screen
recordings** (proven: two seeks at the "same" timestamp landed on
genuinely different content, off by several real seconds):

```
ffmpeg -i <file> -vf fps=2 frame_%04d.png
```

Read enough frames to understand what's actually being shown before
deciding anything else - the narration, trim points, and redaction all
depend on it.

## 2. Redact PII (email, phone, OTP - not names)

Always scan for this proactively, don't wait to be told. The policy and
its gotchas, in short:

- Covers: email addresses, phone numbers, OTP/verification codes,
  physical addresses, payment details, API keys/tokens. NOT real names.
- Use `reelmanch.edit.redact.redact_regions()` (solid boxes, not blur -
  blur strength for small text is inconsistent).
- A value typed into an input field is a separate leak from the same
  value once sent as a message - check both.
- For a UI element whose position changes once (e.g. a panel that
  scrolls), use one box sized to the union of every position it can
  occupy, active from first appearance to the end - don't try to split
  into exactly-timed segments for a scroll transition you can't pin down
  precisely.
- After redacting, re-extract frames from the OUTPUT at every timestamp
  where PII was found (plus the very start of the video) and confirm
  nothing leaks and nothing shows an unwanted stray box. This step is not
  optional - it caught two real bugs (a timing-transition leak and an
  input-field leak) that looked fine on paper.

## 3. Trim

Cut dead air, mistakes, or false starts if any. A tight recording with no
such issues needs no trim - don't invent cuts that aren't needed.

## 4. Narration (if the video is silent or near-silent)

Write a short script describing what's being shown - the product/feature
being demoed, and call out anything genuinely noteworthy (a real safety
feature, an interesting design choice), not just a dry blow-by-blow.

Generate the voiceover with `edge-tts` (free, no API key -
`pip install edge-tts`, then `edge-tts --voice <voice> --text "..." --write-media out.mp3`).
Default to a confident, professional voice for tech/product content (e.g.
`en-US-AndrewNeural`) - don't ask, just use it and mention the voice
choice in the final summary. Only use an ElevenLabs key instead of the
default if one is already configured/exported in the environment.

Mux the narration onto the (redacted, trimmed) video, replacing the
original near-silent track.

## 5. Captions

Build an SRT synced to the narration script's own timing (you wrote it,
so you know the timing - don't re-transcribe with ASR unless the audio
wasn't script-authored). Burn in with `reelmanch.edit.clips.burn_in_captions()`.
Check a rendered frame for caption position/overlap before finalizing -
margin values that work for one channel's footage don't necessarily carry
over to another's (different baked-in on-screen elements can sit at
different heights), **and don't assume a font_size that worked for a
1080x1920 Short works for a horizontal screen recording** - a value like
32 that's reasonable for a vertical Short rendered ~4x too large on a
1902x948 capture; check a real frame and adjust, don't just reuse a prior
channel's number. Default to the bottom-most safe strip of the frame
(roughly the last 2-3% of frame height for `margin_v`, small font sized
to that channel's actual resolution) rather than a margin chosen to dodge
an on-screen widget - explicit placement wins over overlap-avoidance by
default. If genuine overlap with something important is unavoidable at
that position, nudge the minimum amount needed to clear it and say so in
the final summary rather than asking mid-run.

## 6. Thumbnail

If the channel folder already has a thumbnail template (check the
channel's source folder, e.g. `*-thumbnail-template.png`), use it as a
base. Otherwise extract a real, representative frame from the video and
overlay short bold text, same technique as `edit/thumbnail.py`.

## 7. Scheduling

Look up the channel's actual last upload (or last scheduled item) via the
YouTube API (`playlistItems().list` on the uploads playlist, checking
`publishAt`/`publishedAt`) rather than guessing or hardcoding a date.
Schedule the new upload for the next reasonable slot after that - "next
day" is a fine default absent any other pattern, but if the channel has
an established cadence (e.g. 3/day, every Tuesday), continue it instead.

## 8. Metadata standards (title, description, tags)

YouTube validates these more strictly than you'd expect, and rejects with
a *generic* `invalidTitle`/`invalidDescription` error that gives no hint
which part is the problem:

- **Never use a literal `->` (ASCII arrow) anywhere in a title or
  description** - confirmed to fail upload outright, even in an
  otherwise-fine description. Use commas, "then", or a real Unicode arrow
  (`→`) instead.
- Avoid `@word` unless it's a real channel handle you mean to mention -
  YouTube parses `@` as a handle reference.
- Title ≤100 characters, description ≤5000 characters.
- Keep hashtags to a handful (a handful means under ~15 total across
  title+description) - more than that risks the same generic rejection.
- If a title/description upload is rejected and the cause isn't obvious,
  **bisect against a disposable throwaway video's own metadata via
  `videos().update()`** rather than guessing blindly or re-uploading the
  real file repeatedly - takes seconds per attempt instead of a full
  upload, and pins the exact substring at fault. Delete the throwaway
  video with `delete_video()` once done.
- Thumbnail: 1280x720 (16:9), under 2MB, JPEG/PNG/GIF/BMP.
- **Language of title/description/playlist text**: match whatever the
  channel's other recent videos/playlists already do - if they're
  bilingual (e.g. English + Hindi in Devanagari script, not
  romanized/Hinglish, since that's what actually matches native-language
  search queries), write the new one bilingual too; if they're
  English-only, stay English-only. Don't ask - check 1-2 recent items on
  the channel and follow the pattern. `default_language`/
  `default_audio_language` metadata still only reflects the video's
  actual spoken audio language (a single value), never both - bilingual
  applies to description text only.

## 9. Upload

Use `upload_video()` with:
- `publish_at` always set (never a direct/immediate public upload)
- Compliance fields set honestly for the actual content: a screen
  recording of a real product/site is not synthetic media just because
  the product itself is AI-powered - `contains_synthetic_media` is about
  whether the *video* is realistic-AI-altered footage, not whether the
  subject matter involves AI
- `default_language`/`default_audio_language` matching the narration's
  actual language
- The channel's playlist, if it has one for this kind of content -
  including one for a *previous* video on the same subject; check for it
  before assuming there isn't one
- Whatever credential profile is configured (multi-credential fallback is
  automatic if the channel has one - see `channels.example.yaml`)

Also check the channel's other recent uploads for anything covering
near-identical subject matter (same product/feature) - if one exists,
title the new upload distinctly enough that they don't read as
duplicates, then say so in the final summary (don't stop to ask first -
picking a distinct title is a safe, reversible-by-editing call).

**Before uploading, verify the credential actually authenticates as the
channel you think it does** - a `channels.yaml` key's `display_name` and
token can silently disagree (a real incident: one channel key's
credential actually authenticated as a different channel, so an upload
meant for the first landed live on the second). One cheap check
catches this before it reaches a live channel:

```python
yt.channels().list(part="snippet", mine=True).execute()["items"][0]["snippet"]["title"]
```

Compare the returned title against the channel key's `display_name`. Do
this whenever a channel hasn't been touched recently or `channels.yaml`
just changed - not on every single routine upload once verified.

After uploading, verify the real state via the API (privacyStatus,
publishAt, thumbnail, captions) rather than trusting the script's exit
code alone - see `bg-task-verify-completion` and
`youtube-api-daily-quota-limit` memories for why that's repeatedly bitten
this project.

## Don't overthink it

Get redaction/positioning verifiably correct (step 2's checks are cheap
and catch real bugs), but don't keep iterating past that on cosmetic
choices (exact narration wording, thumbnail styling) the user hasn't
flagged - ship it and let them react to the real, uploaded/rendered
result rather than polishing blind.
