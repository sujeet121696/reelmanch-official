import { Fragment } from 'react'
import { nameList, platformName } from '../platforms'
import { CopyButton, Notice } from '../ui'
import { videoName } from './UploadVideos'

export function longDate(value) {
  return new Date(value).toLocaleString([], { dateStyle: 'full', timeStyle: 'short' })
}

const STATES = {
  scheduled: ['accent', 'Scheduled'],
  queued: ['', 'Waiting'],
  published: ['success', 'Published'],
  uploaded: ['success', 'Uploaded'],
  needs_check: ['warning', 'Needs check'],
  failed: ['danger', 'Not sent'],
}

// channel: its name, where that isn't clear from around it.
function Result({ result: r, channel }) {
  const [tone, label] = STATES[r.state] ?? ['', r.state]
  return (
    <li>
      <strong>{platformName(r.platform)}</strong>
      <span className={`pill ${tone}`}>{label}</span>
      <div>
        {channel && <p>{channel}</p>}
        {r.url && (
          <a href={r.url} target="_blank" rel="noreferrer">
            {r.url}
          </a>
        )}
        {r.state === 'queued' && !r.error && <p>This app posts it at that time. Keep the PC on.</p>}
        {r.error && <p>{r.error}</p>}
        {r.error && r.url && <p>The video itself is there, so don&apos;t upload it again.</p>}
      </div>
      {r.url && <CopyButton text={r.url} label={`Copy the ${platformName(r.platform)} link`} />}
    </li>
  )
}

export function Done({ result, onReset }) {
  const { results, scheduled_for: at } = result
  const channels = [...new Map(results.map((r) => [r.channel_key, r.channel_name]))]
  const allSent = results.every((r) => !r.error)
  return (
    <section className="panel done">
      <Notice tone={allSent ? 'success' : 'warning'}>
        {allSent ? `${at ? 'Scheduled' : 'Uploaded'} for ${nameList(channels.map(([, name]) => name))}` : 'Not everything went through. See below.'}
      </Notice>
      {at && <p>Goes public on {longDate(at)}.</p>}
      {channels.map(([key, name]) => (
        <Fragment key={key}>
          {channels.length > 1 && <h3>{name}</h3>}
          <ul className="results">
            {results.filter((r) => r.channel_key === key).map((r) => (
              <Result key={r.platform} result={r} />
            ))}
          </ul>
        </Fragment>
      ))}
      {!allSent && (
        <p>
          Finish this in the <a href="/queue">Queue</a>{channels.length > 1 && ' of the channel it belongs to'}. You can
          try again there without uploading to the others twice.
        </p>
      )}
      <div className="button-row">
        <button type="button" className="primary" onClick={onReset}>
          Upload another
        </button>
      </div>
    </section>
  )
}

// outcomes: [{ video, result, error }] in the order of the list. Neither: it wasn't tried.
// onBack: back to the form with the videos that weren't sent.
export function DoneSeveral({ outcomes, onBack, onReset }) {
  const sent = outcomes.filter((o) => o.result)
  const left = outcomes.length - sent.length
  const channels = new Set(sent.flatMap((o) => o.result.results.map((r) => r.channel_key)))
  const unfinished = sent.some((o) => o.result.results.some((r) => r.error))
  return (
    <section className="panel done">
      <Notice tone={left > 0 || unfinished ? 'warning' : 'success'}>
        {left > 0
          ? `${sent.length} of ${outcomes.length} videos were sent. See below for the rest.`
          : unfinished
            ? 'Not everything went through. See below.'
            : `All ${outcomes.length} videos were sent`}
      </Notice>
      <ol className="outcomes">
        {outcomes.map(({ video, result, error }) => (
          <li key={video.id}>
            <h3>{videoName(video)}</h3>
            <p className="hint">{video.file.name}</p>
            {result?.scheduled_for && <p>Goes public on {longDate(result.scheduled_for)}.</p>}
            {result && (
              <ul className="results">
                {result.results.map((r) => (
                  <Result key={`${r.channel_key} ${r.platform}`} result={r} channel={channels.size > 1 && r.channel_name} />
                ))}
              </ul>
            )}
            {error && <Notice tone="error">{error}</Notice>}
            {!result && !error && <p>Not tried yet.</p>}
          </li>
        ))}
      </ol>
      {unfinished && (
        <p>
          For a video that is only partly sent, finish it in the <a href="/queue">Queue</a> of its channel. You can try
          again there without uploading to the others twice.
        </p>
      )}
      <div className="button-row">
        {left > 0 && (
          <button type="button" className="primary" onClick={onBack}>
            {left === 1 ? 'Back to the one that is left' : `Back to the ${left} that are left`}
          </button>
        )}
        <button type="button" className={left > 0 ? 'secondary' : 'primary'} onClick={onReset}>
          {left > 0 ? 'Start over with other videos' : 'Upload more'}
        </button>
      </div>
    </section>
  )
}
