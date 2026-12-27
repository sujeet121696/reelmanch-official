import { useRef } from 'react'
import Icon from './icons'
import Info from './Info'
import { IconButton, Notice, Segmented } from './ui'
import { WRITE_IN } from './writeIn'

// Shared by every "Suggest with AI": what it may read, and what the user has to check.

const ACCEPT = '.txt,.md,.csv,.srt,.vtt,.pdf,.docx,.png,.jpg,.jpeg,.webp'

// Picks reference files and lists them. children: a note on how these files are used.
export function ReferenceFiles({ files, disabled, onChange, children }) {
  const input = useRef(null)

  function handleFiles(e) {
    onChange([...files, ...e.target.files])
    e.target.value = '' // so a removed file can be picked again
  }

  return (
    <div className="references" role="group" aria-label="Reference files">
      <div className="with-info">
        <strong>Reference files (optional)</strong>
        <Info label="reference files">
          Up to 5 files that AI may take facts from: PDF, Word (.docx), text, CSV and captions, or PNG, JPEG and WebP
          images up to 5 MB. They go to your AI provider with each suggestion. Images need a model that can read them.
        </Info>
      </div>
      <input ref={input} type="file" multiple hidden accept={ACCEPT} aria-label="Reference files" onChange={handleFiles} />
      <div className="button-row">
        <button type="button" className="secondary small with-icon" disabled={disabled} onClick={() => input.current.click()}>
          <Icon name="attach" />
          Attach files
        </button>
        {files.length > 0 && (
          <ul className="attached" aria-label="Attached files">
            {files.map((file, i) => (
              <li key={i}>
                <span>{file.name}</span>
                <IconButton
                  icon="close"
                  label="Remove"
                  name={`Remove ${file.name}`}
                  disabled={disabled}
                  onClick={() => onChange(files.filter((other) => other !== file))}
                />
              </li>
            ))}
          </ul>
        )}
      </div>
      {children}
    </div>
  )
}

export function WriteInChoice({ name, value, onChange }) {
  return (
    <Segmented
      legend="Write in"
      info="The language of the suggested title, description and tags, whatever language the video is in. Hindi uses Devanagari letters, Hinglish is Hindi in English letters. Remembered on this computer."
      name={name}
      options={WRITE_IN}
      value={value}
      onChange={onChange}
    />
  )
}

// unconfirmed: numbers and links that no text source has. images: what AI says each image shows.
export function SuggestionChecks({ unconfirmed, images }) {
  return (
    <>
      {images?.length > 0 && (
        <div className="seen">
          <strong>What AI saw in your images</strong>
          <ul>
            {images.map((text, i) => (
              <li key={i}>{text}</li>
            ))}
          </ul>
        </div>
      )}
      {unconfirmed?.length > 0 && (
        <Notice tone="warning">
          <p>
            Not found in the captions, text, notes or attached text: <strong>{unconfirmed.join(', ')}</strong>. Check or
            remove.
          </p>
        </Notice>
      )}
    </>
  )
}
