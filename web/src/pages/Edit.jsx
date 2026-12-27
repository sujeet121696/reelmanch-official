import { useRef, useState } from 'react'
import {
  editAddMusic,
  editBurnCaptions,
  editCaptions,
  editConcat,
  editSilenceCut,
  editThumbnail,
  editTrim,
  editVertical,
  getFrames,
} from '../api'
import Field from '../Field'
import Icon from '../icons'
import Info from '../Info'
import { FramesSkeleton } from '../Skeleton'
import { Choice, CopyButton, Notice, PageHeader } from '../ui'
import FindClips from './FindClips'

// Windows "Copy as path" wraps the path in quotes.
const cleanPath = (value) => value.trim().replace(/^"(.*)"$/, '$1')

// D:\videos\clip.mp4 + "trimmed" -> D:\videos\clip-trimmed.mp4
function suggestPath(input, suffix, extension) {
  const match = cleanPath(input).match(/^(.*[^\\/])(\.[^.\\/]+)$/)
  return match ? `${match[1]}${suffix}${extension ?? match[2]}` : null
}

const INPUT_INFO = 'The full path of the file to work on. It is not changed.'
const OUTPUT_INFO = 'The full path of the file to write. A file already there is replaced.'

function PathField({ id, label, info, value, onChange, suggestion }) {
  return (
    <Field
      label={label}
      htmlFor={id}
      info={info}
      after={
        suggestion &&
        !value && (
          <button type="button" className="link" onClick={() => onChange(suggestion)}>
            Use {suggestion}
          </button>
        )
      }
    >
      <input
        id={id}
        className="path"
        type="text"
        spellCheck="false"
        autoComplete="off"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required
      />
    </Field>
  )
}

function TextField({ id, label, info, value, onChange, placeholder }) {
  return (
    <Field label={label} htmlFor={id} info={info}>
      <input id={id} type="text" placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

// One operation: runs `action(body)` and shows idle / running / done / error. `inputs` are the
// files it reads: ffmpeg overwrites its output, so writing onto one of them would destroy it.
function OperationForm({ action, body, inputs, button, running, onDone, children }) {
  const [state, setState] = useState({ status: 'idle' })

  async function handleSubmit(e) {
    e.preventDefault()
    if (inputs.some((path) => path.toLowerCase() === body.output_path.toLowerCase())) {
      setState({ status: 'error', error: 'The output path is the same as an input. Choose a new file name.' })
      return
    }
    setState({ status: 'running' })
    try {
      const { output_path: path } = await action(body)
      setState({ status: 'done', path })
      onDone(path)
    } catch (err) {
      setState({ status: 'error', error: err.message })
    }
  }

  return (
    <form className="panel" onSubmit={handleSubmit}>
      {children}
      <div className="button-row">
        <button type="submit" className="primary" disabled={state.status === 'running'}>
          {state.status === 'running' ? running : button}
        </button>
      </div>
      {state.status === 'error' && <Notice tone="error">{state.error}</Notice>}
      {state.status === 'done' && (
        <Notice tone="success">
          <p>
            Wrote <code>{state.path}</code>
          </p>
          <CopyButton text={state.path} label="Copy path" />
        </Notice>
      )}
    </form>
  )
}

function TrimForm({ last, onDone }) {
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [start, setStart] = useState('')
  const [duration, setDuration] = useState('')
  const [fast, setFast] = useState(false)

  return (
    <OperationForm
      onDone={onDone}
      action={editTrim}
      body={{
        input_path: cleanPath(input),
        output_path: cleanPath(output),
        start: start || null,
        duration: duration || null,
        fast,
      }}
      inputs={[cleanPath(input)]}
      button="Trim"
      running="Trimming…"
    >
      <PathField id="trim-in" label="Input video" info={INPUT_INFO} value={input} onChange={setInput} suggestion={last} />
      <div className="field-pair">
        <TextField id="trim-start" label="Start (optional)" placeholder="00:01:30" info="Where the part to keep begins, in seconds or HH:MM:SS. Empty starts at the beginning." value={start} onChange={setStart} />
        <TextField id="trim-duration" label="Duration to keep (optional)" placeholder="45" info="How much to keep from there, in seconds or HH:MM:SS. Empty keeps everything to the end." value={duration} onChange={setDuration} />
      </div>
      <PathField id="trim-out" label="Output video" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(input, '-trimmed')} />
      <Choice
        label="Fast mode"
        info="Copies the stream. Quicker, but the cut may land on the nearest keyframe."
        checked={fast}
        onChange={setFast}
      />
    </OperationForm>
  )
}

function ConcatForm({ onDone }) {
  const [inputs, setInputs] = useState('')
  const [output, setOutput] = useState('')
  const paths = inputs.split('\n').map(cleanPath).filter(Boolean)

  return (
    <OperationForm
      onDone={onDone}
      action={editConcat}
      body={{ input_paths: paths, output_path: cleanPath(output) }}
      inputs={paths}
      button="Join"
      running="Joining…"
    >
      <Field
        label="Input videos, one per line, in order"
        htmlFor="concat-in"
        info="The full paths of at least two videos. Clips that differ in size or format are converted to match the first one, which takes longer."
      >
        <textarea
          id="concat-in"
          className="path"
          spellCheck="false"
          value={inputs}
          onChange={(e) => setInputs(e.target.value)}
          placeholder={'D:\\videos\\a.mp4\nD:\\videos\\b.mp4'}
          required
        />
      </Field>
      <PathField id="concat-out" label="Output video" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(paths[0] ?? '', '-joined')} />
    </OperationForm>
  )
}

function SilenceCutForm({ last, onDone }) {
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [threshold, setThreshold] = useState('')
  const [margin, setMargin] = useState('')

  return (
    <OperationForm
      onDone={onDone}
      action={editSilenceCut}
      body={{
        input_path: cleanPath(input),
        output_path: cleanPath(output),
        threshold: threshold || null,
        margin: margin || null,
      }}
      inputs={[cleanPath(input)]}
      button="Remove silence"
      running="Cutting silence…"
    >
      <PathField id="sc-in" label="Input video" info={INPUT_INFO} value={input} onChange={setInput} suggestion={last} />
      <div className="field-pair">
        <TextField id="sc-threshold" label="Threshold (optional)" placeholder="4%" info="Anything quieter than this counts as silence. Empty uses auto-editor's own default." value={threshold} onChange={setThreshold} />
        <TextField id="sc-margin" label="Margin (optional)" placeholder="0.2s" info="Time kept around each part that isn't silent, so cuts feel less abrupt. Empty uses auto-editor's own default." value={margin} onChange={setMargin} />
      </div>
      <PathField id="sc-out" label="Output video" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(input, '-tight')} />
    </OperationForm>
  )
}

function CaptionsForm({ last, onDone }) {
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [modelSize, setModelSize] = useState('small')
  const [language, setLanguage] = useState('')

  return (
    <OperationForm
      onDone={onDone}
      action={editCaptions}
      body={{
        input_path: cleanPath(input),
        output_path: cleanPath(output),
        model_size: modelSize,
        language: language || null,
      }}
      inputs={[cleanPath(input)]}
      button="Transcribe"
      running="Transcribing…"
    >
      <PathField id="cap-in" label="Input video or audio" info={INPUT_INFO} value={input} onChange={setInput} suggestion={last} />
      <div className="field-pair">
        <Field label="Model size" htmlFor="cap-model" info="A larger model is more accurate and slower. The first use of a size downloads it once.">
          <select id="cap-model" value={modelSize} onChange={(e) => setModelSize(e.target.value)}>
            <option value="tiny">tiny (fastest)</option>
            <option value="base">base</option>
            <option value="small">small (default)</option>
            <option value="medium">medium</option>
            <option value="large-v3">large-v3 (most accurate, slowest)</option>
          </select>
        </Field>
        <TextField id="cap-lang" label="Language code (optional)" placeholder="hi" info="The language spoken, for example hi for Hindi. Empty detects it." value={language} onChange={setLanguage} />
      </div>
      <PathField id="cap-out" label="Output .srt file" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(input, '', '.srt')} />
    </OperationForm>
  )
}

function BurnCaptionsForm({ last, onDone }) {
  const [video, setVideo] = useState('')
  const [srt, setSrt] = useState('')
  const [output, setOutput] = useState('')

  return (
    <OperationForm
      onDone={onDone}
      action={editBurnCaptions}
      body={{ video_path: cleanPath(video), srt_path: cleanPath(srt), output_path: cleanPath(output) }}
      inputs={[cleanPath(video), cleanPath(srt)]}
      button="Burn in captions"
      running="Burning in…"
    >
      <PathField id="burn-video" label="Input video" info={INPUT_INFO} value={video} onChange={setVideo} suggestion={last} />
      <PathField id="burn-srt" label="Input .srt file" info="The full path of the subtitles to draw onto the video. Captions can make this file." value={srt} onChange={setSrt} suggestion={suggestPath(video, '', '.srt')} />
      <PathField id="burn-out" label="Output video" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(video, '-captioned')} />
    </OperationForm>
  )
}

function MusicForm({ last, onDone }) {
  const [video, setVideo] = useState('')
  const [music, setMusic] = useState('')
  const [output, setOutput] = useState('')
  const [volume, setVolume] = useState(25)

  return (
    <OperationForm
      onDone={onDone}
      action={editAddMusic}
      body={{
        video_path: cleanPath(video),
        music_path: cleanPath(music),
        output_path: cleanPath(output),
        volume: volume / 100,
      }}
      inputs={[cleanPath(video), cleanPath(music)]}
      button="Add music"
      running="Adding music…"
    >
      <PathField id="music-video" label="Input video" info={INPUT_INFO} value={video} onChange={setVideo} suggestion={last} />
      <PathField id="music-track" label="Music file" info="The full path of the music. It is looped or cut to the length of the video." value={music} onChange={setMusic} />
      <Field label={`Music volume: ${volume}%`} htmlFor="music-volume" info="How loud the music is. About 25% suits a video with speech, and 60% one with no other sound.">
        <input
          id="music-volume"
          type="range"
          min="0"
          max="100"
          step="5"
          value={volume}
          onChange={(e) => setVolume(Number(e.target.value))}
        />
      </Field>
      <PathField id="music-out" label="Output video" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(video, '-music')} />
    </OperationForm>
  )
}

function VerticalForm({ last, onDone }) {
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')

  return (
    <OperationForm
      onDone={onDone}
      action={editVertical}
      body={{ input_path: cleanPath(input), output_path: cleanPath(output) }}
      inputs={[cleanPath(input)]}
      button="Prepare for Reels"
      running="Preparing it…"
    >
      <PathField id="vertical-in" label="Input video" info={INPUT_INFO} value={input} onChange={setInput} suggestion={last} />
      <PathField id="vertical-out" label="Output video" info={OUTPUT_INFO} value={output} onChange={setOutput} suggestion={suggestPath(input, '-vertical')} />
    </OperationForm>
  )
}

const clock = (seconds) => {
  const s = Math.floor(seconds)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// Pictures from all through the video. Clicking one fills in its time.
function FrameChoice({ path, value, onChange }) {
  const [state, setState] = useState({}) // { path, loading, frames, error }, for the video at `path`
  const latest = useRef(null)
  const { loading, frames, error } = state.path === path ? state : {}

  async function handleShow() {
    latest.current = path
    setState({ path, loading: true })
    let next
    try {
      next = { path, frames: await getFrames(path) }
    } catch (err) {
      next = { path, error: err.message }
    }
    if (latest.current === path) setState(next)
  }

  return (
    <>
      <div className="button-row">
        <button type="button" className="secondary small with-icon" disabled={!path || loading} onClick={handleShow}>
          <Icon name="film" />
          {loading ? 'Reading frames…' : 'Show frames to choose from'}
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {loading && <FramesSkeleton amount={12} />}
      {frames && (
        <fieldset className="frames">
          <legend>Click the frame you want</legend>
          {frames.map(({ at, image }) => (
            <label key={at}>
              <input type="radio" name="thumb-frame" checked={value === at} onChange={() => onChange(at)} />
              <img src={image} alt="" />
              <span>{clock(at)}</span>
            </label>
          ))}
        </fieldset>
      )}
    </>
  )
}

function ThumbnailForm({ last, onDone }) {
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [timestamp, setTimestamp] = useState('')
  const [text, setText] = useState('')

  return (
    <OperationForm
      onDone={onDone}
      action={editThumbnail}
      body={{
        input_path: cleanPath(input),
        output_path: cleanPath(output),
        timestamp: timestamp || '2',
        text: text.trim() || null,
      }}
      inputs={[cleanPath(input)]}
      button="Save thumbnail"
      running="Saving…"
    >
      <PathField id="thumb-in" label="Input video" info={INPUT_INFO} value={input} onChange={setInput} suggestion={last} />
      <FrameChoice path={cleanPath(input)} value={timestamp} onChange={setTimestamp} />
      <div className="field-pair">
        <TextField id="thumb-at" label="Frame at (optional)" placeholder="2" info="The moment to save, in seconds or HH:MM:SS. Empty uses 2 seconds." value={timestamp} onChange={setTimestamp} />
        <TextField id="thumb-text" label="Text on the image (optional)" info="A few words, drawn in white near the bottom. Emoji can't be drawn." value={text} onChange={setText} />
      </div>
      <PathField id="thumb-out" label="Output image" info="The full path of the image to write, ending in .jpg or .png. A file already there is replaced." value={output} onChange={setOutput} suggestion={suggestPath(input, '-thumbnail', '.jpg')} />
    </OperationForm>
  )
}

function FindClipsForm() {
  return <FindClips PathField={PathField} cleanPath={cleanPath} suggestPath={suggestPath} />
}

// about: what the tool does, behind the info icon next to its name.
const OPERATIONS = {
  trim: { label: 'Trim', about: 'Keeps one part of a video.', component: TrimForm },
  concat: { label: 'Join clips', about: 'Puts clips end to end.', component: ConcatForm },
  silence: { label: 'Silence-cut', about: 'Removes the quiet gaps.', component: SilenceCutForm },
  captions: {
    label: 'Captions',
    about: 'Writes what is said to an .srt file. Runs entirely on this machine and can take a while for longer videos.',
    component: CaptionsForm,
  },
  clips: { label: 'Find clips', about: 'AI picks moments for Shorts from the captions.', component: FindClipsForm },
  burn: {
    label: 'Burn captions',
    about: "Draws the subtitles onto the video image. Viewers can't turn them off.",
    component: BurnCaptionsForm,
  },
  music: {
    label: 'Add music',
    about: "Puts a track under the video. It is looped or cut to the video's length and fades out at the end.",
    component: MusicForm,
  },
  vertical: {
    label: 'Prepare for Reels',
    about:
      'Makes an upright 1080 x 1920 .mp4 that Shorts, Facebook and Instagram take. Nothing is cropped: around a wide picture you see a blurred copy of it.',
    component: VerticalForm,
  },
  thumbnail: { label: 'Thumbnail', about: 'Saves one frame as an image.', component: ThumbnailForm },
}

export default function Edit() {
  const [op, setOp] = useState('trim')
  const [last, setLast] = useState(null) // the last video written here, offered as the next input

  function handleDone(path) {
    if (!/\.(srt|jpe?g|png)$/i.test(path)) setLast(path)
  }

  return (
    <>
      <PageHeader title="Edit">
        For videos on this computer. Give full paths, such as <code>D:\videos\clip.mp4</code>. See{' '}
        <a href="/help/edit">what each tool does and needs</a>.
      </PageHeader>

      <div className="split edit-layout">
        <nav className="operations split-side panel" aria-label="Edit operations">
          {Object.entries(OPERATIONS).map(([key, { label }]) => (
            <button key={key} type="button" aria-current={key === op ? 'true' : undefined} onClick={() => setOp(key)}>
              {label}
            </button>
          ))}
        </nav>

        <div className="split-main">
          {/* All stay mounted, so a running job and its result survive switching operations. */}
          {Object.entries(OPERATIONS).map(([key, { label, about, component: Form }]) => (
            <div key={key} hidden={key !== op}>
              <div className="with-info">
                <h2>{label}</h2>
                <Info label={label}>{about}</Info>
              </div>
              <Form last={last} onDone={handleDone} />
            </div>
          ))}
        </div>
      </div>
    </>
  )
}
