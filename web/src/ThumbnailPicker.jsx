import { useEffect, useRef, useState } from 'react'
import Icon from './icons'
import Info from './Info'
import { Notice } from './ui'

// Chooses an uploaded video's new thumbnail: an image, or a frame of the video file on this
// computer. YouTube doesn't give apps the video itself, so the file has to be picked.

const MAX_MB = 50 // YouTube's limit, checked again by the server (youtube/limits.py)

function useFileUrl(file) {
  const [url, setUrl] = useState(null)
  useEffect(() => {
    const next = file ? URL.createObjectURL(file) : null
    setUrl(next)
    return () => {
      if (next) URL.revokeObjectURL(next)
    }
  }, [file])
  return url
}

// A video's thumbnail: `file` if one was chosen, else the one on YouTube.
export function Thumbnail({ videoId, file, alt = '', ...props }) {
  const url = useFileUrl(file)
  const src = file ? url : `https://i.ytimg.com/vi/${videoId}/mqdefault.jpg`
  return <img src={src ?? undefined} alt={alt} {...props} />
}

// The picture the player shows now, in the video's own size.
function captureFrame(player) {
  const canvas = document.createElement('canvas')
  canvas.width = player.videoWidth
  canvas.height = player.videoHeight
  canvas.getContext('2d').drawImage(player, 0, 0)
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) =>
        blob ? resolve(new File([blob], 'frame.jpg', { type: 'image/jpeg' })) : reject(new Error("Couldn't read this frame.")),
      'image/jpeg',
      0.92,
    )
  })
}

function FramePicker({ file, onPick, onFail }) {
  const player = useRef(null)
  const url = useFileUrl(file)
  const [ready, setReady] = useState(false)
  const fail = () =>
    onFail(`This browser can't show ${file.name}. Save a frame with Thumbnail on the Edit screen, then choose that image here.`)

  return (
    <div className="frame-picker">
      <video
        ref={player}
        src={url ?? undefined}
        aria-label={file.name}
        controls
        muted
        playsInline
        preload="auto"
        // A file whose sound plays but whose picture can't be decoded has no size.
        onLoadedData={() => (player.current.videoWidth ? setReady(true) : fail())}
        onError={fail}
      />
      <p className="hint">Move to the picture you want, then press Use this frame.</p>
      <button
        type="button"
        className="secondary small"
        disabled={!ready}
        onClick={() => captureFrame(player.current).then(onPick, (err) => onFail(err.message))}
      >
        Use this frame
      </button>
    </div>
  )
}

export default function ThumbnailPicker({ videoId, saved, file, onChange }) {
  const imageInput = useRef(null)
  const videoInput = useRef(null)
  const [source, setSource] = useState(null) // the video file to take a frame from
  const [problem, setProblem] = useState(null)

  function choose(image) {
    setProblem(null)
    setSource(null)
    onChange(image)
  }

  function takeImage(image) {
    if (!['image/jpeg', 'image/png'].includes(image.type)) setProblem(`${image.name} is not a JPEG or PNG image.`)
    else if (image.size > MAX_MB * 1024 * 1024) setProblem(`${image.name} is over YouTube's ${MAX_MB} MB limit.`)
    else choose(image)
  }

  // The value is emptied so that the same file can be picked again.
  const picked = (take) => (e) => {
    if (e.target.files[0]) take(e.target.files[0])
    e.target.value = ''
  }

  return (
    <div className="thumbnail-picker" role="group" aria-label="Thumbnail">
      <Thumbnail videoId={videoId} file={file ?? saved} alt={file ? 'New thumbnail' : 'Thumbnail now'} />
      <div className="thumbnail-choice">
        <div className="with-info">
          <strong>{file ? 'New thumbnail' : 'Thumbnail'}</strong>
          <Info label="the thumbnail">
            A JPEG or PNG image up to {MAX_MB} MB, or a frame of the video file on this computer. YouTube only takes your own
            thumbnail if the channel is verified.
          </Info>
        </div>
        <input ref={imageInput} type="file" hidden accept="image/jpeg,image/png" aria-label="Thumbnail image" onChange={picked(takeImage)} />
        <input
          ref={videoInput}
          type="file"
          hidden
          accept="video/*,.mkv"
          aria-label="Video file for a frame"
          onChange={picked((video) => {
            setProblem(null)
            setSource(video)
          })}
        />
        <div className="button-row">
          <button type="button" className="secondary small with-icon" onClick={() => imageInput.current.click()}>
            <Icon name="image" />
            Choose image
          </button>
          <button type="button" className="secondary small with-icon" onClick={() => videoInput.current.click()}>
            <Icon name="film" />
            Pick a frame
          </button>
          {file && (
            <button type="button" className="link" onClick={() => choose(null)}>
              Keep the old one
            </button>
          )}
        </div>
      </div>
      {source && (
        <FramePicker
          key={`${source.name}-${source.size}-${source.lastModified}`}
          file={source}
          onPick={choose}
          onFail={(message) => {
            setSource(null)
            setProblem(message)
          }}
        />
      )}
      {problem && <Notice tone="error">{problem}</Notice>}
    </div>
  )
}
