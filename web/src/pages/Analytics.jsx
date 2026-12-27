import { useCallback, useEffect, useRef, useState } from 'react'
import { getAnalyticsSummary } from '../api'
import Field from '../Field'
import Info from '../Info'
import { StatsSkeleton } from '../Skeleton'
import { Notice, PageHeader, Segmented } from '../ui'

const PRESETS = [7, 28, 90, 365]
const DEFAULT_DAYS = 28

const signed = (n) => (n > 0 ? `+${n.toLocaleString()}` : n.toLocaleString())

function day(iso) {
  // Date-only strings parse as UTC, so format them as UTC too.
  return new Date(iso).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' })
}

function Stat({ label, value }) {
  return (
    <div className="stat panel">
      <dt>{label}</dt>
      <dd className="stat-value">{value}</dd>
    </div>
  )
}

function Summary({ summary }) {
  const { subscribers_gained: gained, subscribers_lost: lost } = summary
  return (
    <section aria-label="Summary">
      <div className="with-info">
        <h2>
          {day(summary.start_date)} to {day(summary.end_date)}
        </h2>
        <Info label="these dates">Ends yesterday. YouTube Analytics usually lags a day or two.</Info>
      </div>
      <dl className="stats lead">
        <Stat label="Views" value={summary.views.toLocaleString()} />
        <Stat
          label="Watch time (hours)"
          value={(summary.estimated_minutes_watched / 60).toLocaleString(undefined, {
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
          })}
        />
        <Stat label="Net subscribers" value={signed(summary.net_subscribers)} />
      </dl>
      <dl className="stats">
        <Stat label="Subscribers gained" value={`+${gained.toLocaleString()}`} />
        <Stat label="Subscribers lost" value={lost > 0 ? `-${lost.toLocaleString()}` : '0'} />
        <Stat label="Likes" value={summary.likes.toLocaleString()} />
        <Stat label="Comments" value={summary.comments.toLocaleString()} />
      </dl>
    </section>
  )
}

export default function Analytics({ channel }) {
  const [days, setDays] = useState(String(DEFAULT_DAYS))
  const [summary, setSummary] = useState(null)
  const [asked, setAsked] = useState(DEFAULT_DAYS) // the range on screen or on its way
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const latest = useRef(0)

  const fetchSummary = useCallback(
    (range) => {
      // Presets can be clicked faster than YouTube answers: only the last request counts.
      const id = ++latest.current
      const ifLatest = (fn) => (value) => id === latest.current && fn(value)
      getAnalyticsSummary(channel.key, range)
        .then(ifLatest(setSummary))
        .catch(ifLatest((err) => setError(err.message)))
        .finally(ifLatest(() => setLoading(false)))
    },
    [channel.key],
  )

  useEffect(() => {
    fetchSummary(DEFAULT_DAYS)
  }, [fetchSummary])

  function load(range) {
    setLoading(true)
    setError(null)
    setSummary(null)
    setAsked(range)
    fetchSummary(range)
  }

  function handleSubmit(e) {
    e.preventDefault()
    load(Number(days))
  }

  return (
    <>
      <PageHeader
        title="Analytics"
        actions={
          <form className="page-actions" onSubmit={handleSubmit}>
            <Segmented
              legend="Quick ranges"
              name={`range-${channel.key}`}
              value={Number(days)}
              onChange={(n) => {
                setDays(String(n))
                load(n)
              }}
              options={PRESETS.map((n) => ({ value: n, label: `${n} days` }))}
            />
            <Field label="Days" htmlFor="days" info="Type any number of days, from 1 to 365, and press Show. The last one is yesterday.">
              <input
                id="days"
                type="number"
                min="1"
                max="365"
                required
                value={days}
                onChange={(e) => setDays(e.target.value)}
              />
            </Field>
            {(error || Number(days) !== asked) && (
              <button type="submit" className="primary" disabled={loading}>
                {error ? 'Try again' : 'Show'}
              </button>
            )}
          </form>
        }
      >
        How the channel did over a range of days: views, watch time, subscribers, likes and comments.
      </PageHeader>

      {error && <Notice tone="error">{error}</Notice>}
      {summary && <Summary summary={summary} />}
      {loading && <StatsSkeleton />}
    </>
  )
}
