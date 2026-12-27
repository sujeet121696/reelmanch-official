import { useState } from 'react'
import { connectThreads, disconnectThreads } from '../api'
import Field from '../Field'
import { Notice } from '../ui'
import Connection, { Permissions, othersWhere } from './Connection'

const PERMISSIONS = ['threads_basic', 'threads_content_publish']

// Threads signs in on its own, apart from Facebook, with its own app secret and token. The server
// uses the secret once, to make the token last, and doesn't keep it.
function ConnectForm({ channel, onDone, onCancel }) {
  const id = `threads-${channel.key}`
  const [secret, setSecret] = useState('')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function handleSubmit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await connectThreads(channel.key, token, secret)
      onDone()
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <div className="steps connect">
      <form onSubmit={handleSubmit}>
        <p>
          In{' '}
          <a href="https://developers.facebook.com/apps/" target="_blank" rel="noreferrer">
            your Meta app
          </a>
          , open the use case <strong>Access the Threads API</strong>. <a href="/help/meta">See the steps</a>. It needs
          these permissions:
        </p>
        <Permissions names={PERMISSIONS} />
        <Field
          label="Threads app secret"
          htmlFor={`${id}-secret`}
          info="In the settings of the Threads use case. It isn't the App secret of the Meta app. It is used once, now, and not saved."
        >
          <input
            id={`${id}-secret`}
            type="password"
            autoComplete="off"
            required
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
          />
        </Field>
        <Field
          label="Access token"
          htmlFor={`${id}-token`}
          info="Made with Generate Access Token in the same settings, for the Threads account of this channel. It stays on this computer, and the app renews it."
        >
          <input
            id={`${id}-token`}
            type="password"
            autoComplete="off"
            required
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
        </Field>
        {error && <Notice tone="error">{error}</Notice>}
        <div className="button-row">
          <button type="submit" className="primary small" disabled={busy}>
            {busy ? 'Connecting…' : `Connect to ${channel.display_name}`}
          </button>
          <button type="button" className="secondary small" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        </div>
        <p className="hint">Nothing is posted when you connect.</p>
      </form>
    </div>
  )
}

// A channel's Threads account, in its settings on the Admin screen.
export default function ConnectThreads({ channel, channels, status, onChange }) {
  const { threads } = channel
  const sharedWith = threads && othersWhere(channels, channel, (c) => c.threads?.user_id === threads.user_id)
  const note = sharedWith
    ? `This account is also connected to ${sharedWith}, so posts of both go there. If that is a mistake, press Reconnect.`
    : !channel.meta?.has_instagram && 'Connect Instagram too. Threads gets its videos from there.'
  return (
    <Connection
      title="Threads"
      intro="Post this channel's Reels on Threads too, right after Instagram. Threads gets the video from there."
      note={note}
      accounts={threads && { Account: threads.username ? `@${threads.username}` : 'Connected' }}
      status={status}
      dateLabel="Renewed before"
      form={(props) => <ConnectForm channel={channel} {...props} />}
      onDisconnect={() => disconnectThreads(channel.key)}
      onChange={onChange}
    />
  )
}
