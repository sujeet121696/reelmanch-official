import { useEffect, useState } from 'react'
import { getNewPosts, planPosts, schedulePosts } from '../api'
import Info from '../Info'
import { PLATFORMS, platformList, platformName } from '../platforms'
import { ChoicesSkeleton } from '../Skeleton'
import { IconButton, Notice } from '../ui'

// What the plan says about one post on one platform.
function Cell({ item }) {
  if (!item) return <span className="muted">Not chosen</span>
  if (!item.skip_reason) return <span className="pill success">Ready</span>
  return (
    <>
      <span className={item.refused ? 'pill danger' : 'pill'}>{item.refused ? "Doesn't fit" : 'Skipped'}</span>
      <small>{item.skip_reason}</small>
    </>
  )
}

// The plan, a row for each post and a column for each platform.
function PlanTable({ plan, platforms, formatTime }) {
  const rows = [...new Set(plan.map((item) => item.post_key))].map((key) => {
    const items = plan.filter((item) => item.post_key === key)
    return { key, title: items[0].title, at: items.find((item) => item.publish_at)?.publish_at, items }
  })
  return (
    <table className="plan">
      <thead>
        <tr>
          <th scope="col">Post</th>
          <th scope="col">Time</th>
          {platforms.map((p) => (
            <th key={p} scope="col">
              {platformName(p)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(({ key, title, at, items }) => (
          <tr key={key}>
            <th scope="row">
              {title || key}
              {title && <small>{key}</small>}
            </th>
            <td data-label="Time">{at ? formatTime(at) : 'None'}</td>
            {platforms.map((p) => (
              <td key={p} data-label={platformName(p)}>
                <Cell item={items.find((item) => item.platform === p)} />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const count = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`

// Queues post folders: pick them, look at the plan, then upload exactly that plan.
// `formatTime` shows a time in the channel's timezone.
export default function AddPosts({ channel, uploading, formatTime, onUploading, onDone, onClose }) {
  const ready = Boolean(channel.media_dir && channel.slots.length)
  const [posts, setPosts] = useState(null)
  const [chosen, setChosen] = useState([])
  const [plan, setPlan] = useState(null)
  const [planning, setPlanning] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    if (!ready) return
    let current = true
    getNewPosts(channel.key)
      .then((found) => current && setPosts(found))
      .catch((err) => current && setError(err.message))
    return () => {
      current = false
    }
  }, [channel.key, ready])

  const usable = (posts ?? []).filter((p) => !p.problem)
  const broken = (posts ?? []).filter((p) => p.problem)
  // In the order they are listed, which is the order they get their times in.
  const keys = usable.map((p) => p.post_key).filter((key) => chosen.includes(key))
  const todo = (plan ?? []).filter((item) => !item.skip_reason)
  const platforms = Object.keys(PLATFORMS).filter(
    (p) => channel.platforms.includes(p) || plan?.some((item) => item.platform === p),
  )

  function toggle(key) {
    setPlan(null)
    setChosen(chosen.includes(key) ? chosen.filter((k) => k !== key) : [...chosen, key])
  }

  async function handlePlan() {
    setPlanning(true)
    setError(null)
    try {
      setPlan(await planPosts(channel.key, keys))
    } catch (err) {
      setError(err.message)
    } finally {
      setPlanning(false)
    }
  }

  async function handleUpload() {
    setError(null)
    onUploading()
    try {
      const approved = todo.map(({ post_key, platform, publish_at }) => ({ post_key, platform, publish_at }))
      onDone(await schedulePosts(channel.key, keys, approved))
    } catch (err) {
      setPlan(null)
      setError(err.message)
      onDone(null)
    }
  }

  return (
    <section className="panel add-posts" aria-label="Add posts">
      <div className="with-info">
        <h2>Add posts</h2>
        <Info label="adding posts">
          The posts you pick get the next free posting times, in the order shown. A post goes to every platform in its
          post.yaml at the same time. Nothing is uploaded until you have seen the plan, and nobody sees a video before
          its time.
        </Info>
      </div>
      {!ready && (
        <p>
          The queue needs this channel&apos;s video folder and daily posting times. Set both in <a href="/admin">Admin</a>.
        </p>
      )}
      {ready && !posts && !error && <ChoicesSkeleton label={`Looking in ${channel.media_dir}…`} />}
      {posts?.length === 0 && (
        <p>
          No new posts in <code>{channel.media_dir}</code>. A post is a folder with a video and a <code>post.yaml</code>{' '}
          file. See <a href="/help/queue">how to make one</a>.
        </p>
      )}

      {!plan && usable.length > 0 && (
        <>
          <fieldset>
            <legend>Pick the posts to schedule</legend>
            <label className="choice">
              <input
                type="checkbox"
                checked={keys.length === usable.length}
                onChange={() => setChosen(keys.length === usable.length ? [] : usable.map((p) => p.post_key))}
              />
              <span>All {usable.length}</span>
            </label>
            {usable.map((p) => (
              <label key={p.post_key} className="choice">
                <input type="checkbox" checked={chosen.includes(p.post_key)} onChange={() => toggle(p.post_key)} />
                <span>
                  {p.title}
                  <small>{p.post_key}</small>
                </span>
              </label>
            ))}
          </fieldset>
        </>
      )}
      {!plan && broken.length > 0 && (
        <Notice tone="warning">
          <p>These can&apos;t be scheduled until their post.yaml is fixed:</p>
          {broken.map((p) => (
            <p key={p.post_key}>
              <code>{p.post_key}</code>: {p.problem}
            </p>
          ))}
        </Notice>
      )}

      {plan && (
        <>
          <PlanTable plan={plan} platforms={platforms} formatTime={formatTime} />
          <p className="hint">
            {todo.length === 0
              ? 'Nothing to send.'
              : `${count(new Set(todo.map((item) => item.post_key)).size, 'post')}, ${count(todo.length, 'upload')} to ${platformList(platforms.filter((p) => todo.some((item) => item.platform === p)))}. A problem on one platform doesn't stop the others.`}
            {todo.some((item) => item.platform === 'instagram') &&
              " Posts for Instagram and Threads wait here until their time, so keep the PC on."}
          </p>
        </>
      )}

      {error && <Notice tone="error">{error}</Notice>}
      <div className="button-row">
        {plan ? (
          <>
            {todo.length > 0 && (
              <button type="button" className="primary" disabled={uploading} onClick={handleUpload}>
                {uploading ? 'Uploading…' : `Schedule ${count(todo.length, 'upload')}`}
              </button>
            )}
            <IconButton icon="back" label="Back" disabled={uploading} onClick={() => setPlan(null)} />
          </>
        ) : (
          usable.length > 0 && (
            <button type="button" className="primary" disabled={planning || uploading || keys.length === 0} onClick={handlePlan}>
              {planning ? 'Working out the times…' : 'Show the plan'}
            </button>
          )
        )}
        <IconButton icon="close" label="Close" name="Close Add posts" disabled={uploading} onClick={onClose} />
      </div>
    </section>
  )
}
