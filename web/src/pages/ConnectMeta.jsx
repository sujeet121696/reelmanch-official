import { useEffect, useState } from 'react'
import { connectMeta, disconnectMeta, findMetaPages, getMetaApp, saveMetaApp } from '../api'
import Field from '../Field'
import { LineSkeleton } from '../Skeleton'
import { IconButton, Notice } from '../ui'
import Connection, { Permissions, othersWhere } from './Connection'

const PERMISSIONS = [
  'pages_show_list',
  'pages_read_engagement',
  'pages_manage_posts',
  'instagram_basic',
  'instagram_content_publish',
]
const PORTFOLIO_PERMISSIONS = ['business_management', 'ads_management', 'ads_read']

// The user's own Meta app, an access token, then the Page. The token stays in this form until
// the server has swapped it for a lasting one.
function ConnectForm({ channel, channels, onDone, onCancel }) {
  const id = `meta-${channel.key}`
  const [savedApp, setSavedApp] = useState(undefined) // its App ID, null without one
  const [changingApp, setChangingApp] = useState(false)
  const [appId, setAppId] = useState('')
  const [secret, setSecret] = useState('')
  const [token, setToken] = useState('')
  const [pages, setPages] = useState(null)
  const [pageId, setPageId] = useState('')
  const [busy, setBusy] = useState(null) // 'app' | 'find' | 'connect'
  const [error, setError] = useState(null) // { step, message }

  useEffect(() => {
    let current = true
    getMetaApp()
      .then((app) => current && setSavedApp(app.app_id))
      .catch((err) => {
        if (!current) return
        setSavedApp(null)
        setError({ step: 'app', message: err.message })
      })
    return () => {
      current = false
    }
  }, [])

  async function run(step, action) {
    setBusy(step)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError({ step, message: err.message })
    } finally {
      setBusy(null)
    }
  }

  const submit = (step, action) => (e) => {
    e.preventDefault()
    run(step, action)
  }

  const problem = (step) => error?.step === step && <Notice tone="error">{error.message}</Notice>
  const usersOf = (page) => othersWhere(channels, channel, (c) => c.meta?.page_id === page)
  const askApp = savedApp === null || changingApp

  return (
    <div className="steps connect">
      <form
        onSubmit={submit('app', async () => {
          setSavedApp((await saveMetaApp(appId, secret)).app_id)
          setSecret('')
          setChangingApp(false)
          setPages(null)
        })}
      >
        <h4>Your Meta app</h4>
        {askApp ? (
          <>
            <p>
              You make this once, for all your channels. <a href="/help/meta">See the steps</a>, then copy both values
              from{' '}
              <a href="https://developers.facebook.com/apps/" target="_blank" rel="noreferrer">
                your Meta apps
              </a>
              .
            </p>
            <div className="field-pair">
              <Field label="App ID" htmlFor={`${id}-app`} info="A number. Meta shows it at the top of your app's page.">
                <input
                  id={`${id}-app`}
                  type="text"
                  inputMode="numeric"
                  required
                  value={appId}
                  onChange={(e) => setAppId(e.target.value)}
                />
              </Field>
              <Field
                label="App secret"
                htmlFor={`${id}-secret`}
                info="Under App settings, Basic. It is saved in the secrets folder on this computer and never shown again."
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
            </div>
            {problem('app')}
            <div className="button-row">
              <button type="submit" className="primary small" disabled={busy !== null}>
                {busy === 'app' ? 'Checking with Meta…' : 'Save app'}
              </button>
              {changingApp && <IconButton icon="close" label="Cancel" onClick={() => setChangingApp(false)} />}
            </div>
          </>
        ) : savedApp ? (
          <p>
            Saved: App ID <code>{savedApp}</code>.{' '}
            <button type="button" className="link" onClick={() => setChangingApp(true)}>
              Use another
            </button>
          </p>
        ) : (
          <LineSkeleton label="Looking for a saved app…" width={260} />
        )}
      </form>

      {savedApp && !askApp && (
        <form
          onSubmit={submit('find', async () => {
            const found = await findMetaPages(token)
            setPages(found)
            // Never a guess: only the Page this channel already has is picked.
            setPageId(found.find((p) => p.can_post && p.id === channel.meta?.page_id)?.id ?? '')
          })}
        >
          <h4>Access token</h4>
          <p>
            In Meta&apos;s{' '}
            <a href="https://developers.facebook.com/tools/explorer" target="_blank" rel="noreferrer">
              Graph API Explorer
            </a>
            , pick your app, add these permissions and press Generate Access Token:
          </p>
          <Permissions names={PERMISSIONS} />
          <p>If the Page is in a business portfolio (Meta Business Suite), add these too:</p>
          <Permissions names={PORTFOLIO_PERMISSIONS} />
          <Field
            label="Access token"
            htmlFor={`${id}-token`}
            info="It only lasts about an hour or two. The app swaps it for a lasting one, which stays on this computer."
          >
            <input
              id={`${id}-token`}
              type="password"
              autoComplete="off"
              required
              value={token}
              onChange={(e) => {
                setToken(e.target.value)
                setPages(null)
              }}
            />
          </Field>
          {problem('find')}
          {!pages && (
            <div className="button-row">
              <button type="submit" className="primary small" disabled={busy !== null}>
                {busy === 'find' ? 'Asking Meta…' : 'Find my accounts'}
              </button>
            </div>
          )}
        </form>
      )}

      {pages && !askApp && (
        <form
          onSubmit={submit('connect', async () => {
            await connectMeta(channel.key, token, pageId)
            onDone()
          })}
        >
          <h4>The Page for {channel.display_name}</h4>
          <fieldset className="tiles one-per-line" aria-label="Page">
            {pages.map((p) => {
              const usedBy = usersOf(p.id)
              return (
                <label key={p.id} className="tile">
                  <input
                    type="radio"
                    name={`${id}-page`}
                    value={p.id}
                    checked={pageId === p.id}
                    disabled={!p.can_post}
                    onChange={() => setPageId(p.id)}
                  />
                  <span>
                    <strong>{p.name}</strong>
                    <small>
                      {!p.can_post
                        ? "Your Facebook account can't post on this Page."
                        : p.has_instagram
                          ? `Instagram: ${p.instagram_name ? `@${p.instagram_name}` : 'linked'}`
                          : 'No Instagram account is linked. Facebook only.'}
                    </small>
                    {usedBy && <small>Already used by {usedBy}</small>}
                  </span>
                </label>
              )
            })}
          </fieldset>
          {usersOf(pageId) && (
            <Notice tone="warning">
              {usersOf(pageId)} already posts to this Page. If you connect it here too, posts of both channels go there.
            </Notice>
          )}
          {problem('connect')}
          <div className="button-row">
            <button type="submit" className="primary small" disabled={busy !== null || !pageId}>
              {busy === 'connect' ? 'Connecting…' : `Connect to ${channel.display_name}`}
            </button>
          </div>
          <p className="hint">Nothing is posted when you connect.</p>
        </form>
      )}
      {onCancel && (
        <div className="button-row">
          <button type="button" className="secondary small" disabled={busy !== null} onClick={onCancel}>
            Cancel
          </button>
        </div>
      )}
    </div>
  )
}

// A channel's Facebook Page and Instagram account, in its settings on the Admin screen.
export default function ConnectMeta({ channel, channels, status, onChange }) {
  const { meta } = channel
  const sharedWith = meta && othersWhere(channels, channel, (c) => c.meta?.page_id === meta.page_id)
  return (
    <Connection
      title="Facebook and Instagram"
      intro="Post this channel's videos as Reels on a Facebook Page and the Instagram account linked to it."
      accounts={
        meta && {
          Facebook: meta.page_name,
          Instagram: meta.has_instagram
            ? meta.instagram_name
              ? `@${meta.instagram_name}`
              : 'Linked'
            : 'No account linked to this Page',
        }
      }
      note={sharedWith && `This Page is also connected to ${sharedWith}, so posts of both go there. If that is a mistake, press Reconnect.`}
      status={status}
      dateLabel="Reconnect by"
      form={(props) => <ConnectForm channel={channel} channels={channels} {...props} />}
      onDisconnect={() => disconnectMeta(channel.key)}
      onChange={onChange}
    />
  )
}
