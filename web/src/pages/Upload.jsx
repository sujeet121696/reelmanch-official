import { Fragment, useEffect, useRef, useState } from 'react'
import { uploadVideo } from '../api'
import Field from '../Field'
import Icon from '../icons'
import Info from '../Info'
import { PLATFORMS, nameList, platformList, platformName } from '../platforms'
import { Choice, IconButton, Notice, PageHeader, Segmented } from '../ui'
import {
  CaptionField,
  CategoryField,
  DescriptionField,
  LanguageField,
  PaidPromotionField,
  TagsField,
  ThreadsField,
  TitleField,
  categoryName,
  languageName,
} from '../videoFields'
import Collaborators, { FACEBOOK_MAX, NOBODY, invitations } from './Collaborators'
import SuggestDetails from './SuggestDetails'
import { Done, DoneSeveral, longDate } from './UploadResults'
import {
  AddVideos,
  DoesNotFit,
  VideoList,
  newVideo,
  sameFile,
  useObjectUrl,
  useProblems,
  videoName,
} from './UploadVideos'

const PRIVACY = {
  private: { label: 'Private', hint: 'Only you can see it.' },
  unlisted: { label: 'Unlisted', hint: 'Anyone with the link can see it.' },
  public: { label: 'Public', hint: 'Everyone can see it on YouTube as soon as it is processed.' },
}

const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone

function fileSize(bytes) {
  const mb = bytes / 1024 / 1024
  if (mb < 1) return `${Math.ceil(bytes / 1024)} KB`
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(1)} MB`
}

const isPast = (value) => new Date(value) <= new Date()

// Some containers (.mkv) have no type in some browsers, so only refuse a known wrong one.
const isKind = (file, kind) => !file.type || file.type.startsWith(`${kind}/`)
const notKind = (files, kind) =>
  files.map((f) => `${f.name} is not ${kind === 'image' ? 'an image' : 'a video'}.`).join(' ')

// onFile gets the picked file, or null. With onFiles, several can be picked at once and go there.
function FileDrop({ id, kind, icon, name, file, onFile, onFiles, prompt, disabled }) {
  const [over, setOver] = useState(false)
  const [problem, setProblem] = useState(null)

  function take(fileList) {
    const files = onFiles ? [...fileList] : [...fileList].slice(0, 1)
    if (files.length === 0) return
    const wrong = files.filter((f) => !isKind(f, kind))
    setProblem(wrong.length > 0 ? notKind(wrong, kind) : null)
    const right = files.filter((f) => !wrong.includes(f))
    if (right.length > 1) onFiles(right)
    else if (right.length === 1) onFile(right[0])
  }

  return (
    <>
      <div
        className={`drop ${kind} ${over ? 'over' : ''} ${file ? 'filled' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          if (!disabled) setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          if (!disabled) take(e.dataTransfer.files)
        }}
      >
        <Icon name={icon} />
        <label htmlFor={id}>
          {file ? (
            <>
              <strong>{file.name}</strong>
              <span>
                {name}, {fileSize(file.size)}. Choose or drop another to replace it.
              </span>
            </>
          ) : (
            prompt
          )}
        </label>
        <input
          id={id}
          type="file"
          accept={`${kind}/*`}
          multiple={Boolean(onFiles)}
          onChange={(e) => {
            take(e.target.files)
            e.target.value = '' // so the same file can be picked again after removing it
          }}
        />
        {file && (
          <IconButton icon="trash" label="Remove" name={`Remove ${file.name}`} onClick={() => onFile(null)} />
        )}
      </div>
      {problem && <Notice tone="error">{problem}</Notice>}
    </>
  )
}

// One place the video can go. A platform that isn't connected can't be ticked.
function PlatformTile({ platform, account, detail, misfit, checked, onChange }) {
  if (!account) {
    return (
      <div className="tile off">
        <span>
          <strong>{platformName(platform)}</strong>
          <small>
            Not connected. <a href="/admin">Set it up in Admin</a>
          </small>
        </span>
      </div>
    )
  }
  return (
    <label className="tile">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <strong>{platformName(platform)}</strong>
        <small>{account}</small>
        <small>{detail}</small>
        {misfit && <span className="pill danger">Doesn&apos;t fit</span>}
      </span>
    </label>
  )
}

// Another of the user's channels, for the same video. places: the ticked platforms it can take.
function ChannelTile({ channel, places, ticked, checked, onChange }) {
  if (places.length === 0) {
    return (
      <div className="tile off">
        <span>
          <strong>{channel.display_name}</strong>
          <small>
            Not connected to {platformList(ticked)}. <a href="/admin">Set it up in Admin</a>
          </small>
        </span>
      </div>
    )
  }
  return (
    <label className="tile">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <strong>{channel.display_name}</strong>
        <small>{platformList(places)}</small>
      </span>
    </label>
  )
}

// What is usually the same for every video on a channel. Each channel keeps its own, and after an
// upload they are remembered for the next visit.
const DETAILS_KEY = 'creator-ops-upload-details'
const DEFAULT_DETAILS = { categoryId: '24', playlistId: '', videoLanguage: '', metadataLanguage: '' }

function savedDetails() {
  try {
    return JSON.parse(localStorage.getItem(DETAILS_KEY)) ?? {}
  } catch {
    return {}
  }
}

function saveDetails(channelKey, details) {
  try {
    localStorage.setItem(DETAILS_KEY, JSON.stringify({ ...savedDetails(), [channelKey]: details }))
  } catch {
    // storage unavailable: they still apply for this visit
  }
}

export default function Upload({ active, channel, channels, onBusy }) {
  // What is said about a video is in its own object, so nothing can end up on another one.
  const [videos, setVideos] = useState(() => [newVideo()])
  const [currentId, setCurrentId] = useState(null) // the one the form shows
  const video = videos.find((v) => v.id === currentId) ?? videos[0]
  const several = videos.length > 1
  const [listNote, setListNote] = useState(null) // about files that were not added

  const change = (id, changes) =>
    setVideos((all) =>
      all.map((v) => (v.id === id ? { ...v, error: null, ...('file' in changes && { repeated: false }), ...changes } : v)),
    )
  const setOf = (name) => (value) => change(video.id, { [name]: value })
  const { title, description, tags, caption, threadsText, metaFile, thumbnail } = video
  const videoUrl = useObjectUrl(video.file)
  const thumbnailUrl = useObjectUrl(thumbnail)

  // The rest is the same for all of them.
  const [privacy, setPrivacy] = useState('private')
  const [allDetails, setAllDetails] = useState(savedDetails) // channel key -> its details
  const [when, setWhen] = useState('now') // 'now' | 'schedule'
  const [picks, setPicks] = useState({}) // channel key -> platforms; only YouTube unless ticked
  const [alsoOn, setAlsoOn] = useState({}) // channel key -> keys of the other channels ticked for it

  const details = { ...DEFAULT_DETAILS, ...allDetails[channel.key] }
  const { categoryId, playlistId, videoLanguage, metadataLanguage } = details
  const setDetail = (name) => (value) =>
    setAllDetails((all) => ({ ...all, [channel.key]: { ...details, [name]: value } }))

  const accounts = {
    youtube: channel.display_name,
    facebook: channel.meta?.page_name,
    instagram: channel.meta?.has_instagram && (channel.meta.instagram_name ? `@${channel.meta.instagram_name}` : 'Linked account'),
    threads: channel.platforms.includes('threads') && (channel.threads.username ? `@${channel.threads.username}` : 'Connected'),
  }
  const picked = picks[channel.key] ?? ['youtube']
  const platforms = Object.keys(PLATFORMS).filter((p) => picked.includes(p) && accounts[p])
  // Threads copies the video from Instagram, so it is never ticked alone.
  const setPicked = (platform, on) => {
    const changed = { threads: on, instagram: !on }[platform] ? ['instagram', 'threads'] : [platform]
    const others = picked.filter((p) => !changed.includes(p))
    setPicks({ ...picks, [channel.key]: on ? [...others, ...changed] : others })
  }
  const metaPlatforms = platforms.filter((p) => p !== 'youtube')
  const toYouTube = platforms.includes('youtube')
  const toMeta = metaPlatforms.length > 0
  const toInstagram = platforms.includes('instagram')
  const toThreads = platforms.includes('threads')
  // Nothing goes to another channel unless it is ticked here, for this video.
  const others = channels.filter((c) => c.key !== channel.key)
  const placesOn = (c) => platforms.filter((p) => (p === 'youtube' ? c.signed_in : c.platforms.includes(p)))
  const tickedOthers = alsoOn[channel.key] ?? []
  const also = others.filter((c) => tickedOthers.includes(c.key) && placesOn(c).length > 0)
  const wantedFor = (v) => v.collaborators[channel.key] ?? NOBODY
  const invitedFor = (v) => invitations({ channel, others, also, platforms, wanted: wantedFor(v) })
  const problemsOf = useProblems(videos.map((v) => v.metaFile ?? v.file))
  const misfits = videos
    .map((v) => {
      const problems = problemsOf(v.metaFile ?? v.file)
      const refused = metaPlatforms.filter((p) => problems[p]?.length > 0)
      return { video: v, refused, reasons: [...new Set(refused.flatMap((p) => problems[p]))] }
    })
    .filter((m) => m.refused.length > 0)

  const [status, setStatus] = useState('idle') // idle | uploading | done | error
  const [targetName, setTargetName] = useState(null) // the channel of the last upload
  const [run, setRun] = useState(null) // { now: id, finished: { id: 'sent' | 'failed' }, total }
  const [stopping, setStopping] = useState(false)
  const stop = useRef(false)
  const [outcomes, setOutcomes] = useState([]) // [{ video, result, error, repeated }]
  const [error, setError] = useState(null)

  const player = useRef(null)

  const uploading = status === 'uploading'
  const scheduling = when === 'schedule'

  useEffect(() => {
    if (!active) player.current?.pause()
  }, [active])

  useEffect(() => {
    onBusy(uploading)
    if (!uploading) return undefined
    const warn = (e) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [uploading, onBusy])

  // A file dropped beside a drop area would make the browser leave this page and open it.
  useEffect(() => {
    const ignore = (e) => e.preventDefault()
    window.addEventListener('dragover', ignore)
    window.addEventListener('drop', ignore)
    return () => {
      window.removeEventListener('dragover', ignore)
      window.removeEventListener('drop', ignore)
    }
  }, [])

  // Files picked together, or added to the ones already here. The first fills an empty form.
  function addFiles(files) {
    const skipped = []
    const added = []
    for (const file of files) {
      if (!isKind(file, 'video')) skipped.push(notKind([file], 'video'))
      else if ([...videos.map((v) => v.file), ...added].some((f) => sameFile(f, file))) {
        skipped.push(`${file.name} is already in the list.`)
      } else added.push(file)
    }
    setListNote(skipped.join(' ') || null)
    const empty = videos.find((v) => !v.file)
    const rest = empty ? added.slice(1) : added
    setVideos([
      ...videos.map((v) => (v === empty && added[0] ? { ...v, file: added[0] } : v)),
      ...rest.map((file) => newVideo({ file })),
    ])
  }

  function setFile(file) {
    if (file && videos.some((v) => v !== video && sameFile(v.file, file))) {
      setListNote(`${file.name} is already in the list.`)
      return
    }
    setListNote(null)
    if (!file && several) removeVideo(video.id)
    else change(video.id, { file })
  }

  function removeVideo(id) {
    setListNote(null)
    setError(null)
    const at = videos.findIndex((v) => v.id === id)
    const left = videos.filter((v) => v.id !== id)
    if (id === video.id) setCurrentId((left[at] ?? left[at - 1]).id)
    setVideos(left)
  }

  // What still stops this video from being sent, or null.
  function problemWith(v) {
    if (!v.file) return 'Choose a video file first.'
    if (!v.title.trim()) return 'It needs a title.'
    const misfit = misfits.find((m) => m.video === v)
    if (misfit) return `This video doesn't fit ${platformList(misfit.refused)}. Fix the file, or untick it.`
    const { problem } = invitedFor(v)
    if (problem) return problem
    if (!scheduling) return null
    if (!v.scheduleAt) return 'Pick a date and time to schedule for.'
    if (isPast(v.scheduleAt)) return 'The publish time has already passed. Pick a later one.'
    const twin = videos.find((other) => other !== v && other.scheduleAt === v.scheduleAt)
    return twin ? `It has the same time as ${videoName(twin)}. Pick another one.` : null
  }

  function formFor(v, again) {
    const invited = invitedFor(v)
    const formData = new FormData()
    formData.append('channel_key', channel.key)
    formData.append('title', v.title)
    for (const platform of platforms) formData.append('platforms', platform)
    formData.append('description', v.description)
    if (toInstagram) formData.append('caption', v.caption)
    if (toThreads) formData.append('threads_text', v.threadsText)
    for (const name of invited.instagram) formData.append('instagram_collaborators', name)
    for (const page of invited.facebook) formData.append('facebook_collaborators', page)
    if (also.length > 0) {
      const places = also.map((c) => ({ channel_key: c.key, platforms: placesOn(c) }))
      formData.append('also', JSON.stringify(places))
    }
    if (again) formData.append('again', true)
    formData.append('tags', v.tags)
    formData.append('category_id', categoryId)
    formData.append('privacy_status', privacy)
    formData.append('playlist_id', playlistId)
    if (v.relatedVideoId) formData.append('related_video_id', v.relatedVideoId)
    formData.append('has_paid_promotion', v.hasPaidPromotion)
    formData.append('contains_synthetic_media', v.containsSyntheticMedia)
    formData.append('made_for_kids', v.madeForKids)
    if (videoLanguage) formData.append('default_audio_language', videoLanguage)
    if (metadataLanguage) formData.append('default_language', metadataLanguage)
    formData.append('video', v.file)
    if (v.metaFile && toMeta) formData.append('meta_video', v.metaFile)
    if (v.thumbnail) formData.append('thumbnail', v.thumbnail)
    // scheduleAt is a <input type="datetime-local"> value with no timezone (interpreted as the
    // browser's local time) — convert to an unambiguous UTC ISO string before sending.
    if (scheduling) formData.append('publish_at', new Date(v.scheduleAt).toISOString())
    return formData
  }

  // again: only the ones the server said it already has, on the user's word.
  async function send(again) {
    if (platforms.length === 0) {
      setError('Tick at least one platform to post to.')
      return
    }
    // All of them are checked before the first one goes out.
    const batch = again ? videos.filter((v) => v.repeated) : videos
    const unready = batch.find(problemWith)
    if (unready) {
      setCurrentId(unready.id)
      setError(`${several ? `${videoName(unready)}: ` : ''}${problemWith(unready)}`)
      return
    }
    const invites = batch.reduce((sum, v) => sum + invitedFor(v).facebook.length, 0)
    if (invites > FACEBOOK_MAX) {
      setError(`Facebook allows ${FACEBOOK_MAX} invitations a day, and these videos have ${invites} together.`)
      return
    }

    setStatus('uploading')
    setTargetName(nameList([channel, ...also].map((c) => c.display_name)))
    setError(null)
    setListNote(null)
    stop.current = false
    setStopping(false)

    // One at a time, each in a request of its own: a failure leaves the others alone.
    const found = new Map()
    const finished = {}
    for (const v of batch) {
      if (stop.current) break
      setRun({ now: v.id, finished: { ...finished }, total: batch.length })
      try {
        found.set(v.id, { result: await uploadVideo(formFor(v, again)), error: null, repeated: false })
        finished[v.id] = 'sent'
      } catch (err) {
        found.set(v.id, {
          error: err.unreachable
            ? "Lost contact with the app's server during the upload. The video may still have been posted: look in the Queue before you try again, or it could go up twice."
            : err.message,
          repeated: err.status === 409,
        })
        finished[v.id] = 'failed'
        if (err.unreachable) break // the others would fail too
      }
    }
    setRun(null)
    if (Object.values(finished).includes('sent')) saveDetails(channel.key, details)
    const all = videos.map((v) => ({ video: v, ...found.get(v.id) }))
    if (!several && !all[0].result) {
      const { error: why, repeated } = all[0]
      change(video.id, { repeated })
      setError(why)
      setStatus('error')
      return
    }
    setOutcomes(all)
    setStatus('done')
  }

  function handleSubmit(e) {
    e.preventDefault()
    send(false)
  }

  // Keeps the videos that weren't sent as they were, each with the reason.
  function handleBack() {
    const left = outcomes.filter((o) => !o.result)
    setVideos(left.map((o) => ({ ...o.video, error: o.error ?? null, repeated: o.repeated ?? o.video.repeated })))
    setCurrentId(left[0].video.id)
    setError(left.length === 1 ? (left[0].error ?? null) : null) // several show theirs in the list
    setOutcomes([])
    setStatus('idle')
  }

  // Clears what belongs to the videos just sent, every tick but YouTube's and the other channels; keeps what is
  // usually the same for the next one (category, playlist, languages, and after a single video its description and
  // tags). Privacy goes back to the safe default.
  function handleReset() {
    setVideos([newVideo(several ? {} : { description, tags })])
    setCurrentId(null)
    setPicks({})
    setAlsoOn({})
    setWhen('now')
    setPrivacy('private')
    setOutcomes([])
    setListNote(null)
    setStatus('idle')
  }

  const header = (
    <PageHeader title="Upload">
      Send one or more finished videos to YouTube, Facebook, Instagram and Threads, now or at a set time. On YouTube
      they stay private unless you change that. The others have no private option.
    </PageHeader>
  )

  if (status === 'done') {
    return (
      <>
        {header}
        {several ? (
          <DoneSeveral outcomes={outcomes} onBack={handleBack} onReset={handleReset} />
        ) : (
          <Done result={outcomes[0].result} onReset={handleReset} />
        )}
      </>
    )
  }

  let outcome = 'Tick a platform to post to.'
  if (scheduling && platforms.length > 0) {
    outcome = video.scheduleAt ? `Goes public on ${longDate(video.scheduleAt)}.` : 'Pick a time. Nobody sees the video before then.'
    if (several) outcome = 'Each video goes public at its own time. Nobody sees it before then.'
  } else if (toMeta) {
    outcome = `Everyone can see ${several ? 'all of them' : 'it'} on ${platformList(metaPlatforms)} right away. There is no private option.`
  } else if (toYouTube) {
    outcome = several ? `${PRIVACY[privacy].label} on YouTube, all ${videos.length} videos.` : PRIVACY[privacy].hint
  }
  const goesPublic = !scheduling && (toMeta || (toYouTube && privacy === 'public'))
  const visibility = (platform) => {
    if (scheduling) return 'Public at that time'
    return platform === 'youtube' ? PRIVACY[privacy].label : 'Public now'
  }
  const places = platforms.length > 1 && `${platforms.length} platforms`
  const where = also.length > 0 ? `${also.length + 1} channels` : places
  const what = several ? ` ${videos.length} videos` : ''
  const buttonText = `${scheduling ? 'Schedule' : 'Upload'}${what}${where ? ` ${scheduling ? 'on' : 'to'} ${where}` : ''}`
  const running = run && videos.find((v) => v.id === run.now)
  const runAt = run && Object.keys(run.finished).length + 1
  const repeated = videos.filter((v) => v.repeated)

  const rows = videos.map((v) => {
    const missing = platforms.length > 0 ? problemWith(v) : null
    const { names } = invitedFor(v)
    return {
      video: v,
      state: run?.now === v.id ? 'uploading' : (run?.finished[v.id] ?? (v.error ? 'failed' : missing ? 'missing' : 'ready')),
      problem: v.error ?? missing,
      facts: [
        scheduling && v.scheduleAt && longDate(v.scheduleAt),
        !v.description.trim() && 'No description',
        v.containsSyntheticMedia && 'AI label',
        toYouTube && v.hasPaidPromotion && 'Paid promotion',
        toYouTube && v.madeForKids && 'Made for kids',
        names.length > 0 && `Invites ${names.join(', ')}`,
      ].filter(Boolean),
    }
  })
  // Which video a part of the form is about, when there are several.
  const about = several && (
    <p className="hint about-video">
      Video {videos.indexOf(video) + 1} of {videos.length}: <strong>{videoName(video)}</strong>
    </p>
  )
  const forAll = several && <span className="pill">All {videos.length} videos</span>
  // Instagram and Threads have a text of their own, so these matter there only if they are alone.
  const withTitle = platforms.filter((p) => !['instagram', 'threads'].includes(p))
  const textOn = platformList(withTitle.length > 0 ? withTitle : platforms) || undefined

  return (
    <>
      {header}
      <form className="split upload-layout" onSubmit={handleSubmit}>
        <fieldset className="split-main sections steps" disabled={uploading}>
          {several && (
            <VideoList
              rows={rows}
              currentId={video.id}
              onOpen={setCurrentId}
              onRemove={removeVideo}
              onFiles={addFiles}
              disabled={uploading}
            />
          )}
          <section className="panel">
            <h2>Files</h2>
            {about}
            <div className="field-pair files" key={video.id}>
              <div>
                <FileDrop
                  id="video"
                  kind="video"
                  icon="film"
                  name="Video"
                  file={video.file}
                  onFile={setFile}
                  onFiles={addFiles}
                  disabled={uploading}
                  prompt={
                    <>
                      <strong>Choose video files</strong>
                      <span>or drop them here, one or more</span>
                    </>
                  }
                />
              </div>
              <div>
                <FileDrop
                  id="thumbnail"
                  kind="image"
                  icon="image"
                  name="Thumbnail"
                  file={thumbnail}
                  onFile={setOf('thumbnail')}
                  disabled={uploading}
                  prompt={
                    <>
                      <strong>Choose a thumbnail (optional)</strong>
                      <span>or drop it here. Only YouTube uses it.</span>
                    </>
                  }
                />
              </div>
            </div>
            {listNote && <Notice tone="warning">{listNote}</Notice>}
            {!several && video.file && (
              <div className="button-row">
                <AddVideos onFiles={addFiles} disabled={uploading} />
              </div>
            )}
          </section>

          <section className="panel">
            <h2>Post to {forAll}</h2>
            <fieldset className="tiles" aria-label="Post to">
              {Object.keys(PLATFORMS).map((p) => (
                <PlatformTile
                  key={p}
                  platform={p}
                  account={accounts[p]}
                  detail={{ youtube: 'Video or Short', threads: 'Copies the Instagram post' }[p] ?? 'Reel'}
                  misfit={misfits.some((m) => m.refused.includes(p))}
                  checked={platforms.includes(p)}
                  onChange={(on) => setPicked(p, on)}
                />
              ))}
            </fieldset>
            {others.length > 0 && platforms.length > 0 && (
              <>
                <div className="with-info">
                  <h3>Also post on (optional)</h3>
                  <Info label="posting on other channels">
                    Each ticked channel gets a post of its own with the same video, text and time, on the platforms
                    listed there. The playlist and the collaborators are only for {channel.display_name}.
                  </Info>
                </div>
                <fieldset className="tiles" aria-label="Also post on">
                  {others.map((c) => (
                    <ChannelTile
                      key={c.key}
                      channel={c}
                      places={placesOn(c)}
                      ticked={platforms}
                      checked={also.includes(c)}
                      onChange={(on) =>
                        setAlsoOn({
                          ...alsoOn,
                          [channel.key]: on ? [...tickedOthers, c.key] : tickedOthers.filter((k) => k !== c.key),
                        })
                      }
                    />
                  ))}
                </fieldset>
              </>
            )}
            <DoesNotFit rows={misfits} several={several} />
            {toMeta && (
              <div className="files" key={video.id}>
                <div>
                  <FileDrop
                    id="meta-video"
                    kind="video"
                    icon="film"
                    name={`For ${platformList(metaPlatforms)}`}
                    file={metaFile}
                    onFile={setOf('metaFile')}
                    disabled={uploading}
                    prompt={
                      <>
                        <strong>Copy without music (optional)</strong>
                        <span>
                          Used for {platformList(metaPlatforms)} in place of {several ? video.file?.name : 'the video above'}
                        </span>
                      </>
                    }
                  />
                </div>
                {!metaFile && video.file && (
                  <p className="hint">
                    Without it, {platformList(metaPlatforms)} {metaPlatforms.length > 1 ? 'get' : 'gets'} {several ? video.file.name : 'the video above'}
                    with its sound. Music you may use on YouTube is not always allowed there.
                  </p>
                )}
              </div>
            )}
          </section>

          {(toInstagram || platforms.includes('facebook')) && (
            <Collaborators
              key={video.id}
              about={about}
              channel={channel}
              others={others}
              also={also}
              platforms={platforms}
              wanted={wantedFor(video)}
              onChange={(next) => change(video.id, { collaborators: { ...video.collaborators, [channel.key]: next } })}
            />
          )}

          <section className="panel">
            <h2>Details</h2>
            {about}
            {/* One for each video, so notes, files and drafts for one never reach another. */}
            {videos.map((v) => (
              <div key={v.id} hidden={v !== video}>
                <SuggestDetails replaces={Boolean(v.title || v.description || v.tags)} onUse={(draft) => change(v.id, draft)} />
              </div>
            ))}
            <Fragment key={video.id}>
              <TitleField id="title" value={title} onChange={setOf('title')} on={textOn} />
              <DescriptionField id="description" value={description} onChange={setOf('description')} on={textOn} />
              {toInstagram && (
                <CaptionField id="caption" value={caption} onChange={setOf('caption')} fallback={description.trim() || title} />
              )}
              {toThreads && (
                <ThreadsField
                  id="threads-text"
                  value={threadsText}
                  onChange={setOf('threadsText')}
                  caption={caption.trim() || description.trim() || title}
                  title={title}
                />
              )}
              <Choice
                label="Realistic altered or synthetic content"
                info="A real person appearing to say or do something they didn't, altered real footage, or a realistic scene that didn't happen. Adds the AI label on YouTube, Facebook and Instagram, but not on Threads. Leave unchecked for stylized or cartoon AI content."
                checked={video.containsSyntheticMedia}
                onChange={setOf('containsSyntheticMedia')}
              />
            </Fragment>
          </section>

          {toYouTube && (
            <section className="panel">
              <h2>Only for YouTube</h2>
              {about}
              <TagsField key={video.id} id="tags" value={tags} onChange={setOf('tags')} />
              <PaidPromotionField checked={video.hasPaidPromotion} onChange={setOf('hasPaidPromotion')} />
              <Choice
                label="Made for kids"
                info="YouTube asks this for every video. Leave unchecked if it isn't made for children."
                checked={video.madeForKids}
                onChange={setOf('madeForKids')}
              />
              <details className="more">
                <summary>Category, playlist and language {forAll}</summary>
                <CategoryField id="category" value={categoryId} onChange={setDetail('categoryId')} />
                <div className="field-pair">
                  <Field
                    label="Playlist ID (optional)"
                    htmlFor="playlist"
                    info="Adds the video to this playlist after the upload. The ID is the part after list= in the playlist's address."
                  >
                    <input id="playlist" type="text" value={playlistId} onChange={(e) => setDetail('playlistId')(e.target.value)} />
                  </Field>
                  <Field
                    label={several ? 'Related video (this video only)' : 'Related video (optional)'}
                    htmlFor="related-video"
                    info="Another of your videos. Its link goes at the top of the description, for example from a Short to its full episode. Cards and end screens can only be set in YouTube Studio."
                  >
                    <input
                      key={video.id}
                      id="related-video"
                      type="text"
                      placeholder="URL or ID"
                      value={video.relatedVideoId}
                      onChange={(e) => setOf('relatedVideoId')(e.target.value)}
                    />
                  </Field>
                </div>
                <div className="field-pair">
                  <LanguageField
                    id="video-language"
                    label="Spoken language"
                    info="The language spoken in the video."
                    value={videoLanguage}
                    onChange={setDetail('videoLanguage')}
                  />
                  <LanguageField
                    id="metadata-language"
                    label="Title and description language"
                    info="The language the title and description are written in."
                    value={metadataLanguage}
                    onChange={setDetail('metadataLanguage')}
                  />
                </div>
              </details>
            </section>
          )}

          <section className="panel">
            <h2>When and who can see it {forAll}</h2>
            <Segmented
              legend="When"
              name="when"
              value={when}
              onChange={setWhen}
              options={[
                { value: 'now', label: 'Publish now' },
                { value: 'schedule', label: 'Schedule for later' },
              ]}
            />
            {scheduling ? (
              videos.map((v) => (
                <Field
                  key={v.id}
                  label={several ? `Publish at: ${videoName(v)}` : 'Publish at'}
                  htmlFor={`schedule-at-${v.id}`}
                  info={`Your local time (${timeZone}). At least 15 minutes from now, and a different time for each video. Nobody sees the video before then.`}
                >
                  <input
                    id={`schedule-at-${v.id}`}
                    type="datetime-local"
                    value={v.scheduleAt}
                    onChange={(e) => change(v.id, { scheduleAt: e.target.value })}
                  />
                </Field>
              ))
            ) : toYouTube && (
              <Segmented
                legend={toMeta ? 'Privacy on YouTube' : 'Privacy'}
                name="privacy"
                value={privacy}
                onChange={setPrivacy}
                options={Object.entries(PRIVACY).map(([value, { label }]) => ({ value, label }))}
              />
            )}
            {scheduling && toInstagram && (
              <Notice tone="warning">
                <p>
                  {toThreads ? 'Instagram and Threads' : 'Instagram'} can&apos;t hold a post for later, so this app posts it. Keep the app open and the PC on until
                  then, or turn on posting while it is closed in <a href="/admin">Admin</a>.
                </p>
              </Notice>
            )}
          </section>
        </fieldset>

        <aside className="split-side summary" aria-label="Upload summary">
          <div className="panel">
            <div className="stage">
              {videoUrl ? (
                <video ref={player} src={videoUrl} poster={thumbnailUrl ?? undefined} controls preload="metadata" />
              ) : (
                <Icon name="film" />
              )}
            </div>
            <p className="summary-title">{title || <span className="muted">No title yet</span>}</p>
            {about}
            <dl className="facts">
              <dt>Channel</dt>
              <dd>{uploading ? targetName : channel.display_name}</dd>
              {platforms.map((p) => (
                <Fragment key={p}>
                  <dt>{platformName(p)}</dt>
                  <dd>{visibility(p)}</dd>
                </Fragment>
              ))}
              {also.map((c) => (
                <Fragment key={c.key}>
                  <dt>Also on</dt>
                  <dd>
                    {c.display_name}: {platformList(placesOn(c))}
                  </dd>
                </Fragment>
              ))}
              {!several && invitedFor(video).names.length > 0 && (
                <>
                  <dt>Invited</dt>
                  <dd>{invitedFor(video).names.join(', ')}</dd>
                </>
              )}
              {toYouTube && (
                <>
                  <dt>Category</dt>
                  <dd>{categoryName(categoryId)}</dd>
                </>
              )}
              {toYouTube && playlistId && (
                <>
                  <dt>Playlist</dt>
                  <dd>{playlistId}</dd>
                </>
              )}
              {toYouTube && videoLanguage && (
                <>
                  <dt>Language</dt>
                  <dd>{languageName(videoLanguage)}</dd>
                </>
              )}
            </dl>
            <p className={goesPublic ? 'outcome public' : 'outcome'}>{outcome}</p>
            <button type="submit" className="primary wide" disabled={uploading}>
              {uploading ? (scheduling ? 'Scheduling…' : 'Uploading…') : buttonText}
            </button>
            {uploading && (
              <div className="progress" role="status">
                <div className="progress-bar" />
                {run?.total > 1 && (
                  <p>
                    Video {runAt} of {run.total}: <strong>{videoName(running)}</strong>
                  </p>
                )}
                <p className="hint">
                  Sending to {platformList(platforms)}
                  {also.length > 0 && ` on ${also.length + 1} channels`}. Keep this page open; you can use the other screens meanwhile.
                </p>
                {run?.total > runAt && (
                  <button
                    type="button"
                    className="secondary small"
                    disabled={stopping}
                    onClick={() => {
                      stop.current = true
                      setStopping(true)
                    }}
                  >
                    {stopping ? 'Stopping after this one…' : 'Stop after this one'}
                  </button>
                )}
              </div>
            )}
            {error && <Notice tone="error">{error}</Notice>}
            {repeated.length > 0 && !uploading && (
              <button type="button" className="secondary wide" onClick={() => send(true)}>
                {several ? `Upload ${nameList(repeated.map(videoName))} again anyway` : 'Upload it again anyway'}
              </button>
            )}
          </div>
        </aside>
      </form>
    </>
  )
}
