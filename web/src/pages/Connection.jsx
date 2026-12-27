import { Fragment, useState } from 'react'
import { format } from '../time'
import { Notice } from '../ui'

// What the server says about a saved connection -> pill tone and text.
const STATES = {
  checking: ['', 'Checking…'],
  connected: ['success', 'Connected'],
  broken: ['danger', 'Reconnect needed'],
  unknown: ['', "Couldn't check"],
}

// 'Kitchen Lab and Garden Notes': the other channels for which `test` is true. Empty if none.
export function othersWhere(channels, channel, test) {
  const names = channels.filter((c) => c.key !== channel.key && test(c)).map((c) => c.display_name)
  return new Intl.ListFormat('en-GB', { type: 'conjunction' }).format(names)
}

export function Permissions({ names }) {
  return (
    <p className="permissions">
      {names.map((name) => (
        <code key={name}>{name}</code>
      ))}
    </p>
  )
}

// Accounts a channel posts to, in its settings on the Admin screen: connect, check, disconnect.
// accounts: { label: account }, null while there are none. form: renders the way to connect.
// status: what the server said about the connection, null while it is asked.
export default function Connection({ title, intro, note, accounts, status, dateLabel, form, onDisconnect, onChange }) {
  const [connecting, setConnecting] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState(null)
  const [tone, text] = STATES[status?.state ?? 'checking']

  async function handleDisconnect() {
    setError(null)
    try {
      await onDisconnect()
      setRemoving(false)
      onChange()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <section>
      <h3>{title}</h3>
      {connecting ? (
        form({
          onCancel: () => setConnecting(false),
          onDone: () => {
            setConnecting(false)
            onChange()
          },
        })
      ) : !accounts ? (
        <>
          <p>{intro}</p>
          <div className="button-row">
            <button type="button" className="secondary small" onClick={() => setConnecting(true)}>
              Connect
            </button>
          </div>
        </>
      ) : (
        <>
          <dl className="facts">
            {Object.entries(accounts).map(([platform, account]) => (
              <Fragment key={platform}>
                <dt>{platform}</dt>
                <dd>{account}</dd>
              </Fragment>
            ))}
            <dt>Connection</dt>
            <dd>
              <span className={`pill ${tone}`}>{text}</span>
            </dd>
            {status?.reconnect_by && (
              <>
                <dt>{dateLabel}</dt>
                <dd>{format(status.reconnect_by, undefined, { day: 'numeric', month: 'long', year: 'numeric' })}</dd>
              </>
            )}
          </dl>
          {note && <Notice tone="warning">{note}</Notice>}
          {status?.problem && <Notice tone={status.state === 'broken' ? 'error' : 'warning'}>{status.problem}</Notice>}
          {error && <Notice tone="error">{error}</Notice>}
          {removing ? (
            <>
              <p>Disconnect? Posts that are already online stay there. Posts that wait here are not sent.</p>
              <div className="button-row">
                <button type="button" className="primary small" onClick={handleDisconnect}>
                  Disconnect
                </button>
                <button type="button" className="secondary small" onClick={() => setRemoving(false)}>
                  Keep it
                </button>
              </div>
            </>
          ) : (
            <div className="button-row">
              <button type="button" className="secondary small" onClick={() => setConnecting(true)}>
                Reconnect
              </button>
              <button type="button" className="secondary small" onClick={() => setRemoving(true)}>
                Disconnect…
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
