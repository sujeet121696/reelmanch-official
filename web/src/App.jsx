import { useCallback, useEffect, useState } from 'react'
import { getChannels } from './api'
import { APP_NAME } from './brand'
import Field from './Field'
import Icon from './icons'
import Admin from './pages/Admin'
import Analytics from './pages/Analytics'
import Comments from './pages/Comments'
import Edit from './pages/Edit'
import Help from './pages/Help'
import Queue from './pages/Queue'
import Upload from './pages/Upload'
import Videos from './pages/Videos'
import { usePath } from './router'
import {
  CommentsStartSkeleton,
  QueueSkeleton,
  ScreenSkeleton,
  StatsSkeleton,
  UploadSkeleton,
  VideosSkeleton,
} from './Skeleton'
import ThemeSwitch from './ThemeSwitch'
import { ErrorBoundary, Notice } from './ui'

// perChannel: the screen shows one channel's data, so it gets a separate instance per channel.
// Results, drafts and requests still in flight belong to the channel they were started for and
// can never be sent as another one.
//
// The menu shows them in this order, which is the order of the work, under a title per `group`.
// Phones have room for four; `more` puts a screen behind the More button there.
//
// skeleton: what a screen that needs a channel shows until the channels are known, with how wide the buttons
// next to its title are.
const TABS = {
  edit: { label: 'Edit', group: 'Create', component: Edit, more: true },
  upload: { label: 'Upload', group: 'Create', component: Upload, skeleton: <UploadSkeleton />, buttons: [] },
  queue: { label: 'Queue', group: 'Manage', component: Queue, perChannel: true, skeleton: <QueueSkeleton />, buttons: [124, 38, 122] },
  videos: { label: 'Videos', group: 'Manage', component: Videos, perChannel: true, skeleton: <VideosSkeleton />, buttons: [38] },
  comments: { label: 'Comments', group: 'Audience', component: Comments, perChannel: true, skeleton: <CommentsStartSkeleton />, buttons: [142] },
  analytics: {
    label: 'Analytics',
    group: 'Audience',
    component: Analytics,
    perChannel: true,
    more: true,
    skeleton: <StatsSkeleton />,
    buttons: [320, 100],
  },
  admin: { label: 'Admin', group: 'Setup', component: Admin, more: true },
  help: { label: 'Help', group: 'Setup', component: Help, more: true },
}

const GROUPS = [...new Set(Object.values(TABS).map((t) => t.group))]

const CHANNEL_KEY = 'creator-ops-channel'

// Screens that work without any channel set up.
const NO_CHANNEL = ['edit', 'admin', 'help']

function savedChannel() {
  try {
    return localStorage.getItem(CHANNEL_KEY)
  } catch {
    return null
  }
}

export default function App() {
  const [screen, topic] = usePath()
  const tab = Object.hasOwn(TABS, screen ?? '') ? screen : 'upload'
  const [channels, setChannels] = useState(null)
  const [channelKey, setChannelKey] = useState('')
  const [error, setError] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false) // the rest of the screens, on phones
  // Screens opened so far. They stay mounted (hidden), so switching screens or channels
  // doesn't lose a half-written form, a reply or a running job.
  const [opened, setOpened] = useState([])

  const loadChannels = useCallback(() => {
    getChannels()
      .then((list) => {
        setChannels(list)
        setChannelKey((current) => {
          const wanted = current || savedChannel()
          return list.some((c) => c.key === wanted) ? wanted : (list[0]?.key ?? '')
        })
        setError(null)
      })
      .catch((err) => setError(err.message))
  }, [])

  useEffect(() => {
    loadChannels()
  }, [loadChannels])

  useEffect(() => {
    document.title = `${TABS[tab].label} · ${APP_NAME}`
    window.scrollTo(0, 0)
  }, [tab, topic])

  function selectChannel(key) {
    setChannelKey(key)
    try {
      localStorage.setItem(CHANNEL_KEY, key)
    } catch {
      // storage unavailable: the choice still applies for this visit
    }
  }

  const channel = channels?.find((c) => c.key === channelKey) ?? null
  const needsChannel = !NO_CHANNEL.includes(tab)
  const loading = !channels && !error
  const showPage = channel || !needsChannel
  const current = TABS[tab].perChannel ? `${tab}:${channelKey}` : tab
  if (showPage && !opened.includes(current)) setOpened([...opened, current])

  return (
    <div className="app">
      <a className="skip-link" href="#main" onClick={(e) => {
        e.preventDefault()
        document.getElementById('main').focus()
      }}>
        Skip to content
      </a>

      <aside className="sidebar">
        <a className="brand" href="/" aria-label={`${APP_NAME} home`}>
          <img src="/favicon.svg" alt="" />
          <span>{APP_NAME}</span>
        </a>

        <div className="channel-picker">
          <Field label="Channel" htmlFor="channel" info="The channel every screen works with. Add or change channels in Admin.">
            <select
              id="channel"
              value={channelKey}
              disabled={!channels?.length}
              onChange={(e) => selectChannel(e.target.value)}
            >
              {!channels?.length && <option value="">{channels ? 'No channels' : 'Loading…'}</option>}
              {channels?.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.display_name}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <nav aria-label="Screens" className={menuOpen ? 'open' : undefined}>
          {GROUPS.map((group) => (
            <div key={group} className="nav-group" role="group" aria-label={group}>
              <p aria-hidden="true">{group}</p>
              {Object.entries(TABS)
                .filter(([, t]) => t.group === group)
                .map(([key, { label, more }]) => (
                  <a
                    key={key}
                    href={`/${key}`}
                    className={more ? 'in-more' : undefined}
                    aria-current={key === tab ? 'page' : undefined}
                    onClick={() => setMenuOpen(false)}
                  >
                    <Icon name={key} />
                    <span>{label}</span>
                    {key === 'upload' && uploading && (
                      <span className="busy-dot" role="img" aria-label="Upload in progress" />
                    )}
                  </a>
                ))}
            </div>
          ))}
          <button
            type="button"
            className={TABS[tab].more ? 'nav-more current' : 'nav-more'}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(!menuOpen)}
          >
            <Icon name="more" />
            <span>More</span>
          </button>
        </nav>

        <ThemeSwitch />
      </aside>

      <main id="main" tabIndex={-1}>
        {error && (
          <Notice tone="error">
            <p>{error}</p>
            <button type="button" className="secondary small" onClick={() => {
              setError(null)
              loadChannels()
            }}>
              Try again
            </button>
          </Notice>
        )}
        {channels?.length === 0 && needsChannel && (
          <Notice tone="warning">
            <p>
              No channels yet. <a href="/admin">Add one</a>, or read <a href="/help/start">how to start</a>.
            </p>
          </Notice>
        )}

        {loading && needsChannel && (
          <ScreenSkeleton title={TABS[tab].label} buttons={TABS[tab].buttons}>
            {TABS[tab].skeleton}
          </ScreenSkeleton>
        )}

        {opened.map((id) => {
          const [key, ownChannel] = id.split(/:(.*)/)
          const Page = TABS[key].component
          const active = id === current && Boolean(showPage)
          const pageChannel = ownChannel ? channels?.find((c) => c.key === ownChannel) : channel
          if (TABS[key].perChannel && !pageChannel) return null
          return (
            <div key={id} hidden={!active}>
              <ErrorBoundary>
                <Page
                  active={active}
                  channel={pageChannel}
                  channels={channels}
                  loading={loading}
                  onChannelsChange={loadChannels}
                  onBusy={setUploading}
                />
              </ErrorBoundary>
            </div>
          )
        })}
      </main>
    </div>
  )
}
