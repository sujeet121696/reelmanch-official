# ReelManch - UI/UX Direction

> How the local web UI (`web/`) should look and behave.
> This file covers the UI only. Architecture and backend rules live in `CLAUDE.md`.

## Contents

1. [Principles](#1-principles)
2. [Layout](#2-layout)
3. [Visual tokens](#3-visual-tokens)
4. [Components](#4-components)
5. [Interaction patterns](#5-interaction-patterns)
6. [Copy](#6-copy)
7. [Code conventions](#7-code-conventions)

---

## 1. Principles

| Principle | What it means in practice |
|---|---|
| **A local tool, not a product** | One user on one machine (`127.0.0.1:8787`). Aim for plain and dense. No auth screens, onboarding, or illustrations. |
| **Mirror the CLI** | Every screen is a form over existing backend endpoints. Anything the UI does, `reelmanch <command>` can also do. The one exception is managing channels: without the UI, edit `channels.yaml`. Text on a screen is still written for someone who never opens a terminal. |
| **A human approves everything public** | AI drafts fill an editable textarea and are posted only on an explicit click. Never add auto-post or bulk-approve. |
| **Safe defaults stay visible** | Upload privacy defaults to `private` in the UI too. Never pre-select `public`. |
| **Local paths for editing** | Edit takes full file paths on this machine (e.g. `D:\videos\clip.mp4`). Only Upload sends file bytes. |
| **Nothing extra** | One way to do each thing. Before adding a control, check that no other one already does it; no decoration that repeats a number or a label. |

---

## 2. Layout

- **Shell:** a sidebar (236px) and a centered content column of at most 1120px. The sidebar holds
  the logo (a link to the home page, `/`, which shows Upload), the channel picker, the screens and
  the theme switch.
- **Navigation:** the `TABS` map in `App.jsx`, in the order of the work and under a title per
  `group`: Create (Edit, Upload), Manage (Queue, Videos), Audience (Comments, Analytics), Setup
  (Admin, Help). A new screen gets one entry there and one icon in `icons.jsx`. There is no router
  library: the open screen is the path (`/queue`), read with `usePath()` from `router.js`, and
  links are plain `<a href="/queue">`. The server answers every screen's path with the app
  (`WebApp` in `api/main.py`), so reload, Back and bookmarks work. Old `#/queue` links still do.
- **Screens stay mounted once opened**, so switching never loses a form, a draft or a running
  job. A `perChannel` screen gets one instance per channel (see section 5). A screen that plays
  media uses its `active` prop to stop when hidden.
- **Inside a screen:** `PageHeader` with the buttons for the whole screen at the end of its row,
  then `.panel` blocks. `.split` puts a side column next to the main one (upload summary, comment
  video picker, edit operations).
- **The last step stays in view.** Work that is only in the app so far has an `ActionBar` at the
  bottom of the window that says so and holds the next button: on Videos, Review and save, then
  Save to YouTube. Upload's button is in its summary, which stays in view beside the form.
- **Widths:** below 1000px side columns stack. Below 720px the sidebar becomes a top bar, and the
  bottom bar has four screens and More, which opens the rest (`more` in `TABS`). No horizontal
  scroll down to 375px.

---

## 3. Visual tokens

All tokens are defined in `web/src/index.css` under `:root`.

### Colors

| Token | Light | Dark | Used for |
|---|---|---|---|
| `--bg` | `#f4f5f8` | `#0c111d` | Page background |
| `--surface` | `#ffffff` | `#161d2d` | Panels, inputs |
| `--sunken` | `#f6f7fa` | `#101625` | Drop areas, hover, today in the week view |
| `--border` | `#dbdfe8` | `#2b3448` | Panel borders and dividers (decoration only) |
| `--control` | `#808899` | `#6d7892` | Borders of inputs and secondary buttons |
| `--text` | `#141b2d` | `#e9edf6` | Body text |
| `--text-muted` | `#586074` | `#a3adc2` | Hints, secondary text |
| `--accent` | `#2a64dc` | `#7aa7ff` | Primary buttons, links, selected controls |
| `--accent-hover` | `#1f51ba` | `#9dbdff` | Primary button hover |
| `--on-accent` | `#ffffff` | `#0b1220` | Text on `--accent` |
| `--selected` | `#e6edfd` | `#22315a` | Background of a selected item, count badges |
| `--danger` / `--danger-bg` | `#b8322a` / `#fcebe9` | `#ff9a91` / `#3a1c20` | Errors, failed posts |
| `--success` / `--success-bg` | `#14703b` / `#e4f4ea` | `#6bd69f` / `#14322a` | Finished work, published posts |
| `--warning` / `--warning-bg` | `#865300` / `#fdf1d8` | `#f2c063` / `#372a14` | Needs a look, public visibility |
| `--ink` | `#141b2d` | `#263a6b` | The action bar, empty video frames; text on it is `--on-ink` and `--on-ink-muted` |
| `--chevron` | `#586074` SVG | `#a3adc2` SVG | Inline dropdown arrow for `<select>` (`appearance: none`, `::picker-icon { display: none }`, single-line height) |

Contrast, checked with the WCAG formula (2026-12-25): every text pair above is at least 4.5:1
in both themes (lowest: `--accent` on `--selected`, 4.53:1, light), and `--control` borders are
at least 3:1 on `--bg` and `--surface`.

### Type and shape

| Element | Value |
|---|---|
| Font | System stack (`-apple-system, "Segoe UI", Roboto, sans-serif`) |
| Screen title / panel title | 26px / 16px |
| Body / inputs / buttons | 14px (inputs 16px on phones, or iOS zooms in) |
| Labels, hints, pills | 13px |
| File paths, commands | `--mono` |
| Panel radius | `--radius` (12px) |
| Input and button radius | `--radius-control` (8px) |

### Name

People see the name **ReelManch**. It is set once, as `name` in
`web/public/manifest.webmanifest`: `vite.config.js` passes it to `index.html` and to
`src/brand.js` (`APP_NAME`). Never type it out in a screen.

### Logo and icons

The logo is a play button (upload) next to rising bars (analytics), in white on `#2f6fed`.
`web/public/favicon.svg` is the only source file; every other icon is generated from it.

| File | Size | Used by |
|---|---|---|
| `favicon.svg` | vector | Modern browsers' tab icon, sidebar logo in `App.jsx` |
| `favicon.ico` | 16 / 32 / 48 | Older browsers |
| `favicon-32.png` | 32x32 | PNG fallback, including older Safari |
| `apple-touch-icon.png` | 180x180, square, opaque | iPhone "Add to Home Screen" (iOS rounds the corners itself) |
| `icon-192.png` / `icon-512.png` | 192 / 512 | Web app manifest |
| `icon-maskable-512.png` | 512, artwork in the center 80% | Android adaptive icon |
| `manifest.webmanifest` | - | Install as an app |

If the logo changes, edit `favicon.svg` and regenerate the PNG and ICO
files from it. Keep the square and maskable versions full-bleed, with no
transparent corners.

### Rules

- The browser draws a dropdown's open list, so it only looks right where `option` sets both a
  background and a text color. Look at it in a real browser window: headless screenshots leave open
  lists out.
- Three themes from the sidebar switch (`ThemeSwitch.jsx`): **System** (follows the OS,
  default), **Light**, **Dark**. The choice is kept in `localStorage` (`creator-ops-theme`)
  and applied by an inline script in `index.html` before the first paint, so there is no
  flash. Light/Dark set `<html data-theme>`; System removes it.
- Add new colors as tokens in `:root` AND in both dark blocks, never as inline hex in JSX.
- Motion is limited to the upload progress bar and dot, the turning refresh icon and the slow
  pulse of skeletons, and is off under
  `prefers-reduced-motion`.

---

## 4. Components

Reuse these before inventing new ones. React pieces are in `web/src/ui.jsx`, icons in
`web/src/icons.jsx`, classes in `index.css`.

| Piece | Purpose |
|---|---|
| `PageHeader` | Screen title, what the screen does behind an info icon, and at the end of the row the buttons for the whole screen (`actions`) |
| `ActionBar` | The next step for work that isn't on YouTube yet, always in view at the bottom |
| `IconButton` | A button or outside link that is only an icon; its name shows on hover and keyboard focus |
| `Info` (`web/src/Info.jsx`) | The info icon and its text; `.with-info` lines it up after a heading or button |
| `LazyRows` | A list that can get long. It draws 50 rows and adds more as the end comes near. Filters, counts and bulk actions always work on the whole list |
| `RowHead` | Head of a row that opens: a click anywhere on it opens or closes it, except on its own controls. It doesn't close a form with something typed in it; the close button does |
| `Choice` | A checkbox with its explanation behind an info icon |
| `Field` (`web/src/Field.jsx`) | One input, select or textarea with its label on the box's top border, an info icon inside the box, and an optional counter under it |
| `Segmented` | Two to four exclusive choices (real radio inputs) |
| `Notice` | Error, success or warning, announced to screen readers |
| `ErrorBoundary` | Around every screen in `App.jsx`: a crash shows a `Notice` there and the other screens keep working |
| `Empty` | What a screen shows before it has results, and what to do next |
| `Filters` | Search and select filters above a list, with counts, what is left and Clear filters; used by Videos and Queue. Filter only by facts the app has |
| `Skeleton.jsx` | Grey shapes where data is still being read, one skeleton per list or form; see "Loading" in section 5 |
| `Progress` | Work that goes one by one: how far it is, a bar and Stop. Normal progress is not a warning |
| `CopyButton` | Copies a path or links and says so; an icon, or an icon and words |
| `videoFields.jsx` | Title, description, tags, category, language and paid-promotion fields, with YouTube's limits; used by Upload, Videos and the Queue editor |
| `Icon` | Stroke icon; always next to text or on a control with a name for screen readers |
| `.panel` | Container for one form or result block |
| `.split` + `.split-side` / `.split-main` | Two columns that stack when narrow |
| `button.primary` / `.secondary` / `.link` | The one main action / alternatives / inline actions |
| `.rows` | List of items in one panel (queue, channels) |
| `.tiles` + `.tile` | Choices with a line or two about each (platforms, Pages); real checkboxes or radios |
| `.pill`, `.count` | State of an item, number of items |
| `.stats` + `.stat` | Numeric summaries; `.lead` for the headline figures |

---

## 5. Interaction patterns

### Forms
- Every input, select and textarea goes in a `Field`, full width. The label sits on the
  box's top border, in a gap in the line, so it stays readable once something is typed. The box is a
  `fieldset` because only a `legend` leaves such a gap on any background; its `role` is `none`.
  Keep labels short enough for one line.
- Every `Field` has an `info` text behind its icon: what the field is for and what it accepts, in
  one to three short sentences. It opens on hover, click or Enter. Say only what the code does,
  and change it with the code.
- Use `hint` (always visible, under the box) only as a warning, such as a value that can't be
  changed later.

### Icons and explanations
- Common actions are an `IconButton`: edit, close, cancel, remove, refresh, copy, move, previous,
  next, skip, open on YouTube. One icon means one thing on every screen.
- Words stay on a button that uploads, publishes, posts, saves or signs in, on the confirm button
  of a removal, on the main button of a screen (an icon and a word:
  Add posts, Scan channel), and where no icon is widely known ("Resolve"). The screens in the
  sidebar keep their names.
- Where several rows have the same icon, give it a `name` that says which row, for screen readers.
- Text that explains goes behind an `Info` icon. Errors, warnings, states and results stay visible.

### Channel picker
- One picker in the sidebar sets the channel for every screen, and is remembered
  (`localStorage`, `creator-ops-channel`). It is on every screen, so the screens don't repeat it.
- Results belong to the channel they were loaded for. Queue, Comments and Analytics get one
  instance per channel, keyed in `App.jsx`: a reply can't go out as another channel, and an
  answer that arrives after a switch stays with its own channel. Never pass the picker's
  channel into an existing instance of these screens.

- Channels are listed in the order of `channels.yaml`, and the first one is the default until
  another is picked.

### Admin
- A new user can finish setup here without a terminal or an editor: add a channel, see where
  the Google client file goes, sign in.
- One line per channel: name, whether its sign-in works, Edit. A line shows a sign-in button only
  when that sign-in needs fixing. Everything else (settings, all sign-ins, order, remove) is
  under Edit. Sign-ins are called Main and Backup, whatever their labels in `channels.yaml`.
- Adds, edits, reorders and removes channels in `channels.yaml`. The key can't be changed,
  because posts and sign-ins belong to it, and the last channel can't be removed.
- "Sign in" opens Google's page and waits. The answer names the YouTube channel, and the user
  confirms it once (`channel_id`). Each sign-in shows whether it works: Admin asks Google
  every time it opens, because a saved file may have expired or been revoked. That costs no
  YouTube quota.
- The app never picks a Page for a channel by itself, except the one it already has, and says which other
  channel uses a Page. Sharing one stays possible.
- **Threads** (`ConnectThreads.jsx`) is a section of its own below it, because it has its own sign-in. Both
  use `Connection.jsx` for the state and Disconnect.
- **Facebook and Instagram** (`ConnectMeta.jsx`) is under Edit: three numbered steps, each shown once
  the one before is done. A secret or token is never shown again. The channel's line only mentions
  the connection when it needs fixing.

### Async actions
Every action moves through **idle -> running -> done / error**:

| State | Behavior |
|---|---|
| Running | Button is disabled, and its label becomes the gerund plus an ellipsis ("Posting…") |
| Error | `Notice` near the action, showing the backend's `detail` message; the form keeps its input |
| Done | `Notice` showing the concrete output (file path, posted text, video link) |

- When a request can be started again before it answers, only the last one counts.
- After an upload, never suggest a retry unless it is certain that no video was created: a
  failed thumbnail or playlist step comes back as success with a `warning`.

### Loading
- Where data of a known shape is being read, its skeleton (`Skeleton.jsx`) stands in its place:
  the lists of Queue, Videos, Comments and Admin, the figures in Analytics, the editor in Queue,
  Add posts, the frames in Edit, and every screen that needs a channel until the channels are known.
- A skeleton uses the markup and classes of the real thing, so nothing moves when that arrives.
  Change both together.
- Loading again keeps the old list in view and turns the refresh icon. A button that does something
  keeps its "Posting…" label and gets no skeleton. An error replaces the skeleton.
- The title's row has the same height on every screen, and the scrollbar's space is always kept.

### Help
- `pages/Help.jsx` shows one short topic at a time (`/help/<topic>`; `/help` is Getting started):
  what it is for, the steps, and what to know. It describes only what the app does today, so a
  change to a feature changes its topic in the same commit.
- Screens stay short and link to their topic instead of repeating it.

### Queue
- **Add posts** (`AddPosts.jsx`) lists the post folders in the channel's video folder that aren't
  queued. The user picks, sees the plan, and confirms it; the server refuses to upload anything
  but the plan that was confirmed. The upload runs on the server, so leaving the page is safe,
  and the screen re-reads the ledger until it is done.
- A post stuck in `uploading` or `needs_check` gets **Resolve**: link the video that is on the
  account, or say it isn't there. Facebook and Instagram can be asked first, with **Check now**. It is hidden while this server is uploading for the channel.
- Opening the screen reads the local ledger, which costs no YouTube quota. The Check button asks
  each connected platform. The screen always says which of the two it is showing.
- One row per post, with a line for each platform: its state, a note only when there is something to
  know, and its own actions. So a failure on one platform never hides that the others are fine. The
  row itself doesn't open on a click, because it wouldn't be clear for which platform.
- Actions: YouTube has **Edit** (`GET /api/videos/{channel}`; the AI label defaults to "Keep
  current" since YouTube never returns it on read), a waiting post **Change time** and **Remove**, a
  failed one **Try again**, one over a day late **Post now**.
- List view groups by what needs doing: needs attention, scheduled, published (the last 10, then
  "Show all"). A post is in the first group that one of its platforms belongs to.
- Week view shows the same posts by day, in the channel's timezone. It is read-only.

### Posting to several platforms
- YouTube, Facebook, Instagram, Threads is the order everywhere (`platforms.js`). No logos: names are clearer
  and need no permission.
- Threads is ticked and unticked together with Instagram where it has to be: its video comes from there.
- Upload only ticks YouTube by itself, because the others have no private option. The
  ticks go back to YouTube only after each upload. The summary says per platform who will see it.
- A platform that isn't connected stays visible, with a link to Admin. Reasons why a video doesn't
  fit show as soon as it is picked; the server checks the whole file again.
- Upload goes only to the chosen channel unless others are ticked under "Also post on". Those ticks and the
  collaborators belong to one channel and one video: another channel, or the next video, starts without them.
- Several videos in one Upload are several posts, not a carousel. A list on top shows for each what is still
  missing, and the form shows one of them at a time. What is said about a video (texts, AI notes and drafts,
  thumbnail, disclosures, collaborators, time) is kept per video and never copied to another; an empty field
  stays empty. A file name is never used as a title. Parts that count for all are marked "All N videos".
- They are sent one by one, after all of them are checked. Each has its own result, and the ones that
  weren't sent go back into the form. Losing the server stops the rest.
- A channel that gets its own post can't also be invited to the first one: it would show the video twice.
- Fields that only one platform uses are in a panel named after it, or name it in their label.
- Add posts shows its plan as a table, a column per platform; on phones each post is a list.

### Videos
- Lists every upload on the channel. Opening it asks YouTube (2 quota units per 50 videos).
- Every change, by hand, in bulk or by AI, becomes a draft in the page. **Review and save** is the only
  way to YouTube and shows old and new side by side. Changes made by the user start ticked; AI
  suggestions start unticked, and there is no "tick all", so each one is approved on its own.
- No numbered pages: people pick videos across the whole list. The list is lazy (`LazyRows`), and
  the bar for picked videos stays in view while it scrolls, except on phones.
- The bar for picked videos is the head of the list. **Copy links** copies their YouTube links, one
  per line. The other three actions open a form. All have an icon and a word,
  because a pencil and a clock alone don't say what happens to all of them; the open one is marked.
- **Suggest with AI** opens a panel for reference files. It says that they are used for every picked
  video; Edit takes files for one video. What the AI saw in an image stays visible until the review.
- Saving and suggesting go one video at a time, show how far they are and can be stopped. The list
  tags each video: Writing…, AI suggestion, or No suggestion with the reason.
  Actions that have to wait are hidden, not greyed out. What wasn't saved stays as a draft with its reason.
- **Thumbnail** (`ThumbnailPicker.jsx`) is at the top of Edit: an image, or a frame of the video file
  on this computer, taken in the browser because YouTube doesn't give apps the video. It is a draft
  like the rest, and is saved after the texts, so a refused image leaves only itself to retry.
- Bulk actions reach only picked videos that the filters show, and picks that are hidden are named.
- **Schedule** fills the channel's free posting times. A new publish time always asks for the AI
  label, because YouTube never returns it, and times are checked again just before saving.
- What a bulk edit does is worked out by the server (`/api/videos/preview`), the same as in the CLI.

### Remembered and suggested values
- Upload remembers category, playlist and languages per channel after an upload (`localStorage`,
  `creator-ops-upload-details`). Never title, privacy or disclosures: those are decided per video.
- The language AI writes in is remembered for the whole app (`reelmanch-ai-language`).
- Edit offers the last video it wrote as the next tool's input.
- Edit's Thumbnail shows 12 frames from all through the video; clicking one fills in its time.

### Per-item decisions
- Lists that need a decision per item (e.g. comments) render one card per
  item, with its own state: **pending -> posted / skipped**.
- A finished item collapses to a one-line status instead of disappearing, so
  the list doesn't jump.

---

## 6. Copy

- Use sentence case: "Load unanswered comments", "Post reply".
- Buttons say exactly what happens. Say "Post reply", not "Submit".
- Hints explain consequences, not mechanics.
  e.g. "Hard-burns the subtitles onto the video image - not a separate, toggleable track."
- Show API-sourced text (titles, comments, Hindi, emoji) as-is. The
  ASCII-only rule in `CLAUDE.md` applies to CLI `click.echo()` output, not
  the web UI.

---

## 7. Code conventions

| Area | Rule |
|---|---|
| `web/src/api.js` | Thin fetch wrapper with one function per backend endpoint and no business logic |
| `web/src/ui.jsx` | Pieces used by more than one screen; anything else stays in its screen |
| `web/src/pages/<Screen>.jsx` | One function component per screen, using hooks |
| Dependencies | No state library, CSS framework or component library unless there's a strong reason |
| Client-side helpers | Only to mirror backend logic for display (e.g. `extractVideoId`); keep in sync with the backend |
| Lint | `npm run lint` (oxlint) |
| Build | `npm run build` after any change in `web/src`, so `reelmanch serve` picks it up |
