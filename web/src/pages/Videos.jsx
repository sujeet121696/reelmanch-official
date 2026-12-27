import { useCallback, useEffect, useRef, useState } from 'react'
import { checkTimes, getFreeTimes, getVideos, previewVideos, setVideoThumbnail, suggestForVideo, updateVideo } from '../api'
import Field from '../Field'
import { ReferenceFiles, SuggestionChecks, WriteInChoice } from '../aiSources'
import Icon from '../icons'
import Info from '../Info'
import { countOptions, matches } from '../search'
import { VideosSkeleton } from '../Skeleton'
import { splitList } from '../text'
import ThumbnailPicker, { Thumbnail } from '../ThumbnailPicker'
import { format, toLocalInputValue } from '../time'
import { ActionBar, CopyButton, Empty, Filters, IconButton, LazyRows, Notice, PageHeader, Progress, RowHead, Segmented } from '../ui'
import { useWriteIn } from '../writeIn'
import { CategoryField, DescriptionField, TagsField, TitleField, categoryName } from '../videoFields'

// Every change on this screen, by hand, in bulk or by AI, becomes a draft. Drafts go to YouTube
// only from the review, which shows the old and new values.
//
// drafts: { [video id]: { changes, ai, titles, unconfirmed, images } }
//   changes: only the fields that differ, so a draft never puts back an old value elsewhere.
//     Texts (FIELDS), for a new publish time publish_at and contains_synthetic_media, and
//     thumbnail, a File
//   ai: the text came from AI, so the user has to tick it in the review

const FIELDS = ['title', 'description', 'tags', 'category_id']
const FIELD_LABELS = {
  title: 'Title',
  description: 'Description',
  tags: 'Tags',
  category_id: 'Category',
  thumbnail: 'Thumbnail',
  publish_at: 'Publish time',
  contains_synthetic_media: 'Altered or synthetic content',
}

const pick = (video) => Object.fromEntries(FIELDS.map((f) => [f, video[f]]))
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const count = (n, noun = 'video') => `${n} ${noun}${n === 1 ? '' : 's'}`

const without = (drafts, id) => Object.fromEntries(Object.entries(drafts).filter(([key]) => key !== id))

function changesBetween(video, text) {
  return Object.fromEntries(FIELDS.filter((f) => !same(video[f], text[f])).map((f) => [f, text[f]]))
}

// What a draft keeps of a suggestion, for the editor and the review.
const fromAI = ({ titles, unconfirmed, images }) => ({ ai: true, titles, unconfirmed, images })

// The part of a draft that isn't text: changing the text keeps it.
function notTextIn(draft) {
  const { publish_at, contains_synthetic_media, thumbnail } = draft?.changes ?? {}
  return { ...(publish_at && { publish_at, contains_synthetic_media }), ...(thumbnail && { thumbnail }) }
}

const showTime = (iso, timeZone) =>
  format(iso, timeZone, { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })

function show(field, value, timeZone) {
  if (field === 'publish_at') return value ? `${showTime(value, timeZone)} (${timeZone})` : 'Not scheduled'
  if (field === 'contains_synthetic_media') return value === undefined ? "YouTube doesn't say" : value ? 'Yes' : 'No'

  if (field === 'tags') return value.join(', ') || 'None'
  if (field === 'category_id') return categoryName(value)
  return value || 'Empty'
}

const TONES = { public: 'success', scheduled: 'accent' }

const visibility = (video) => (video.privacy === 'private' && video.publish_at ? 'scheduled' : video.privacy)

// Both filters go by what is on YouTube, so a video stays in the list while its draft is written.
const VISIBILITY = Object.fromEntries(
  ['public', 'unlisted', 'private', 'scheduled'].map((name) => [
    name,
    { label: name[0].toUpperCase() + name.slice(1), test: (v) => visibility(v) === name },
  ]),
)
const MISSING = {
  description: { label: 'No description', test: (v) => !v.description.trim() },
  tags: { label: 'No tags', test: (v) => v.tags.length === 0 },
}

// What can be done to all picked videos. Each opens a form under the buttons.
const PANELS = [
  { id: 'change', icon: 'pencil', label: 'Change together' },
  { id: 'schedule', icon: 'clock', label: 'Schedule' },
  { id: 'suggest', icon: 'sparkle', label: 'Suggest with AI' },
]

// YouTube takes this again with every new publish time, and never says what it is now.
function SyntheticChoice({ name, value, onChange }) {
  return (
    <Segmented
      legend="Realistic altered or synthetic content"
      info="Needed with a publish time: YouTube doesn't say what this is set to now, so it has to be sent again."
      name={name}
      value={value}
      onChange={onChange}
      options={[
        { value: 'yes', label: 'Yes' },
        { value: 'no', label: 'No' },
      ]}
    />
  )
}

function Editor({ channelKey, video, savedThumbnail, draft, onTyped, onKeep, onClose }) {
  const start = { ...pick(video), ...draft?.changes }
  const [title, setTitle] = useState(start.title)
  const [description, setDescription] = useState(start.description)
  const [tags, setTags] = useState(start.tags.join(', '))
  const [categoryId, setCategoryId] = useState(start.category_id)
  const startAt = toLocalInputValue(draft?.changes.publish_at ?? video.publish_at)
  const [publishAt, setPublishAt] = useState(startAt)
  const wasSynthetic = draft?.changes.contains_synthetic_media
  const [synthetic, setSynthetic] = useState(wasSynthetic === undefined ? null : wasSynthetic ? 'yes' : 'no')
  const newTime = Boolean(publishAt) && publishAt !== toLocalInputValue(video.publish_at)
  const [thumbnail, setThumbnail] = useState(draft?.changes.thumbnail ?? null)
  const [notes, setNotes] = useState('')
  const [writeIn, setWriteIn] = useWriteIn()
  const [files, setFiles] = useState([])
  const [suggestion, setSuggestion] = useState(draft?.ai ? draft : null)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState(null)
  const id = `video-${video.id}`

  async function handleSuggest() {
    onTyped()
    setWorking(true)
    setError(null)
    try {
      const s = await suggest(channelKey, video, { notes, files, writeIn })
      setTitle(s.titles[0])
      setDescription(s.description)
      setTags(s.tags.join(', '))
      setSuggestion(s)
    } catch (err) {
      setError(err.message)
    } finally {
      setWorking(false)
    }
  }

  function handleSubmit(e) {
    e.preventDefault()
    const text = { title, description, tags: splitList(tags), category_id: categoryId }
    const schedule = newTime
      ? { publish_at: new Date(publishAt).toISOString(), contains_synthetic_media: synthetic === 'yes' }
      : {}
    onKeep({ ...changesBetween(video, text), ...schedule, ...(thumbnail && { thumbnail }) }, suggestion)
  }

  return (
    <form className="row-editor" onSubmit={handleSubmit} onInput={onTyped}>
      <ThumbnailPicker videoId={video.id} saved={savedThumbnail} file={thumbnail} onChange={setThumbnail} />
      <Field
        label="Notes for AI (optional)"
        htmlFor={`${id}-notes`}
        info="What the video shows, in your own words. Needed when the video has no captions and little text. Suggest with AI sends the video's captions, its current text, these notes and the attached files to your AI provider."
      >
        <textarea id={`${id}-notes`} rows="2" value={notes} readOnly={working} onChange={(e) => setNotes(e.target.value)} />
      </Field>
      <ReferenceFiles files={files} disabled={working} onChange={setFiles} />
      <WriteInChoice name={`${id}-write-in`} value={writeIn} onChange={setWriteIn} />
      <div className="button-row">
        <button type="button" className="secondary small" disabled={working} onClick={handleSuggest}>
          {working ? 'Writing suggestions…' : 'Suggest with AI'}
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {suggestion && (
        <>
          <SuggestionChecks {...suggestion} />
          {suggestion.titles.length > 1 && (
            <fieldset className="title-options">
              <legend>Suggested titles</legend>
              {suggestion.titles.map((option) => (
                <label key={option} className="choice">
                  <input type="radio" name={`${id}-titles`} checked={option === title} onChange={() => setTitle(option)} />
                  <span>{option}</span>
                </label>
              ))}
            </fieldset>
          )}
        </>
      )}
      <TitleField id={`${id}-title`} value={title} onChange={setTitle} />
      <DescriptionField id={`${id}-description`} value={description} onChange={setDescription} />
      <div className="field-pair">
        <TagsField id={`${id}-tags`} value={tags} onChange={setTags} />
        <CategoryField id={`${id}-category`} value={categoryId} onChange={setCategoryId} />
      </div>
      {video.privacy === 'private' && (
        <Field
          label="Publish at (your local time)"
          htmlFor={`${id}-publish`}
          info="When YouTube makes this private video public. At least 15 minutes from now. YouTube refuses it for a video that was public before."
        >
          <input
            id={`${id}-publish`}
            type="datetime-local"
            value={publishAt}
            onChange={(e) => setPublishAt(e.target.value)}
          />
        </Field>
      )}
      {newTime && <SyntheticChoice name={`${id}-synthetic`} value={synthetic} onChange={setSynthetic} />}
      <div className="button-row">
        <button type="submit" className="primary small" disabled={working || (newTime && !synthetic)}>
          Keep for review
        </button>
        <IconButton icon="close" label="Cancel" onClick={onClose} />
      </div>
    </form>
  )
}

// shared: the files were attached for several videos, so AI has to tell which facts are this one's.
function suggest(channelKey, video, { notes = '', files, writeIn, shared = false }) {
  const { id, title, description, tags, default_audio_language: language } = video
  const about = { video_id: id, title, description, tags, language, notes }
  return suggestForVideo(channelKey, { ...about, shared_files: shared, write_in: writeIn }, files)
}

function SuggestMany({ amount, disabled, onStart }) {
  const [files, setFiles] = useState([])
  const [writeIn, setWriteIn] = useWriteIn()
  return (
    <div className="row-editor">
      <ReferenceFiles files={files} disabled={disabled} onChange={setFiles}>
        {files.length > 0 && amount > 1 && (
          <p className="hint">Used for all {amount} videos. For a file about one video, open that video with Edit.</p>
        )}
      </ReferenceFiles>
      <WriteInChoice name="suggest-many-write-in" value={writeIn} onChange={setWriteIn} />
      <div className="button-row">
        <button type="button" className="primary small" disabled={disabled} onClick={() => onStart(files, writeIn)}>
          Suggest for {count(amount)}
        </button>
        <Info label="Suggest with AI">
          AI writes from each video&apos;s captions, its current text and the files you attach, which go to your AI provider.
          See <a href="/help/videos">how it works and the daily limits</a>.
        </Info>
      </div>
    </div>
  )
}

function BulkEdit({ id, amount, disabled, onApply }) {
  const [find, setFind] = useState('')
  const [replace, setReplace] = useState('')
  const [addition, setAddition] = useState('')
  const [tags, setTags] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const empty = !find && !addition.trim() && !tags.trim() && !categoryId

  return (
    <form
      className="row-editor"
      onSubmit={(e) => {
        e.preventDefault()
        onApply({
          find,
          replace,
          add_to_description: addition,
          add_tags: splitList(tags),
          category_id: categoryId,
        })
      }}
    >
      <div className="field-pair">
        <Field label="Find" htmlFor={`${id}-find`} info="Text to look for in titles and descriptions. Capital letters must match.">
          <input id={`${id}-find`} type="text" value={find} onChange={(e) => setFind(e.target.value)} />
        </Field>
        <Field label="Replace with" htmlFor={`${id}-replace`} info="What the found text becomes. Leave it empty to remove the text.">
          <input id={`${id}-replace`} type="text" value={replace} onChange={(e) => setReplace(e.target.value)} />
        </Field>
      </div>
      <Field
        label="Add to the end of descriptions"
        htmlFor={`${id}-addition`}
        info="For example your links or hashtags. Descriptions that already have this text are left alone."
      >
        <textarea id={`${id}-addition`} rows="3" value={addition} onChange={(e) => setAddition(e.target.value)} />
      </Field>
      <div className="field-pair">
        <Field label="Add tags" htmlFor={`${id}-tags`} info="Separated by commas. Tags a video already has are not added again.">
          <input id={`${id}-tags`} type="text" value={tags} onChange={(e) => setTags(e.target.value)} />
        </Field>
        <CategoryField id={`${id}-category`} value={categoryId} onChange={setCategoryId} emptyLabel="Leave as it is" />
      </div>
      <div className="button-row">
        <button type="submit" className="primary small" disabled={disabled || empty}>
          Apply to {count(amount)}
        </button>
      </div>
    </form>
  )
}

function Schedule({ id, channel, videos, disabled, onApply }) {
  const [start, setStart] = useState('')
  const [synthetic, setSynthetic] = useState(null)
  const able = videos.filter((v) => v.privacy === 'private')

  if (!channel.slots.length) {
    return (
      <p className="row-editor">
        <span>
          Set this channel&apos;s daily posting times in <a href="/admin">Admin</a> first. For one video with a time of its
          own, use Edit.
        </span>
      </p>
    )
  }
  return (
    <form
      className="row-editor"
      onSubmit={(e) => {
        e.preventDefault()
        onApply(able, start ? new Date(start).toISOString() : null, synthetic === 'yes')
      }}
    >
      {able.length < videos.length && (
        <p>{count(videos.length - able.length)} you picked can&apos;t be scheduled: only private ones can.</p>
      )}
      <Field
        label="Not before (optional, your local time)"
        htmlFor={`${id}-start`}
        info="The first video gets the first free posting time after this. Leave it empty to start as soon as possible."
      >
        <input id={`${id}-start`} type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} />
      </Field>
      <SyntheticChoice name={`${id}-synthetic`} value={synthetic} onChange={setSynthetic} />
      <div className="button-row">
        <button type="submit" className="primary small" disabled={disabled || !able.length || !synthetic}>
          Set times for {count(able.length)}
        </button>
        <Info label="setting times">
          Gives each private video the next free posting time ({channel.slots.join(', ')}, {channel.timezone}), oldest upload
          first. Videos that already have a time get a new one.
        </Info>
      </div>
    </form>
  )
}

function Review({ timeZone, items, savedThumbnails, problems, failed, ticked, saving, onTick, onDiscard }) {
  return (
    <LazyRows items={items}>
      {({ video, draft }) => {
        const problem = problems[video.id]
        return (
          <li key={video.id} className="queue-item">
            <div className="queue-row review-row">
              <label className="choice row-main">
                <input
                  type="checkbox"
                  checked={!problem && ticked.includes(video.id)}
                  disabled={saving || Boolean(problem)}
                  onChange={() => onTick(video.id)}
                />
                <strong>{video.title}</strong>
              </label>
              <div className="row-actions">
                {draft.ai && <span className="pill warning">AI</span>}
                <IconButton
                  icon="trash"
                  label="Discard"
                  name={`Discard the change to ${video.title}`}
                  disabled={saving}
                  onClick={() => onDiscard(video.id)}
                />
              </div>
            </div>
            {problem && <Notice tone="error">{problem}</Notice>}
            {failed[video.id] && <Notice tone="error">{failed[video.id]}</Notice>}
            <SuggestionChecks {...draft} />
            {Object.entries(draft.changes).map(([field, value]) => (
              <dl key={field} className="diff">
                <div>
                  <dt>{FIELD_LABELS[field]} now</dt>
                  <dd>
                    {field === 'thumbnail' ? (
                      <Thumbnail videoId={video.id} file={savedThumbnails[video.id]} alt="Thumbnail now" />
                    ) : (
                      show(field, video[field], timeZone)
                    )}
                  </dd>
                </div>
                <div>
                  <dt>New {FIELD_LABELS[field].toLowerCase()}</dt>
                  <dd>
                    {field === 'thumbnail' ? <Thumbnail file={value} alt="New thumbnail" /> : show(field, value, timeZone)}
                  </dd>
                </div>
              </dl>
            ))}
          </li>
        )
      }}
    </LazyRows>
  )
}

export default function Videos({ channel }) {
  const [videos, setVideos] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [search, setSearch] = useState('')
  const [visible, setVisible] = useState('')
  const [missing, setMissing] = useState('')
  const [selected, setSelected] = useState([])
  const [drafts, setDrafts] = useState({})
  const [savedThumbnails, setSavedThumbnails] = useState({}) // by video: YouTube takes a while to show a new one
  const [editing, setEditing] = useState(null)
  const [panel, setPanel] = useState(null) // the open one of PANELS
  const [notes, setNotes] = useState({}) // why AI suggested nothing, by video
  const [job, setJob] = useState(null) // { label, done, total, writing } while suggesting or saving
  const [stopping, setStopping] = useState(false)
  const [result, setResult] = useState(null) // { tone, text }
  const [review, setReview] = useState(null) // { problems, ticked } while reviewing
  const [failed, setFailed] = useState({}) // why a save was refused, by video
  const stop = useRef(false)
  const latest = useRef(0)
  const bulk = useRef(null)
  const typed = useRef(false) // the open form has something in it that closing would lose

  useEffect(() => {
    typed.current = false
  }, [editing])

  // The bar stays in view on a long list, but its form opens at the top of that list.
  useEffect(() => {
    if (panel) bulk.current?.scrollIntoView({ block: 'nearest' })
  }, [panel])

  const load = useCallback(() => {
    const id = ++latest.current
    getVideos(channel.key)
      .then((list) => {
        if (id !== latest.current) return
        setVideos(list)
        setError(null)
      })
      .catch((err) => id === latest.current && setError(err.message))
      .finally(() => id === latest.current && setLoading(false))
  }, [channel.key])

  useEffect(() => {
    load()
  }, [load])

  const shown = (videos ?? []).filter(
    (v) =>
      v.id === editing || // never close a half-written form
      ((!visible || VISIBILITY[visible].test(v)) &&
        (!missing || MISSING[missing].test(v)) &&
        matches(search, [v.id, v.title, drafts[v.id]?.changes.title, v.description, v.tags.join('\n')])),
  )
  // Bulk changes go only to picked videos that are in view.
  const chosen = shown.filter((v) => selected.includes(v.id))
  const hiddenPicks = (videos ?? []).filter((v) => selected.includes(v.id)).length - chosen.length
  const items = (videos ?? []).filter((v) => drafts[v.id]).map((video) => ({ video, draft: drafts[video.id] }))
  const toSave = review ? items.filter(({ video }) => review.ticked.includes(video.id) && !review.problems[video.id]) : []

  function setDraft(video, changes, extra) {
    setDrafts((current) => {
      if (Object.keys(changes).length === 0) return without(current, video.id)
      return { ...current, [video.id]: { ...current[video.id], ...extra, changes } }
    })
    setFailed((current) => ({ ...current, [video.id]: undefined }))
  }

  const toggle = (list, id) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id])

  function handleKeep(video, changes, suggestion) {
    setDraft(video, changes, suggestion && fromAI(suggestion))
    setNotes((current) => ({ ...current, [video.id]: undefined }))
    setEditing(null)
  }

  async function handleBulk(edit) {
    setResult(null)
    try {
      const texts = await previewVideos(chosen.map((v) => ({ ...pick(v), ...drafts[v.id]?.changes })), edit)
      let changed = 0
      chosen.forEach((video, i) => {
        const before = { ...pick(video), ...drafts[video.id]?.changes }
        if (FIELDS.every((f) => same(before[f], texts[i][f]))) return
        changed += 1
        setDraft(video, { ...changesBetween(video, texts[i]), ...notTextIn(drafts[video.id]) })
      })
      setResult(
        changed
          ? { tone: 'success', text: `Changed ${count(changed)} here. Press Review and save to send them to YouTube.` }
          : { tone: 'warning', text: 'This changes nothing in the videos you picked.' },
      )
      if (changed) setPanel(null)
    } catch (err) {
      setResult({ tone: 'error', text: err.message })
    }
  }

  async function handleSchedule(able, start, synthetic) {
    setResult(null)
    const oldestFirst = [...able].reverse()
    const ids = oldestFirst.map((v) => v.id)
    const others = items.filter(({ video }) => !ids.includes(video.id)).map(({ draft }) => draft.changes.publish_at)
    try {
      const times = await getFreeTimes(channel.key, { video_ids: ids, also_taken: others.filter(Boolean), start })
      oldestFirst.forEach((video, i) => {
        setDraft(video, { ...drafts[video.id]?.changes, publish_at: times[i], contains_synthetic_media: synthetic })
      })
      setPanel(null)
      setResult({ tone: 'success', text: `Set times for ${count(ids.length)} here. Press Review and save to send them to YouTube.` })
    } catch (err) {
      setResult({ tone: 'error', text: err.message })
    }
  }

  // What would stop each video from being saved, by video.
  async function findProblems(list) {
    const times = list.filter(({ draft }) => draft.changes.publish_at).map(({ video, draft }) => [video.id, draft.changes.publish_at])
    const [texts, badTimes] = await Promise.all([
      previewVideos(list.map(({ video, draft }) => ({ ...pick(video), ...draft.changes }))),
      times.length ? checkTimes(channel.key, Object.fromEntries(times)) : {},
    ])
    return Object.fromEntries(list.map(({ video }, i) => [video.id, texts[i].problem ?? badTimes[video.id]]))
  }

  // One after the other, so that it can stop, and one video without enough text doesn't end it.
  async function handleSuggestAll(files, writeIn) {
    const todo = chosen
    const options = { files, writeIn, shared: todo.length > 1 }
    let done = 0
    let ready = 0
    stop.current = false
    setStopping(false)
    setResult(null)
    setPanel(null)
    setEditing(null)
    let problem = null
    for (const video of todo) {
      if (stop.current) break
      setJob({ label: 'Writing suggestions', done, total: todo.length, writing: video.id })
      try {
        // Your own unsaved changes are part of what AI may use, but an earlier AI text is not.
        const draft = drafts[video.id]
        const s = await suggest(channel.key, draft && !draft.ai ? { ...video, ...draft.changes } : video, options)
        const text = { ...pick(video), ...drafts[video.id]?.changes, title: s.titles[0], description: s.description, tags: s.tags }
        setDraft(video, { ...changesBetween(video, text), ...notTextIn(drafts[video.id]) }, fromAI(s))
        setNotes((current) => ({ ...current, [video.id]: undefined }))
        ready += 1
      } catch (err) {
        if (err.status !== 422) {
          problem = err.message
          break
        }
        setNotes((current) => ({ ...current, [video.id]: err.message }))
      }
      done += 1
    }
    setJob(null)
    const next = ready ? ' Press Review and save to read and tick them.' : ''
    const text = `Suggestions are ready for ${ready} of ${count(todo.length)}.${next}`
    if (problem) setResult({ tone: 'error', text: `${text} It stopped: ${problem}` })
    else setResult({ tone: ready === todo.length ? 'success' : 'warning', text })
  }

  async function handleReview() {
    setResult(null)
    setEditing(null)
    try {
      setReview({
        problems: await findProblems(items),
        ticked: items.filter(({ draft }) => !draft.ai).map(({ video }) => video.id),
      })
    } catch (err) {
      setResult({ tone: 'error', text: err.message })
    }
    window.scrollTo(0, 0)
  }

  async function handleSave() {
    const todo = toSave
    let saved = 0
    let problem = null
    stop.current = false
    setStopping(false)
    setResult(null)
    setFailed({})
    setJob({ label: 'Saving to YouTube', done: 0, total: todo.length })
    window.scrollTo(0, 0) // the button is at the bottom, how far it is and the result are at the top
    try {
      // Again, because a publish time can be taken or too close by now.
      const problems = await findProblems(items)
      if (todo.some(({ video }) => problems[video.id])) {
        setJob(null)
        setReview({ ...review, problems })
        setResult({ tone: 'error', text: 'Nothing was saved: something changed since the review. Look at it again.' })
        return
      }
    } catch (err) {
      setJob(null)
      setResult({ tone: 'error', text: err.message })
      return
    }
    for (const [i, { video, draft }] of todo.entries()) {
      if (stop.current) break
      setJob({ label: 'Saving to YouTube', done: i, total: todo.length })
      try {
        const { thumbnail, ...details } = draft.changes
        if (Object.keys(details).length) {
          const updated = await updateVideo({
            channel_key: channel.key,
            video_id: video.id,
            ...details,
            expected: pick(video),
          })
          setVideos((list) => list.map((v) => (v.id === video.id ? updated : v)))
        }
        if (thumbnail) {
          // The rest is saved by now, so if this is refused, only the thumbnail is left to save.
          setDraft(video, { thumbnail })
          await setVideoThumbnail(channel.key, video.id, thumbnail)
          setSavedThumbnails((current) => ({ ...current, [video.id]: thumbnail }))
        }
        setDrafts((current) => without(current, video.id))
        setSelected((list) => list.filter((id) => id !== video.id))
        saved += 1
      } catch (err) {
        if (err.status !== 400) {
          problem = err.message
          break
        }
        setFailed((current) => ({ ...current, [video.id]: err.message }))
      }
    }
    setJob(null)
    if (saved === items.length) setReview(null)
    const text = `Updated ${saved} of ${count(todo.length)} on YouTube.`
    if (problem) setResult({ tone: 'error', text: `${text} It stopped: ${problem} The rest are still here.` })
    else setResult({ tone: saved === todo.length ? 'success' : saved ? 'warning' : 'error', text })
  }

  function handleDiscard(id) {
    setDrafts((current) => without(current, id))
    if (items.length === 1) setReview(null)
  }

  const busy = Boolean(job)

  return (
    <>
      <PageHeader
        title={review ? 'Review changes' : 'Videos'}
        actions={
          !busy &&
          (review ? (
            <button type="button" className="secondary with-icon" onClick={() => setReview(null)}>
              <Icon name="back" />
              Back to videos
            </button>
          ) : (
            <IconButton
              icon="refresh"
              label={loading ? 'Loading…' : 'Load again'}
              aria-busy={loading}
              disabled={loading}
              onClick={() => {
                setLoading(true)
                setError(null)
                setEditing(null)
                load()
              }}
            />
          ))
        }
      >
        Change the details and publish times of videos and Shorts already on the channel. Nothing on YouTube changes until
        you review and save.
      </PageHeader>

      {error && <Notice tone="error">{error}</Notice>}
      {result && <Notice tone={result.tone}>{result.text}</Notice>}
      {job && (
        <Progress
          label={job.label}
          done={job.done}
          total={job.total}
          stopping={stopping}
          onStop={() => {
            stop.current = true
            setStopping(true)
          }}
        >
          Keep this page open. You can change videos again when it ends.
        </Progress>
      )}

      {review ? (
        <>
          {items.some(({ draft }) => draft.ai) && (
            <p className="hint lead-hint">Read each AI suggestion, then tick the ones you want on YouTube.</p>
          )}
          <Review
            timeZone={channel.timezone}
            items={items}
            savedThumbnails={savedThumbnails}
            problems={review.problems}
            failed={failed}
            ticked={review.ticked}
            saving={busy}
            onTick={(id) => setReview({ ...review, ticked: toggle(review.ticked, id) })}
            onDiscard={handleDiscard}
          />
          <ActionBar
            title={`${toSave.length} of ${items.length} ticked`}
            note="Only ticked videos are saved to YouTube. The rest stay as they are."
          >
            <button type="button" className="on-ink" disabled={busy || toSave.length === 0} onClick={handleSave}>
              {busy ? 'Saving…' : `Save ${count(toSave.length)} to YouTube`}
            </button>
          </ActionBar>
        </>
      ) : (
        <>
          {!videos && loading && <VideosSkeleton />}

          {videos?.length > 0 && (
            <Filters
              id={`videos-${channel.key}`}
              noun="videos"
              searchInfo="Finds videos with all these words in the title, description or tags. A YouTube link or video ID works too."
              search={search}
              onSearch={setSearch}
              shown={shown.length}
              total={videos.length}
              choices={[
                {
                  label: 'Visibility',
                  info: 'Who can see the video on YouTube now. Scheduled videos are private until their publish time.',
                  value: visible,
                  onChange: setVisible,
                  options: countOptions('All', VISIBILITY, videos),
                },
                {
                  label: 'Missing details',
                  info: 'Finds videos that have no description or no tags on YouTube yet.',
                  value: missing,
                  onChange: setMissing,
                  options: countOptions('All', MISSING, videos),
                },
              ]}
            />
          )}

          {videos?.length === 0 && (
            <Empty icon="film" title="No videos yet">
              <p>
                Videos on this channel show up here. <a href="/upload">Upload one</a>.
              </p>
            </Empty>
          )}

          {shown.length > 0 && (
            <section ref={bulk} className={`panel bulk ${panel ? '' : 'stays'}`} aria-label="Change many videos">
              <div className="bulk-bar">
                <label className="choice">
                  <input
                    type="checkbox"
                    ref={(box) => {
                      if (box) box.indeterminate = chosen.length > 0 && chosen.length < shown.length
                    }}
                    checked={chosen.length === shown.length}
                    disabled={busy}
                    onChange={() => {
                      const ids = shown.map((v) => v.id)
                      const others = selected.filter((id) => !ids.includes(id))
                      setSelected(chosen.length === shown.length ? others : [...others, ...ids])
                    }}
                  />
                  <span>{chosen.length ? `${chosen.length} of ${shown.length} picked` : `Pick all ${shown.length}`}</span>
                </label>
                {!busy && (
                  <div className="button-row">
                    <CopyButton
                      text={chosen.map((v) => `https://youtu.be/${v.id}`).join('\n')}
                      done={`${count(chosen.length, 'link')} copied`}
                      disabled={chosen.length === 0}
                    >
                      Copy links
                    </CopyButton>
                    {PANELS.map(({ id, icon, label }) => (
                      <button
                        key={id}
                        type="button"
                        className="secondary small with-icon"
                        aria-expanded={panel === id}
                        disabled={chosen.length === 0}
                        onClick={() => setPanel(panel === id ? null : id)}
                      >
                        <Icon name={icon} />
                        {label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              {hiddenPicks > 0 && (
                <p>
                  Left out: {count(hiddenPicks, 'picked video')} hidden by the filters.{' '}
                  <button type="button" className="link" disabled={busy} onClick={() => setSelected(chosen.map((v) => v.id))}>
                    Unpick hidden
                  </button>
                </p>
              )}
              {panel === 'change' && chosen.length > 0 && (
                <BulkEdit id={`bulk-${channel.key}`} amount={chosen.length} disabled={busy} onApply={handleBulk} />
              )}
              {panel === 'suggest' && chosen.length > 0 && (
                <SuggestMany amount={chosen.length} disabled={busy} onStart={handleSuggestAll} />
              )}
              {panel === 'schedule' && chosen.length > 0 && (
                <Schedule id={`schedule-${channel.key}`} channel={channel} videos={chosen} disabled={busy} onApply={handleSchedule} />
              )}
            </section>
          )}

          {shown.length > 0 && (
            <LazyRows items={shown} openIndex={shown.findIndex((v) => v.id === editing)}>
              {(video) => {
                const draft = drafts[video.id]
                const label = visibility(video)
                const title = draft?.changes.title ?? video.title
                const open = editing === video.id
                return (
                  <li key={video.id} className="queue-item">
                    <RowHead
                      className="queue-row video-row"
                      onToggle={busy ? undefined : () => typed.current || setEditing(open ? null : video.id)}
                    >
                      <input
                        type="checkbox"
                        aria-label={`Pick ${title}`}
                        checked={selected.includes(video.id)}
                        disabled={busy}
                        onChange={() => setSelected(toggle(selected, video.id))}
                      />
                      <Thumbnail
                        videoId={video.id}
                        file={draft?.changes.thumbnail ?? savedThumbnails[video.id]}
                        loading="lazy"
                      />
                      <div className="row-main">
                        <strong>{title}</strong>
                        <span className="muted">
                          {video.description ? '' : 'No description · '}
                          {video.tags.length ? count(video.tags.length, 'tag') : 'No tags'}
                          {(draft?.changes.publish_at ?? video.publish_at) &&
                            ` · ${showTime(draft?.changes.publish_at ?? video.publish_at, channel.timezone)}`}
                        </span>
                        {notes[video.id] && <p className="hint">{notes[video.id]} The notes go under Edit.</p>}
                      </div>
                      <div className="row-actions">
                        {job?.writing === video.id && <span className="pill accent">Writing…</span>}
                        {notes[video.id] && !draft && <span className="pill danger">No suggestion</span>}
                        {draft && <span className="pill warning">{draft.ai ? 'AI suggestion' : 'Not saved'}</span>}
                        <span className={`pill ${TONES[label] ?? ''}`}>{label}</span>
                        <IconButton
                          icon={open ? 'close' : 'pencil'}
                          label={open ? 'Close' : 'Edit'}
                          name={`${open ? 'Close' : 'Edit'} ${title}`}
                          aria-expanded={open}
                          disabled={busy}
                          onClick={() => setEditing(open ? null : video.id)}
                        />
                        <IconButton
                          icon="external"
                          label="Open on YouTube"
                          name={`Open ${title} on YouTube`}
                          href={`https://youtu.be/${video.id}`}
                        />
                      </div>
                    </RowHead>
                    {open && (
                      <Editor
                        channelKey={channel.key}
                        video={video}
                        savedThumbnail={savedThumbnails[video.id]}
                        draft={draft}
                        onTyped={() => (typed.current = true)}
                        onKeep={(changes, suggestion) => handleKeep(video, changes, suggestion)}
                        onClose={() => setEditing(null)}
                      />
                    )}
                  </li>
                )
              }}
            </LazyRows>
          )}

          {items.length > 0 && !busy && (
            <ActionBar
              title={items.length === 1 ? '1 change is only in this app' : `${items.length} changes are only in this app`}
              note="Nothing on YouTube changes until you review and save."
            >
              <button type="button" className="on-ink" onClick={handleReview}>
                Review and save
              </button>
            </ActionBar>
          )}
        </>
      )}
    </>
  )
}
