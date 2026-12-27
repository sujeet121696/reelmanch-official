import { useId, useState } from 'react'
import { suggestDetails } from '../api'
import { ReferenceFiles, SuggestionChecks, WriteInChoice } from '../aiSources'
import Field from '../Field'
import { Notice } from '../ui'
import { useWriteIn } from '../writeIn'

// Drafts a title, description and tags from captions, notes and attached files. Nothing reaches the form until
// the user presses the button to use them.
export default function SuggestDetails({ replaces, onUse }) {
  const id = useId() // there is one of these for each video
  const [source, setSource] = useState('')
  const [files, setFiles] = useState([])
  const [writeIn, setWriteIn] = useWriteIn()
  const [status, setStatus] = useState('idle') // idle | working | used
  const [error, setError] = useState(null)
  const [draft, setDraft] = useState(null)
  const [title, setTitle] = useState('')
  const working = status === 'working'

  async function handleSuggest() {
    setStatus('working')
    setError(null)
    setDraft(null)
    try {
      const next = await suggestDetails(source, files, writeIn)
      setDraft(next)
      setTitle(next.titles[0])
    } catch (err) {
      setError(err.message)
    } finally {
      setStatus('idle')
    }
  }

  function handleUse() {
    onUse({ title, description: draft.description, tags: draft.tags.join(', ') })
    setDraft(null)
    setStatus('used')
  }

  return (
    <details className="suggest">
      <summary>Suggest with AI</summary>
      <Field
        label="What the video says or is about"
        htmlFor={`${id}-source`}
        info="What the suggestions are written from: a script, notes or captions, typed here or attached as files. An .srt captions file also gives chapters. All of it goes to your AI provider."
      >
        <textarea
          id={`${id}-source`}
          rows="4"
          value={source}
          readOnly={working}
          onChange={(e) => setSource(e.target.value)}
        />
      </Field>
      <ReferenceFiles files={files} disabled={working} onChange={setFiles} />
      <WriteInChoice name={`${id}-write-in`} value={writeIn} onChange={setWriteIn} />
      <div className="button-row">
        <button
          type="button"
          className="secondary small"
          onClick={handleSuggest}
          disabled={working || !(source.trim() || files.length)}
        >
          {working ? 'Writing suggestions…' : 'Suggest details'}
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {status === 'used' && <Notice tone="success">Filled in below. Check every line before you upload.</Notice>}

      {draft && (
        <>
          <SuggestionChecks {...draft} />
          <fieldset>
            <legend>Pick a title</legend>
            {draft.titles.map((option) => (
              <label key={option} className="choice">
                <input type="radio" name={`${id}-title`} checked={option === title} onChange={() => setTitle(option)} />
                <span>{option}</span>
              </label>
            ))}
          </fieldset>
          <Field label="Suggested description" htmlFor={`${id}-description`} info="You can change it after you use it in the form.">
            <textarea id={`${id}-description`} rows="6" value={draft.description} readOnly />
          </Field>
          <p className="hint">Tags: {draft.tags.join(', ') || 'none'}</p>
          <div className="button-row">
            <button type="button" className="secondary" onClick={handleUse}>
              {replaces ? 'Replace my title, description and tags' : 'Use these'}
            </button>
          </div>
        </>
      )}
    </details>
  )
}
