import { useCallback, useEffect, useRef, useState } from 'react'
import {
  adoptPost,
  checkPost,
  forgetPost,
  getPostQueue,
  getVideoDetails,
  reschedulePost,
  retryPost,
  updateVideo,
} from '../api'
import Field from '../Field'
import AddPosts from './AddPosts'
import Icon from '../icons'
import { PLATFORMS, platformList, platformName } from '../platforms'
import { countOptions, matches } from '../search'
import { EditorSkeleton, QueueSkeleton } from '../Skeleton'
import { splitList } from '../text'
import { format, toLocalInputValue } from '../time'
import { Empty, Filters, IconButton, LazyRows, Notice, PageHeader, Segmented } from '../ui'
import {
  CategoryField,
  DescriptionField,
  LanguageField,
  PaidPromotionField,
  TagsField,
  TitleField,
} from '../videoFields'

const time = (iso) => new Date(iso).getTime() || 0

const rowKeyOf = (p) => `${p.post_key}-${p.platform}`

// One post, with its publication on each platform.
const needsUser = (p) => ['failed', 'needs_check', 'uploading'].includes(p.state) || p.late
const isAhead = (p) => ['scheduled', 'queued'].includes(p.state)

const GROUPS = [
  { title: 'Needs attention', test: (post) => post.on.some(needsUser), newestFirst: false },
  { title: 'Scheduled', test: (post) => !post.on.some(needsUser) && post.on.some(isAhead), newestFirst: false },
  { title: 'Published', test: (post) => !post.on.some((p) => needsUser(p) || isAhead(p)), newestFirst: true },
]

const STATUS = Object.fromEntries(GROUPS.map((g) => [g.title, { label: g.title, test: g.test }]))

const byPlatform = Object.fromEntries(
  Object.entries(PLATFORMS).map(([key, label]) => [
    key,
    { label, test: (post) => post.on.some((p) => p.platform === key) },
  ]),
)

const STATES = {
  failed: ['danger', 'Not sent'],
  needs_check: ['warning', 'Needs check'],
  uploading: ['warning', 'Uploading'],
  queued: ['', 'Waiting'],
  scheduled: ['accent', 'Scheduled'],
  uploaded: ['success', 'Uploaded'],
  published: ['success', 'Published'],
}

const POSTED_LATE_MS = 10 * 60 * 1000

const wasLate = (p) => Boolean(p.published_at) && time(p.published_at) - time(p.publish_at) > POSTED_LATE_MS && Boolean(p.publish_at)

function stateOf(p) {
  if (p.late) return ['danger', 'Too late']
  if (wasLate(p)) return ['warning', 'Posted late']
  return STATES[p.state] ?? ['', p.state]
}

function groupPosts(publications) {
  const posts = new Map()
  for (const p of publications) {
    if (!posts.has(p.post_key)) posts.set(p.post_key, { key: p.post_key, on: [] })
    posts.get(p.post_key).on.push(p)
  }
  const order = Object.keys(PLATFORMS)
  return [...posts.values()].map(({ key, on }) => {
    on.sort((a, b) => order.indexOf(a.platform) - order.indexOf(b.platform))
    const times = on.map((p) => p.publish_at).filter(Boolean)
    return {
      key,
      on,
      title: on.find((p) => p.title)?.title || key,
      // A video sent from Upload has no folder of its own to name.
      folder: key.startsWith('@upload/') ? 'From Upload' : key,
      publish_at: times.length ? times.reduce((a, b) => (time(a) <= time(b) ? a : b)) : null,
    }
  })
}

const PUBLISHED_SHOWN = 10 // the rest are behind "Show all"
const POLL_MS = 5000 // while a batch is uploading
const WAITING_POLL_MS = 60 * 1000 // while the app has posts of its own to send

function VideoEditor({ channelKey, post, onClose, onSaved }) {
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const [privacy, setPrivacy] = useState('')
  const [title, setTitle] = useState(post.title ?? '')
  const [description, setDescription] = useState('')
  const [tags, setTags] = useState('')
  const [categoryId, setCategoryId] = useState('24')
  const [audioLanguage, setAudioLanguage] = useState('')
  const [language, setLanguage] = useState('')
  const [playlistId, setPlaylistId] = useState('')
  const [paidPromotion, setPaidPromotion] = useState(false)
  const [synthetic, setSynthetic] = useState('keep') // 'keep' | 'yes' | 'no'
  const [publishAt, setPublishAt] = useState('')
  const [initialPublishAt, setInitialPublishAt] = useState('')

  useEffect(() => {
    let cancelled = false
    getVideoDetails(channelKey, post.remote_id)
      .then((d) => {
        if (cancelled) return
        setPrivacy(d.privacy)
        setTitle(d.title)
        setDescription(d.description)
        setTags(d.tags.join(', '))
        setCategoryId(d.category_id)
        setAudioLanguage(d.default_audio_language ?? '')
        setLanguage(d.default_language ?? '')
        setPaidPromotion(d.has_paid_promotion)
        const localAt = toLocalInputValue(d.publish_at)
        setPublishAt(localAt)
        setInitialPublishAt(localAt)
        setError(null)
      })
      .catch((err) => {
        if (!cancelled) setError(err.message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [channelKey, post.remote_id])

  async function handleSave(e) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    const body = {
      channel_key: channelKey,
      video_id: post.remote_id,
      title,
      description,
      tags: splitList(tags),
      category_id: categoryId,
      default_language: language || null,
      default_audio_language: audioLanguage || null,
      has_paid_promotion: paidPromotion,
      contains_synthetic_media: synthetic === 'keep' ? null : synthetic === 'yes',
      playlist_id: playlistId.trim() || null,
    }
    if (privacy === 'private' && publishAt && publishAt !== initialPublishAt) {
      body.publish_at = new Date(publishAt).toISOString()
    }
    try {
      const updated = await updateVideo(body)
      onSaved(updated)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const idPrefix = `edit-${post.remote_id}`

  if (loading) return <EditorSkeleton />

  if (error && !privacy) {
    return (
      <div className="row-editor">
        <Notice tone="error">{error}</Notice>
        <div className="button-row">
          <IconButton icon="close" label="Close" onClick={onClose} />
        </div>
      </div>
    )
  }

  return (
    <form className="row-editor" onSubmit={handleSave}>
      <TitleField id={`${idPrefix}-title`} value={title} onChange={setTitle} />
      <DescriptionField id={`${idPrefix}-desc`} value={description} onChange={setDescription} />
      <div className="field-pair">
        <TagsField id={`${idPrefix}-tags`} value={tags} onChange={setTags} />
        <CategoryField id={`${idPrefix}-cat`} value={categoryId} onChange={setCategoryId} />
      </div>
      <div className="field-pair">
        <LanguageField
          id={`${idPrefix}-audio-lang`}
          label="Spoken language"
          info="The language spoken in the video."
          value={audioLanguage}
          onChange={setAudioLanguage}
        />
        <LanguageField
          id={`${idPrefix}-lang`}
          label="Title and description language"
          info="The language the title and description are written in."
          value={language}
          onChange={setLanguage}
        />
      </div>
      <div className="field-pair">
        <Field
          label="Add to playlist ID (optional)"
          htmlFor={`${idPrefix}-playlist`}
          info="Adds the video to this playlist when you save. The ID is the part after list= in the playlist's address."
        >
          <input id={`${idPrefix}-playlist`} type="text" value={playlistId} onChange={(e) => setPlaylistId(e.target.value)} />
        </Field>
        {privacy === 'private' && (
          <Field
            label="Publish at (your local time)"
            htmlFor={`${idPrefix}-schedule`}
            info="When YouTube makes this private video public. It must be in the future."
          >
            <input
              id={`${idPrefix}-schedule`}
              type="datetime-local"
              value={publishAt}
              onChange={(e) => setPublishAt(e.target.value)}
            />
          </Field>
        )}
      </div>
      <Segmented
        legend="Realistic altered or synthetic content"
        info="YouTube doesn't say what this is set to now, so it stays as it is unless you choose."
        name={`${idPrefix}-synthetic`}
        value={synthetic}
        onChange={setSynthetic}
        options={[
          { value: 'keep', label: 'Keep current' },
          { value: 'yes', label: 'Yes' },
          { value: 'no', label: 'No' },
        ]}
      />
      <PaidPromotionField checked={paidPromotion} onChange={setPaidPromotion} />
      {error && <Notice tone="error">{error}</Notice>}
      <div className="button-row">
        <button type="submit" className="primary small" disabled={saving}>
          {saving ? 'Saving…' : 'Save changes'}
        </button>
        <IconButton icon="close" label="Cancel" disabled={saving} onClick={onClose} />
      </div>
    </form>
  )
}

const WHERE_TO_LOOK = {
  youtube: { name: 'YouTube Studio', url: 'https://studio.youtube.com', example: 'https://youtu.be/…' },
  facebook: { name: 'your Facebook Page', url: 'https://www.facebook.com', example: 'https://www.facebook.com/reel/…' },
  instagram: { name: 'Instagram', url: 'https://www.instagram.com', example: 'https://www.instagram.com/reel/…' },
  threads: { name: 'Threads', url: 'https://www.threads.com', example: 'https://www.threads.com/@…/post/…' },
}

// Runs one request of a form in a row, and closes the form with a note once it worked.
function useAction(onDone) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  async function run(action, note) {
    setBusy(true)
    setError(null)
    try {
      await action()
      onDone(note)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run }
}

// For an upload that was cut off or never confirmed: only a look at the account can tell.
function Resolve({ channelKey, post, onClose, onDone }) {
  const [address, setAddress] = useState('')
  const { busy, error, run } = useAction(onDone)
  const id = `found-${channelKey}-${rowKeyOf(post)}`
  const place = WHERE_TO_LOOK[post.platform]

  return (
    <form
      className="row-editor"
      onSubmit={(e) => {
        e.preventDefault()
        run(() => adoptPost(channelKey, post, address.trim()), 'Linked the video to its post.')
      }}
    >
      <p>
        Look on{' '}
        <a href={place.url} target="_blank" rel="noreferrer">
          {place.name}
        </a>
        : is this video there?
      </p>
      <Field label="Yes, its address" htmlFor={id} info="Links that video to this post, so it is not uploaded again.">
        <input id={id} type="text" placeholder={place.example} required value={address} onChange={(e) => setAddress(e.target.value)} />
      </Field>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="button-row">
        <button type="submit" className="primary small" disabled={busy || !address.trim()}>
          Link this video
        </button>
        <button
          type="button"
          className="secondary small"
          disabled={busy}
          onClick={() => run(() => forgetPost(channelKey, post), 'Taken off the list, so it can be sent again.')}
        >
          No, it isn&apos;t there
        </button>
        <IconButton icon="close" label="Cancel" disabled={busy} onClick={onClose} />
      </div>
    </form>
  )
}

// A post that waits on this computer can get another time without asking anyone.
function ChangeTime({ channelKey, post, onClose, onDone }) {
  const [value, setValue] = useState(() => toLocalInputValue(post.publish_at))
  const { busy, error, run } = useAction(onDone)
  const id = `time-${channelKey}-${rowKeyOf(post)}`
  return (
    <form
      className="row-editor"
      onSubmit={(e) => {
        e.preventDefault()
        run(() => reschedulePost(channelKey, post, new Date(value).toISOString()), 'Changed the time.')
      }}
    >
      <Field
        label={`Post on ${platformName(post.platform)} at (your local time)`}
        htmlFor={id}
        info="At least 15 minutes from now. The other platforms keep their time."
      >
        <input id={id} type="datetime-local" required value={value} onChange={(e) => setValue(e.target.value)} />
      </Field>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="button-row">
        <button type="submit" className="primary small" disabled={busy || !value}>
          {busy ? 'Saving…' : 'Save time'}
        </button>
        <IconButton icon="close" label="Cancel" disabled={busy} onClick={onClose} />
      </div>
    </form>
  )
}

function Remove({ channelKey, post, onClose, onDone }) {
  const { busy, error, run } = useAction(onDone)
  return (
    <div className="row-editor">
      <p>
        Remove this from the queue? It won&apos;t be posted on {platformName(post.platform)}. The other platforms stay as
        they are.
      </p>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="button-row">
        <button
          type="button"
          className="primary small"
          disabled={busy}
          onClick={() => run(() => forgetPost(channelKey, post), 'Removed from the queue.')}
        >
          Remove
        </button>
        <button type="button" className="secondary small" disabled={busy} onClick={onClose}>
          Keep it
        </button>
      </div>
    </div>
  )
}

// What the user should know about a publication, under its state.
function noteOn(p, uploading, clock) {
  if (p.error) return p.error
  if (p.late) return 'More than a day late, so it was not posted by itself. Post it now or remove it.'
  if (wasLate(p)) return `Posted at ${clock(p.published_at)}, after its set time.`
  if (p.state === 'queued') {
    return p.platform === 'threads' ? 'This app posts it right after Instagram.' : 'This app posts it. Keep the PC on.'
  }
  if (p.state === 'uploading' && !uploading) return 'Not finished. If nothing is uploading it now, it was cut off.'
  if (p.state === 'uploaded') return 'It is there, but not public.'
  return null
}

// One platform of a post: its state, what to know, and what can be done.
function Publication({ channelKey, p, postAt, clock, title, form, uploading, onForm, onDone }) {
  const { busy, error, run } = useAction(onDone)
  const name = platformName(p.platform)
  const [tone, label] = stateOf(p)
  const free = !uploading
  const unsure = free && ['uploading', 'needs_check'].includes(p.state)
  const unsent = free && ['failed', 'queued'].includes(p.state)
  const note = noteOn(p, uploading, clock)
  const named = (action) => `${action}: ${title} on ${name}`

  return (
    <li className="on-platform">
      <span>{name}</span>
      <span className={`pill ${tone}`}>{label}</span>
      <div className="on-note">
        {p.publish_at && clock(p.publish_at) !== clock(postAt) && <p>At {clock(p.publish_at)}</p>}
        {note && <p className={p.state === 'failed' ? 'error' : undefined}>{note}</p>}
        {error && error !== p.error && <p className="error" role="alert">{error}</p>}
      </div>
      <div className="on-actions">
        {unsure && p.platform !== 'youtube' && (
          <button
            type="button"
            className="secondary small"
            disabled={busy}
            onClick={() => run(() => checkPost(channelKey, p), `Checked with ${name}.`)}
          >
            {busy ? 'Checking…' : 'Check now'}
          </button>
        )}
        {unsure && (
          <button type="button" className="secondary small" aria-expanded={form === 'resolve'} onClick={() => onForm('resolve')}>
            Resolve
          </button>
        )}
        {unsent && (p.state === 'failed' || p.late) && (
          <button
            type="button"
            className="secondary small"
            disabled={busy}
            onClick={() => run(() => retryPost(channelKey, p), `Sent to ${name}.`)}
          >
            {busy ? 'Sending…' : p.late ? 'Post now' : 'Try again'}
          </button>
        )}
        {free && p.state === 'queued' && (
          <IconButton
            icon="clock"
            label="Change time"
            name={named('Change time')}
            aria-expanded={form === 'time'}
            onClick={() => onForm('time')}
          />
        )}
        {unsent && (
          <IconButton
            icon="trash"
            label="Remove"
            name={named('Remove')}
            aria-expanded={form === 'remove'}
            onClick={() => onForm('remove')}
          />
        )}
        {p.platform === 'youtube' && p.remote_id && (
          <IconButton
            icon={form === 'edit' ? 'close' : 'pencil'}
            label={form === 'edit' ? 'Close' : 'Edit'}
            name={named(form === 'edit' ? 'Close' : 'Edit')}
            aria-expanded={form === 'edit'}
            onClick={() => onForm('edit')}
          />
        )}
        {p.link && <IconButton icon="external" label={`Open on ${name}`} name={named('Open')} href={p.link} />}
      </div>
    </li>
  )
}

// open: { row, form }, the one form that is open on the screen.
function Post({ channelKey, post, timeZone, open, uploading, onOpen, onSaved, onDone }) {
  const clock = (iso) =>
    format(iso, timeZone, { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
  const current = open && post.on.find((p) => rowKeyOf(p) === open.row)
  const shared = { channelKey, post: current, onClose: () => onOpen(null) }

  return (
    <li className="queue-item">
      <div className="queue-row">
        <div className="when">
          {post.publish_at ? (
            <>
              <strong>{format(post.publish_at, timeZone, { hour: '2-digit', minute: '2-digit' })}</strong>
              <span>{format(post.publish_at, timeZone, { weekday: 'short', day: '2-digit', month: 'short' })}</span>
            </>
          ) : (
            <span>No time set</span>
          )}
        </div>
        <div className="row-main">
          <strong>{post.title}</strong>
          {post.folder !== post.title && <span className="muted">{post.folder}</span>}
        </div>
        <ul className="platforms">
          {post.on.map((p) => (
            <Publication
              key={p.platform}
              channelKey={channelKey}
              p={p}
              postAt={post.publish_at}
              clock={clock}
              title={post.title}
              form={current === p ? open.form : null}
              uploading={uploading}
              onForm={(form) => onOpen(current === p && open.form === form ? null : { row: rowKeyOf(p), form })}
              onDone={onDone}
            />
          ))}
        </ul>
      </div>
      {current && open.form === 'edit' && (
        <VideoEditor {...shared} onSaved={(updated) => onSaved(current, updated)} />
      )}
      {current && open.form === 'resolve' && <Resolve key={open.row} {...shared} onDone={onDone} />}
      {current && open.form === 'time' && <ChangeTime key={open.row} {...shared} onDone={onDone} />}
      {current && open.form === 'remove' && <Remove key={open.row} {...shared} onDone={onDone} />}
    </li>
  )
}

const DAY = 24 * 60 * 60 * 1000

const dayIn = (date, timeZone) => new Intl.DateTimeFormat('en-CA', { timeZone }).format(date)
const addDays = (day, n) => new Date(Date.parse(day) + n * DAY).toISOString().slice(0, 10)
const mondayOf = (day) => addDays(day, -((new Date(day).getUTCDay() + 6) % 7))

function Week({ posts, timeZone }) {
  const [today] = useState(() => dayIn(new Date(), timeZone))
  const [monday, setMonday] = useState(() => mondayOf(today))
  const days = Array.from({ length: 7 }, (_, i) => addDays(monday, i))
  const label = (day, options) => format(day, 'UTC', options)
  const undated = posts.filter((p) => !p.publish_at).length

  return (
    <section aria-label="Week">
      <div className="week-head">
        <h2 aria-live="polite">
          {label(days[0], { day: 'numeric', month: 'short' })} to{' '}
          {label(days[6], { day: 'numeric', month: 'short', year: 'numeric' })}
        </h2>
        <div className="button-row">
          <IconButton icon="previous" label="Previous week" onClick={() => setMonday(addDays(monday, -7))} />
          <button type="button" className="secondary small" onClick={() => setMonday(mondayOf(today))}>
            This week
          </button>
          <IconButton icon="next" label="Next week" onClick={() => setMonday(addDays(monday, 7))} />
        </div>
      </div>
      <ol className="week">
        {days.map((day) => {
          const own = posts
            .filter((p) => p.publish_at && dayIn(new Date(p.publish_at), timeZone) === day)
            .sort((a, b) => time(a.publish_at) - time(b.publish_at))
          return (
            <li key={day} className={day === today ? 'today' : undefined} aria-current={day === today ? 'date' : undefined}>
              <h3>
                {label(day, { weekday: 'short' })} <span>{label(day, { day: 'numeric' })}</span>
              </h3>
              {own.map((p) => {
                const url = p.on.find((one) => one.link)?.link
                const Tag = url ? 'a' : 'div'
                const [tone, label] = stateOf(p.on.find(needsUser) ?? p.on.find(isAhead) ?? p.on[0])
                return (
                  <Tag
                    key={p.key}
                    className={`slot ${tone}`}
                    title={`${p.title} (${p.folder})`}
                    {...(url && { href: url, target: '_blank', rel: 'noreferrer' })}
                  >
                    <strong>{format(p.publish_at, timeZone, { hour: '2-digit', minute: '2-digit' })}</strong>
                    <span>{p.title}</span>
                    <small>{label}</small>
                    {(p.on.length > 1 || p.on[0].platform !== 'youtube') && (
                      <small>{platformList(p.on.map((one) => one.platform))}</small>
                    )}
                  </Tag>
                )
              })}
              {own.length === 0 && <p className="muted">Nothing</p>}
            </li>
          )
        })}
      </ol>
      {undated > 0 && (
        <p className="hint">
          {undated} post{undated === 1 ? ' has' : 's have'} no time set. See the list view.
        </p>
      )}
    </section>
  )
}

export default function Queue({ channel }) {
  const [queue, setQueue] = useState(null)
  const [checkedAt, setCheckedAt] = useState(null) // null: straight from the ledger
  const [loading, setLoading] = useState(false) // checking the platforms
  const [error, setError] = useState(null)
  const [savedNote, setSavedNote] = useState(null)
  const [problems, setProblems] = useState([]) // from the last upload
  const [open, setOpen] = useState(null) // { row, form }: the one open form
  const [view, setView] = useState('list') // 'list' | 'week'
  const [adding, setAdding] = useState(false)
  const [sending, setSending] = useState(false) // this page asked for the upload
  const [showAll, setShowAll] = useState(false)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [platform, setPlatform] = useState('')
  const uploading = sending || Boolean(queue?.uploading)
  const waiting = Boolean(queue?.publications.some((p) => p.state === 'queued'))
  const names = platformList(channel.platforms)
  const latest = useRef(0)

  const fetchQueue = useCallback(
    (refresh) => {
      const id = ++latest.current
      const ifLatest = (fn) => (value) => id === latest.current && fn(value)
      getPostQueue(channel.key, refresh)
        .then(
          ifLatest((res) => {
            setQueue(res)
            if (refresh) setCheckedAt(new Date())
            setError(null)
          }),
        )
        .catch(ifLatest((err) => setError(err.message)))
        .finally(ifLatest(() => setLoading(false)))
    },
    [channel.key],
  )

  useEffect(() => {
    fetchQueue(false)
  }, [fetchQueue])

  // The server keeps uploading if this page is closed, and sends waiting posts at their time.
  useEffect(() => {
    if (!uploading && !waiting) return undefined
    const timer = setInterval(() => fetchQueue(false), uploading ? POLL_MS : WAITING_POLL_MS)
    return () => clearInterval(timer)
  }, [uploading, waiting, fetchQueue])

  function handleUploaded(result) {
    setSending(false)
    fetchQueue(false)
    if (!result) return
    setAdding(false)
    if (result.scheduled > 0) setSavedNote(`Scheduled ${result.scheduled} upload${result.scheduled === 1 ? '' : 's'}.`)
    setProblems(result.problems)
  }

  function handleDone(note) {
    setOpen(null)
    setSavedNote(note)
    fetchQueue(false)
  }

  function handleCheck() {
    setLoading(true)
    setError(null)
    setSavedNote(null)
    fetchQueue(true)
  }

  function handleSaved(post, updated) {
    setQueue((current) =>
      current
        ? {
            ...current,
            publications: current.publications.map((p) =>
              p.post_key === post.post_key && p.platform === post.platform
                ? { ...p, title: updated.title, publish_at: updated.publish_at ?? p.publish_at }
                : p,
            ),
          }
        : current,
    )
    setOpen(null)
    setSavedNote(`Updated “${updated.title}” on YouTube.`)
  }

  const all = groupPosts(queue?.publications ?? [])
  const filtering = Boolean(search.trim() || status || platform)
  const isOpen = (post) => post.on.some((p) => rowKeyOf(p) === open?.row)
  const posts = all.filter(
    (post) =>
      isOpen(post) || // never close a half-written form
      ((!status || STATUS[status].test(post)) &&
        (!platform || byPlatform[platform].test(post)) &&
        matches(search, [post.title, post.key, ...post.on.map((p) => p.remote_id)])),
  )
  const groups = GROUPS.map((g) => ({
    ...g,
    posts: posts
      .filter(g.test)
      .sort((a, b) => (g.newestFirst ? -1 : 1) * (time(a.publish_at) - time(b.publish_at))),
  })).filter((g) => g.posts.length > 0)

  return (
    <>
      <PageHeader
        title="Queue"
        actions={
          <>
            {(all.length > 0 || (!queue && !error)) && (
              <Segmented
                legend="View"
                name={`queue-view-${channel.key}`}
                value={view}
                onChange={setView}
                options={[
                  { value: 'list', label: 'List' },
                  { value: 'week', label: 'Week' },
                ]}
              />
            )}
            <IconButton
              icon="refresh"
              label={loading ? 'Checking…' : `Check ${names}`}
              aria-busy={loading}
              disabled={loading || uploading}
              onClick={handleCheck}
            />
            {!adding && (
              <button
                type="button"
                className="primary with-icon"
                onClick={() => {
                  setAdding(true)
                  setSavedNote(null)
                  setProblems([])
                }}
              >
                <Icon name="plus" />
                Add posts
              </button>
            )}
          </>
        }
      >
        What the channel has scheduled and published from this app, on each platform. You see what was last saved on this
        computer until you check with {names}.
      </PageHeader>

      {queue && (
        <p className="hint lead-hint" role="status">
          {checkedAt
            ? `Checked with ${names} at ${checkedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
            : `Not checked with ${names} yet`}
          {` · Times in ${queue.timezone}`}
        </p>
      )}

      {error && <Notice tone="error">{error}</Notice>}
      {uploading && (
        <Notice tone="warning">
          Uploading posts. This goes on if you leave this page, but not if you stop the app.
        </Notice>
      )}
      {savedNote && <Notice tone="success">{savedNote}</Notice>}
      {problems.length > 0 && (
        <Notice tone="error">
          {problems.map((p) => (
            <p key={p}>{p}</p>
          ))}
        </Notice>
      )}

      {adding && (
        <AddPosts
          channel={channel}
          uploading={uploading}
          formatTime={(iso) =>
            format(iso, channel.timezone, { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
          }
          onUploading={() => {
            setSending(true)
            setSavedNote(null)
            setProblems([])
          }}
          onDone={handleUploaded}
          onClose={() => setAdding(false)}
        />
      )}

      {!queue && !error && <QueueSkeleton />}

      {queue && all.length === 0 && !adding && (
        <Empty icon="queue" title="Nothing queued yet">
          <p>
            Press Add posts to schedule videos from this channel&apos;s folder. See <a href="/help/queue">how it works</a>.
          </p>
        </Empty>
      )}

      {all.length > 0 && (
        <Filters
          id={`queue-${channel.key}`}
          noun="posts"
          searchInfo="Finds posts with all these words in the title or folder name. A YouTube link or video ID works too."
          search={search}
          onSearch={setSearch}
          shown={posts.length}
          total={all.length}
          choices={[
            {
              label: 'Status',
              info: 'Needs attention is every post that failed, is not confirmed, is still uploading or is over a day late.',
              value: status,
              onChange: setStatus,
              options: countOptions('All', STATUS, all),
            },
            {
              label: 'Platform',
              info: 'Posts that go to this platform. Their other platforms are still shown.',
              value: platform,
              onChange: setPlatform,
              options: countOptions('All', byPlatform, all),
            },
          ]}
        />
      )}

      {posts.length > 0 && view === 'week' && <Week posts={posts} timeZone={queue.timezone} />}

      {view === 'list' && groups.map((g) => (
        <section key={g.title} className="queue-group">
          <h2>
            {g.title} <span className="count">{g.posts.length}</span>
          </h2>
          <LazyRows
            items={g.title === 'Published' && !showAll && !filtering ? g.posts.slice(0, PUBLISHED_SHOWN) : g.posts}
            openIndex={g.posts.findIndex(isOpen)}
          >
            {(post) => (
              <Post
                key={post.key}
                channelKey={channel.key}
                post={post}
                timeZone={queue.timezone}
                open={isOpen(post) ? open : null}
                uploading={uploading}
                onOpen={(next) => {
                  setSavedNote(null)
                  setOpen(next)
                }}
                onSaved={handleSaved}
                onDone={handleDone}
              />
            )}
          </LazyRows>
          {g.title === 'Published' && !showAll && !filtering && g.posts.length > PUBLISHED_SHOWN && (
            <button type="button" className="link" onClick={() => setShowAll(true)}>
              Show all {g.posts.length}
            </button>
          )}
        </section>
      ))}
    </>
  )
}
