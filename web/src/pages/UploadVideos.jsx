import { useEffect, useRef, useState } from 'react'
import { checkVideoFacts } from '../api'
import Icon from '../icons'
import Info from '../Info'
import { nameList, platformList } from '../platforms'
import { IconButton, Notice } from '../ui'

// The videos of one upload. Each is posted on its own, so everything that is said about a video is
// kept in its own object and never shared with another one.
const BLANK = {
  file: null,
  metaFile: null, // for all but YouTube
  thumbnail: null,
  title: '',
  description: '',
  tags: '',
  caption: '',
  threadsText: '',
  relatedVideoId: '',
  scheduleAt: '',
  hasPaidPromotion: false,
  containsSyntheticMedia: false,
  madeForKids: false,
  collaborators: {}, // channel key -> who to invite
  error: null, // why the last try didn't send it
  repeated: false, // the server says it already has this video
}

let lastId = 0

export function newVideo(known) {
  lastId += 1
  return { ...BLANK, ...known, id: lastId }
}

// What the user can tell it by.
export const videoName = (video) => video.title.trim() || video.file?.name || 'No video yet'

export const sameFile = (a, b) =>
  Boolean(a && b) && a.name === b.name && a.size === b.size && a.lastModified === b.lastModified

// A URL to show a picked file with, released when the file changes or the screen goes.
export function useObjectUrl(file) {
  const [made, setMade] = useState({ file: null, url: null })
  useEffect(() => {
    if (!file) return undefined
    const url = URL.createObjectURL(file)
    setMade({ file, url })
    return () => URL.revokeObjectURL(url)
  }, [file])
  return file && made.file === file ? made.url : null
}

// The length, size and shape of a video file, or null if this browser can't open it.
function readFacts(file) {
  return new Promise((resolve) => {
    const video = document.createElement('video')
    const url = URL.createObjectURL(file)
    const finish = (facts) => {
      URL.revokeObjectURL(url)
      resolve(facts)
    }
    video.preload = 'metadata'
    video.onerror = () => finish(null)
    video.onloadedmetadata = () =>
      finish({
        seconds: Number.isFinite(video.duration) ? video.duration : null,
        width: video.videoWidth,
        height: video.videoHeight,
        size: file.size,
      })
    video.src = url
  })
}

const NO_PROBLEMS = {}

// Why the platforms of Meta wouldn't take each file: a function from a file to
// { facebook: [reason], … }. Empty until it is known. The upload itself checks the whole file.
export function useProblems(files) {
  const [known, setKnown] = useState(() => new Map())
  const asked = useRef(new WeakSet())
  useEffect(() => {
    for (const file of files) {
      if (!file || asked.current.has(file)) continue
      asked.current.add(file)
      readFacts(file)
        .then((facts) => (facts ? checkVideoFacts(facts) : NO_PROBLEMS))
        .catch(() => NO_PROBLEMS)
        .then((problems) => setKnown((all) => new Map(all).set(file, problems)))
    }
  }, [files])
  return (file) => known.get(file) ?? NO_PROBLEMS
}

export function AddVideos({ onFiles, disabled }) {
  const input = useRef(null)
  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept="video/*"
        aria-label="More videos"
        onChange={(e) => {
          onFiles([...e.target.files])
          e.target.value = '' // so a removed file can be picked again
        }}
      />
      <button
        type="button"
        className="secondary small with-icon"
        disabled={disabled}
        onClick={() => input.current.click()}
      >
        <Icon name="plus" />
        Add more videos
      </button>
    </>
  )
}

const PILLS = {
  uploading: ['accent', 'Uploading…'],
  sent: ['success', 'Sent'],
  failed: ['danger', 'Not sent'],
  missing: ['warning', 'Not ready'],
  ready: ['success', 'Ready'],
}

// rows: [{ video, state, problem, facts }]. problem: what still has to be done, facts: [text].
export function VideoList({ rows, currentId, onOpen, onRemove, onFiles, disabled }) {
  const titles = rows.map((r) => r.video.title.trim()).filter(Boolean)
  const twice = [...new Set(titles.filter((t, i) => titles.indexOf(t) !== i))]
  return (
    <section className="panel">
      <div className="with-info">
        <h2>Videos</h2>
        <Info label="several videos">
          Each video becomes a post of its own, with its own title, texts, thumbnail and collaborators. Open one to fill
          those in. Where it goes, privacy, category, playlist and languages are the same for all of them.
        </Info>
      </div>
      <ol className="video-list">
        {rows.map(({ video, state, problem, facts }, i) => {
          const [tone, label] = PILLS[state]
          const name = videoName(video)
          return (
            <li key={video.id}>
              <button
                type="button"
                className="open-video"
                aria-current={video.id === currentId ? 'true' : undefined}
                onClick={() => onOpen(video.id)}
              >
                <strong>
                  {i + 1}. {name}
                </strong>
                {video.title.trim() && video.file && <small>{video.file.name}</small>}
                {facts.length > 0 && <small>{facts.join(' · ')}</small>}
                {problem && <small className="problem">{problem}</small>}
              </button>
              <span className={`pill ${tone}`}>{label}</span>
              <IconButton icon="trash" label="Remove" name={`Remove ${name}`} onClick={() => onRemove(video.id)} />
            </li>
          )
        })}
      </ol>
      {twice.length > 0 && (
        <Notice tone="warning">More than one video has the title {nameList(twice.map((t) => `"${t}"`))}.</Notice>
      )}
      <div className="button-row">
        <AddVideos onFiles={onFiles} disabled={disabled} />
      </div>
    </section>
  )
}

// Why some videos don't fit where they should go. rows: [{ video, refused, reasons }].
export function DoesNotFit({ rows, several }) {
  if (rows.length === 0) return null
  return (
    <Notice tone="warning">
      {rows.map(({ video, refused, reasons }) =>
        several ? (
          <p key={video.id}>
            <strong>{videoName(video)}</strong> doesn&apos;t fit {platformList(refused)}. {reasons.join(' ')}
          </p>
        ) : (
          reasons.map((reason) => <p key={reason}>{reason}</p>)
        ),
      )}
      <p>
        <a href="/edit">Open Edit</a>
      </p>
    </Notice>
  )
}
