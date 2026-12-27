import { useRef, useState } from 'react'
import { draftReply, getUnansweredComments, postReply, scanChannelComments } from '../api'
import Field from '../Field'
import Icon from '../icons'
import { extractVideoId } from '../search'
import { CommentsSkeleton, ScanSkeleton } from '../Skeleton'
import { Empty, IconButton, Notice, PageHeader } from '../ui'

const VIDEO_ID = /^[\w-]{11}$/

function CommentCard({ comment, channel, onSettled }) {
  const [text, setText] = useState('')
  const [draftError, setDraftError] = useState(null)
  const [drafting, setDrafting] = useState(false)
  const [posting, setPosting] = useState(false)
  const [postError, setPostError] = useState(null)
  const [status, setStatus] = useState('pending') // pending | posted | skipped

  function settle(next) {
    setStatus(next)
    onSettled(comment.id, next)
  }

  async function handleDraft() {
    setDrafting(true)
    setDraftError(null)
    try {
      const res = await draftReply(comment.text)
      if (res.draft) {
        setText(res.draft)
      } else {
        setDraftError(res.error || 'No draft available.')
      }
    } catch (err) {
      setDraftError(err.message)
    } finally {
      setDrafting(false)
    }
  }

  async function handlePost() {
    if (!text.trim()) return
    setPosting(true)
    setPostError(null)
    try {
      await postReply(channel.key, comment.id, text)
      settle('posted')
    } catch (err) {
      setPostError(err.message)
    } finally {
      setPosting(false)
    }
  }

  return (
    <li className={`panel comment ${status}`}>
      <p className="comment-author">{comment.author}</p>
      <p className="comment-text">{comment.text}</p>

      {status === 'posted' && (
        <Notice tone="success">
          Posted as {channel.display_name}: “{text}”
        </Notice>
      )}

      {status === 'skipped' && (
        <p className="muted">
          Skipped.{' '}
          <button type="button" className="link" onClick={() => settle('pending')}>
            Reply after all
          </button>
        </p>
      )}

      {status === 'pending' && (
        <>
          <Field
            label={`Reply to ${comment.author}`}
            htmlFor={`reply-${comment.id}`}
            info="Your public reply to this comment. Nothing is posted until you press Post reply."
          >
            <textarea
              id={`reply-${comment.id}`}
              placeholder="Type a reply, or draft one"
              value={text}
              readOnly={drafting || posting}
              onChange={(e) => setText(e.target.value)}
            />
          </Field>
          <div className="button-row">
            <button type="button" className="primary" onClick={handlePost} disabled={posting || !text.trim()}>
              {posting ? 'Posting…' : 'Post reply'}
            </button>
            {!text && (
              <button type="button" className="secondary with-icon" disabled={drafting} onClick={handleDraft}>
                <Icon name="sparkle" />
                {drafting ? 'Drafting…' : 'Draft with AI'}
              </button>
            )}
            <IconButton icon="skip" label="Skip" disabled={posting || drafting} onClick={() => settle('skipped')} />
          </div>
          {draftError && <Notice tone="error">{draftError}</Notice>}
          {postError && <Notice tone="error">{postError}</Notice>}
        </>
      )}
    </li>
  )
}

// App.jsx mounts one instance of this screen per channel, so `channel` never changes under the
// loaded comments: a reply always goes out as the channel its comment was loaded for.
export default function Comments({ active, channel }) {
  const [videoId, setVideoId] = useState('')
  const [loaded, setLoaded] = useState(null) // { videoId, comments }
  const [settled, setSettled] = useState(() => new Set())
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const latest = useRef(0)

  const [scanResults, setScanResults] = useState(null)
  const [scanning, setScanning] = useState(false)
  const [scanError, setScanError] = useState(null)

  async function loadComments(value) {
    const id = ++latest.current
    setLoading(true)
    setError(null)
    setLoaded(null)
    setSettled(new Set())
    try {
      const comments = await getUnansweredComments(channel.key, value)
      if (id === latest.current) setLoaded({ videoId: extractVideoId(value), comments })
    } catch (err) {
      if (id === latest.current) setError(err.message)
    } finally {
      if (id === latest.current) setLoading(false)
    }
  }

  function handleLoad(e) {
    e.preventDefault()
    loadComments(videoId)
  }

  async function handleScan() {
    setScanning(true)
    setScanError(null)
    setScanResults(null)
    try {
      setScanResults(await scanChannelComments(channel.key))
    } catch (err) {
      setScanError(err.message)
    } finally {
      setScanning(false)
    }
  }

  function handlePickScanResult(id) {
    setVideoId(id)
    loadComments(id)
  }

  function handleSettled(id, status) {
    setSettled((current) => {
      const next = new Set(current)
      if (status === 'pending') next.delete(id)
      else next.add(id)
      return next
    })
    if (status === 'posted') {
      setScanResults((results) =>
        results?.map((r) =>
          r.video_id === loaded.videoId ? { ...r, unanswered_count: Math.max(0, r.unanswered_count - 1) } : r,
        ),
      )
    }
  }

  const left = loaded ? loaded.comments.length - settled.size : 0

  return (
    <>
      <PageHeader
        title="Comments"
        actions={
          <button type="button" className="primary with-icon" onClick={handleScan} disabled={scanning}>
            <Icon name="search" />
            {scanning ? 'Scanning…' : 'Scan channel'}
          </button>
        }
      >
        Scan channel finds every video with comments nobody has answered. You reply as this channel. Nothing is posted until you press Post reply.
      </PageHeader>

      <div className="split comments-layout">
        <div className="split-side">
          <section className="panel" aria-label="Choose a video">
            {(scanning || scanError || scanResults) && (
              <div className="scan">
                {scanning && <ScanSkeleton />}
                {scanError && <Notice tone="error">{scanError}</Notice>}
                {scanResults?.length === 0 && (
                  <Notice tone="success">No unanswered comments found on any video.</Notice>
                )}
                {scanResults?.length > 0 && (
                  <>
                    <h2>Videos with unanswered comments</h2>
                    <ul className="scan-results">
                      {scanResults.map((r) => (
                        <li key={r.video_id}>
                          <button
                            type="button"
                            aria-current={loaded?.videoId === r.video_id ? 'true' : undefined}
                            onClick={() => handlePickScanResult(r.video_id)}
                          >
                            <span>{r.title}</span>
                            <span className="count" aria-label={`${r.unanswered_count} unanswered`}>
                              {r.unanswered_count}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            )}
            <form className="one-video" onSubmit={handleLoad}>
              <Field
                label="Or one video: its URL or ID"
                htmlFor={`video-id-${channel.key}`}
                info="The video whose comments you want to answer. Paste its YouTube address or just its ID."
              >
                <input
                  id={`video-id-${channel.key}`}
                  type="text"
                  placeholder="https://youtu.be/…"
                  value={videoId}
                  onChange={(e) => setVideoId(e.target.value)}
                  required
                />
              </Field>
              <button type="submit" className="secondary" disabled={loading || !videoId.trim()}>
                {loading ? 'Loading…' : 'Load unanswered comments'}
              </button>
            </form>
          </section>

          {loading && VIDEO_ID.test(extractVideoId(videoId)) && <div className="video-embed" />}
          {/* Only while the screen is open: a hidden player would keep playing. */}
          {active && loaded && VIDEO_ID.test(loaded.videoId) && (
            <div className="video-embed">
              <iframe
                src={`https://www.youtube.com/embed/${loaded.videoId}`}
                title="Video preview"
                allow="encrypted-media; picture-in-picture"
                allowFullScreen
              />
            </div>
          )}
        </div>

        <div className="split-main">
          {error && <Notice tone="error">{error}</Notice>}

          {loading && <CommentsSkeleton />}

          {!loaded && !loading && !error && (
            <Empty icon="comments" title="Pick a video to start replying">
              <p>Scan the channel and choose from the list, or paste a video link.</p>
            </Empty>
          )}

          {loaded?.comments.length === 0 && (
            <Empty icon="check" title="All caught up">
              <p>No unanswered comments found on this video.</p>
            </Empty>
          )}

          {loaded?.comments.length > 0 && (
            <>
              <h2 role="status">{left === 0 ? 'All done here' : `${left} of ${loaded.comments.length} left`}</h2>
              <ul className="comments">
                {loaded.comments.map((c) => (
                  <CommentCard key={c.id} comment={c} channel={channel} onSettled={handleSettled} />
                ))}
              </ul>
            </>
          )}
        </div>
      </div>
    </>
  )
}
