import { useEffect, useRef, useState } from 'react'
import {
  addChannel,
  getMetaStatus,
  getThreadsStatus,
  getSignInStates,
  getWakeTask,
  orderChannels,
  removeChannel,
  setWakeTask,
  signInChannel,
  updateChannel,
} from '../api'
import Field from '../Field'
import Icon from '../icons'
import Info from '../Info'
import { platformList } from '../platforms'
import { ChannelsSkeleton } from '../Skeleton'
import { splitList } from '../text'
import { IconButton, Notice, PageHeader, RowHead } from '../ui'
import ConnectMeta from './ConnectMeta'
import ConnectThreads from './ConnectThreads'

const LOCAL_TIMEZONE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
const TIMEZONES = Intl.supportedValuesOf('timeZone')

// "My Channel" -> "my-channel". Only a suggestion: the backend checks the key.
function suggestKey(name) {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
}

// Adds a channel, or edits `channel` when there is one. onSave gets the settings and may throw.
function ChannelForm({ channel, onSave, onCancel }) {
  const id = channel?.key ?? 'new'
  const [name, setName] = useState(channel?.display_name ?? '')
  const [customKey, setCustomKey] = useState(null)
  const [mediaDir, setMediaDir] = useState(channel?.media_dir ?? '')
  const [slots, setSlots] = useState(channel?.slots.join(', ') ?? '')
  const [channelId, setChannelId] = useState(channel?.channel_id ?? '')
  const [timezone, setTimezone] = useState(channel?.timezone ?? LOCAL_TIMEZONE)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const key = customKey ?? suggestKey(name)

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await onSave({
        ...(channel ? { channel_id: channelId.trim() || null } : { key }),
        display_name: name,
        media_dir: mediaDir.trim() || null,
        timezone: timezone.trim(),
        slots: splitList(slots),
      })
    } catch (err) {
      setError(err.message)
      setSaving(false)
    }
  }

  return (
    <form className={channel ? 'channel-form' : 'panel'} onSubmit={submit}>
      {!channel && <h2>Add a channel</h2>}
      <div className="field-pair">
        <Field label="Name" htmlFor={`${id}-name`} info="What this app calls the channel. The name on YouTube stays as it is.">
          <input id={`${id}-name`} type="text" required value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        {channel ? (
          <Field
            label="YouTube channel ID (optional)"
            htmlFor={`${id}-channel-id`}
            info="Starts with UC and has 24 characters. When it is set, a sign-in for any other channel is refused."
          >
            <input
              id={`${id}-channel-id`}
              type="text"
              className="path"
              placeholder="UC…"
              value={channelId}
              onChange={(e) => setChannelId(e.target.value)}
            />
          </Field>
        ) : (
          <Field
            label="Key"
            htmlFor={`${id}-key`}
            info="The channel's short name for the command line: a-z, 0-9 and single hyphens."
            hint="It can't be changed later."
          >
            <input
              id={`${id}-key`}
              type="text"
              className="path"
              required
              placeholder="my-channel"
              value={key}
              onChange={(e) => setCustomKey(e.target.value)}
            />
          </Field>
        )}
      </div>
      <Field
        label="Video folder (optional)"
        htmlFor={`${id}-media`}
        info="Where this channel's videos are on this computer. Only the posting queue uses it."
      >
        <input
          id={`${id}-media`}
          type="text"
          className="path"
          placeholder="D:\videos\my-channel"
          value={mediaDir}
          onChange={(e) => setMediaDir(e.target.value)}
        />
      </Field>
      <div className="field-pair">
        <Field
          label="Daily posting times (optional)"
          htmlFor={`${id}-slots`}
          info="When the posting queue schedules videos each day: 24-hour times, separated by commas. Only the queue uses them."
        >
          <input
            id={`${id}-slots`}
            type="text"
            placeholder="07:00, 12:00, 19:00"
            value={slots}
            onChange={(e) => setSlots(e.target.value)}
          />
        </Field>
        <Field
          label="Timezone"
          htmlFor={`${id}-timezone`}
          info="The timezone of the daily posting times. Type a city to search, like Europe/London."
        >
          <input
            id={`${id}-timezone`}
            type="text"
            list="timezones"
            required
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
          />
        </Field>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="button-row">
        <button type="submit" className="primary" disabled={saving}>
          {saving ? 'Saving…' : channel ? 'Save' : 'Add channel'}
        </button>
        {onCancel && (
          <IconButton icon="close" label="Cancel" disabled={saving} onClick={onCancel} />
        )}
      </div>
    </form>
  )
}

// What the server says about a saved sign-in -> pill tone and text.
const SIGN_IN_STATES = {
  checking: ['', 'Checking…'],
  signed_in: ['success', 'Signed in'],
  expired: ['danger', 'Sign-in expired'],
  not_signed_in: ['warning', 'Not signed in'],
  unknown: ['', "Couldn't check"],
}

function SignIn({ channel, signIn, backup, state, busy, onSignIn }) {
  const [tone, text] = SIGN_IN_STATES[state]
  const which = backup ? 'Backup' : 'Main'
  return (
    <li>
      {channel.sign_ins.length > 1 && <span title={signIn.label}>{which}</span>}
      <span className={`pill ${tone}`}>{text}</span>
      <button
        type="button"
        className="secondary small"
        aria-label={`${signIn.signed_in ? 'Sign in again' : 'Sign in with Google'}: ${channel.display_name}, ${which.toLowerCase()}`}
        disabled={busy !== null || Boolean(signIn.missing_client_file)}
        onClick={() => onSignIn(signIn.label)}
      >
        {busy === signIn.label ? 'Waiting for Google…' : signIn.signed_in ? 'Sign in again' : 'Sign in with Google'}
      </button>
    </li>
  )
}

function ChannelRow({ channel, channels, position, active, onChange }) {
  const [states, setStates] = useState(null) // sign-in label -> state, null while checking
  const [metaStatus, setMetaStatus] = useState(null) // null while checking
  const [threadsStatus, setThreadsStatus] = useState(null)
  const [editing, setEditing] = useState(false)
  const typed = useRef(false) // the open form has something in it that closing would lose
  const [removing, setRemoving] = useState(false)
  const [busy, setBusy] = useState(null) // 'move' | 'remove' | 'confirm' | the label being signed in
  const [account, setAccount] = useState(null) // the YouTube channel just signed in to
  const [error, setError] = useState(null)

  // Checked whenever the screen is opened, and after anything here changed the channels.
  useEffect(() => {
    if (!active) return
    let current = true
    getSignInStates(channel.key)
      .catch(() => Object.fromEntries(channel.sign_ins.map((s) => [s.label, 'unknown'])))
      .then((result) => current && setStates(result))
    const check = (ask, set) =>
      ask(channel.key)
        .catch((err) => ({ state: 'unknown', problem: err.message, reconnect_by: null }))
        .then((result) => current && set(result))
    if (channel.meta) check(getMetaStatus, setMetaStatus)
    if (channel.threads) check(getThreadsStatus, setThreadsStatus)
    return () => {
      current = false
      setStates(null)
      setMetaStatus(null)
      setThreadsStatus(null)
    }
  }, [active, channel])

  const signIns = channel.sign_ins.map((s, i) => ({
    signIn: s,
    backup: i > 0,
    state: s.signed_in ? (states?.[s.label] ?? 'checking') : 'not_signed_in',
  }))
  // The row itself only shows what needs doing. All sign-ins are listed under Edit.
  const toFix = signIns.filter((s) => ['expired', 'not_signed_in'].includes(s.state))
  const [tone, text] = SIGN_IN_STATES[signIns.find((s) => s.state !== 'signed_in')?.state ?? 'signed_in']

  async function run(what, action) {
    setBusy(what)
    setError(null)
    try {
      await action()
      onChange()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(null)
    }
  }

  function handleSignIn(label) {
    setAccount(null)
    run(label, async () => setAccount(await signInChannel(channel.key, label)))
  }

  function toggle() {
    typed.current = false
    setEditing(!editing)
    setRemoving(false)
  }

  function moveUp() {
    const keys = channels.map((c) => c.key)
    keys.splice(position - 1, 2, keys[position], keys[position - 1])
    return orderChannels(keys)
  }

  const signInList = (list) => (
    <ul className="sign-ins">
      {list.map((s) => (
        <SignIn key={s.signIn.label} channel={channel} busy={busy} onSignIn={handleSignIn} {...s} />
      ))}
    </ul>
  )

  return (
    <li className="queue-item">
      <RowHead className="channel-row" onToggle={() => typed.current || toggle()}>
        <span className="avatar" aria-hidden="true">
          {[...channel.display_name][0]}
        </span>
        <div className="row-main">
          <strong>
            {channel.display_name} {position === 0 && <span className="count">Default</span>}
          </strong>
          <p className="hint">
            <code>{channel.key}</code>
            {channel.platforms.length > 1 && ` · ${platformList(channel.platforms)}`}
            {channel.slots.length > 0 && ` · Posts at ${channel.slots.join(', ')} (${channel.timezone})`}
          </p>
        </div>
        {!editing &&
          Object.entries({ Facebook: metaStatus, Threads: threadsStatus })
            .filter(([, status]) => status?.state === 'broken')
            .map(([name]) => (
              <button key={name} type="button" className="secondary small" onClick={toggle}>
                <span className="pill danger">{name}: reconnect</span>
              </button>
            ))}
        {!editing && (toFix.length > 0 ? signInList(toFix) : <span className={`pill ${tone}`}>{text}</span>)}
        <IconButton
          icon={editing ? 'close' : 'pencil'}
          label={editing ? 'Close' : 'Edit'}
          name={`${editing ? 'Close' : 'Edit'} ${channel.display_name}`}
          aria-expanded={editing}
          onClick={toggle}
        />
      </RowHead>

      {channel.sign_ins.some((s) => s.label === busy) && (
        <p className="hint" role="status">
          Google&apos;s page opened in your browser. Pick the account and channel for {channel.display_name}.
        </p>
      )}
      {account && (
        <Notice tone="success">
          <p>
            Signed in to the YouTube channel <strong>{account.title}</strong>.
            {!channel.channel_id && ' Is that the right one? If not, sign in again.'}
          </p>
          {!channel.channel_id && (
            <button
              type="button"
              className="secondary small"
              disabled={busy !== null}
              onClick={() => run('confirm', () => updateChannel(channel.key, { ...channel, channel_id: account.id }))}
            >
              Yes, always use this channel
            </button>
          )}
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}

      {editing && (
        <div className="row-editor" onInput={() => (typed.current = true)}>
          <ChannelForm
            channel={channel}
            onSave={async (settings) => {
              await updateChannel(channel.key, settings)
              typed.current = false
              setEditing(false)
              onChange()
            }}
          />
          <section>
            <div className="with-info">
              <h3>Google sign-in</h3>
              {signIns.length > 1 && (
                <Info label="the backup sign-in">
                  The backup is used when the main one reaches YouTube&apos;s daily limit.
                </Info>
              )}
            </div>
            {signInList(signIns)}
          </section>
          <ConnectMeta channel={channel} channels={channels} status={metaStatus} onChange={onChange} />
          <ConnectThreads channel={channel} channels={channels} status={threadsStatus} onChange={onChange} />
          {channels.length > 1 && (
            <section>
              <h3>Channel list</h3>
              {removing ? (
                <>
                  <p>
                    Remove {channel.display_name} from this app? Nothing changes on YouTube. Its saved sign-in and post
                    history stay on this computer.
                  </p>
                  <div className="button-row">
                    <button
                      type="button"
                      className="primary small"
                      disabled={busy !== null}
                      onClick={() => run('remove', () => removeChannel(channel.key))}
                    >
                      {busy === 'remove' ? 'Removing…' : 'Remove channel'}
                    </button>
                    <button type="button" className="secondary small" disabled={busy !== null} onClick={() => setRemoving(false)}>
                      Keep it
                    </button>
                  </div>
                </>
              ) : (
                <div className="button-row">
                  {position > 0 && (
                    <IconButton
                      icon="up"
                      label="Move up"
                      name={`Move ${channel.display_name} up`}
                      disabled={busy !== null}
                      onClick={() => run('move', moveUp)}
                    />
                  )}
                  <IconButton
                    icon="trash"
                    label="Remove…"
                    name={`Remove ${channel.display_name}…`}
                    disabled={busy !== null}
                    onClick={() => setRemoving(true)}
                  />
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </li>
  )
}

// Posts that wait on this computer go out while the app is open. This also covers the rest.
function WakeTask() {
  const [task, setTask] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    let current = true
    getWakeTask()
      .then((found) => current && setTask(found))
      .catch(() => {}) // the switch just isn't shown
    return () => {
      current = false
    }
  }, [])

  if (!task?.available) return null

  async function toggle() {
    setBusy(true)
    setError(null)
    try {
      setTask(await setWakeTask(!task.on))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel">
      <div className="channel-row">
        <div className="row-main">
          <strong>Send waiting posts when the app is closed</strong>
          <p className="hint">
            Adds a Windows task that can wake the PC from sleep. It can&apos;t start a PC that is shut down.
          </p>
        </div>
        <span className={task.on ? 'pill success' : 'pill'}>{task.on ? 'On' : 'Off'}</span>
        <button type="button" className="secondary small" disabled={busy} onClick={toggle}>
          {task.on ? 'Turn off' : 'Turn on'}
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
    </section>
  )
}

export default function Admin({ active, channels, loading, onChannelsChange }) {
  const [added, setAdded] = useState(null)
  const [adding, setAdding] = useState(false)
  const missingFiles = [
    ...new Set((channels ?? []).flatMap((c) => c.sign_ins.map((s) => s.missing_client_file).filter(Boolean))),
  ]

  return (
    <>
      <PageHeader
        title="Admin"
        actions={
          (loading || channels?.length > 0) &&
          !adding && (
            <button type="button" className="primary with-icon" disabled={loading} onClick={() => setAdding(true)}>
              <Icon name="plus" />
              Add a channel
            </button>
          )
        }
      >
        Your channels, saved in <code>channels.yaml</code> on this computer. The first one is the default.
      </PageHeader>

      <datalist id="timezones">
        {TIMEZONES.map((t) => (
          <option key={t} value={t} />
        ))}
      </datalist>

      <div className="sections">
        {missingFiles.length > 0 && (
          <Notice tone="warning">
            <p>
              To sign in, create an OAuth client (type: Desktop app) in{' '}
              <a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noreferrer">
                Google Cloud Console
              </a>
              , download its JSON file, save it here and reload this page:
            </p>
            {missingFiles.map((path) => (
              <code key={path}>{path}</code>
            ))}
          </Notice>
        )}
        {added && (
          <Notice tone="success">
            <p>Added {added.display_name}. Sign it in next, in the list below.</p>
          </Notice>
        )}
        {(adding || channels?.length === 0) && (
          <ChannelForm
            onCancel={channels?.length > 0 ? () => setAdding(false) : undefined}
            onSave={async (settings) => {
              setAdded(await addChannel(settings))
              setAdding(false)
              onChannelsChange()
            }}
          />
        )}
        {loading && <ChannelsSkeleton />}
        {channels?.length > 0 && (
          <ul className="rows panel">
            {channels.map((c, i) => (
              <ChannelRow key={c.key} channel={c} channels={channels} position={i} active={active} onChange={onChannelsChange} />
            ))}
          </ul>
        )}
        {channels?.some((c) => c.platforms.includes('instagram')) && <WakeTask />}
      </div>
    </>
  )
}
