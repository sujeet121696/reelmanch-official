import { useState } from 'react'
import { editTrim, findClips } from '../api'
import Field from '../Field'
import { Notice } from '../ui'

function clock(seconds) {
  const whole = Math.floor(seconds)
  const h = Math.floor(whole / 3600)
  const m = Math.floor((whole % 3600) / 60)
  const s = String(whole % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}

// One suggested moment, with a button that cuts it out of the video into a new file.
function Clip({ clip, video, output }) {
  const [state, setState] = useState({ status: 'idle' })

  async function handleCut() {
    setState({ status: 'cutting' })
    try {
      const { output_path } = await editTrim({
        input_path: video,
        output_path: output,
        start: String(clip.start),
        duration: String(clip.end - clip.start),
      })
      setState({ status: 'done', path: output_path })
    } catch (err) {
      setState({ status: 'error', error: err.message })
    }
  }

  return (
    <li className="panel clip">
      <h3>{clip.title}</h3>
      <p>
        {clock(clip.start)} to {clock(clip.end)} ({Math.round(clip.end - clip.start)} seconds)
      </p>
      {clip.reason && <p className="muted">{clip.reason}</p>}
      <div className="button-row">
        <button type="button" className="secondary" onClick={handleCut} disabled={!output || state.status === 'cutting'}>
          {state.status === 'cutting' ? 'Cutting…' : 'Cut this clip'}
        </button>
      </div>
      {state.status === 'error' && <Notice tone="error">{state.error}</Notice>}
      {state.status === 'done' && (
        <Notice tone="success">
          Wrote <code>{state.path}</code>
        </Notice>
      )}
    </li>
  )
}

// `PathField`, `cleanPath` and `suggestPath` are the Edit screen's own path helpers.
export default function FindClips({ PathField, cleanPath, suggestPath }) {
  const [video, setVideo] = useState('')
  const [srt, setSrt] = useState(null) // { name, text }
  const [finding, setFinding] = useState(false)
  const [error, setError] = useState(null)
  const [clips, setClips] = useState(null)

  async function handleFile(e) {
    const file = e.target.files[0]
    setClips(null)
    setSrt(file ? { name: file.name, text: await file.text() } : null)
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setFinding(true)
    setError(null)
    setClips(null)
    try {
      setClips(await findClips(srt.text))
    } catch (err) {
      setError(err.message)
    } finally {
      setFinding(false)
    }
  }

  return (
    <>
      <form className="panel" onSubmit={handleSubmit}>
        <Field
          label="Captions file (.srt)"
          htmlFor="clips-srt"
          info="The video's captions with their times, which the clips are picked from. No file yet? Make one with Captions first. Its text goes to your AI provider. The video doesn't."
        >
          <input id="clips-srt" type="file" accept=".srt" onChange={handleFile} disabled={finding} required />
        </Field>
        <PathField
          id="clips-video"
          label="The video to cut"
          info="The full path of the video these captions belong to. Each clip you cut is saved as a new file next to it."
          value={video}
          onChange={setVideo}
        />
        <div className="button-row">
          <button type="submit" className="primary" disabled={finding || !srt}>
            {finding ? 'Finding clips…' : 'Find clips'}
          </button>
        </div>
        {error && <Notice tone="error">{error}</Notice>}
      </form>
      {clips && (
        <ul className="comments">
          {clips.map((clip) => (
            <Clip
              key={`${clip.start}-${cleanPath(video)}`}
              clip={clip}
              video={cleanPath(video)}
              output={suggestPath(video, `-clip-${Math.round(clip.start)}s`)}
            />
          ))}
        </ul>
      )}
    </>
  )
}
