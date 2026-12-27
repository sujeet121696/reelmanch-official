import { Component, useEffect, useRef, useState } from 'react'
import Field from './Field'
import Icon from './icons'
import Info from './Info'

// Small shared pieces. Anything used by one screen only stays in that screen's file.

// children: what the screen does, behind the info icon. actions: buttons for the whole screen, at
// the end of the title's row.
export function PageHeader({ title, actions, children }) {
  return (
    <header className="page-header">
      <div className="with-info">
        <h1>{title}</h1>
        <Info label={`the ${title} screen`}>{children}</Info>
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  )
}

// A button, or with `href` a link to another site, that shows only an icon. label: its name, shown
// on hover and keyboard focus. name: a longer one for screen readers, where several look the same.
export function IconButton({ icon, label, name = label, className = 'secondary', href, ...props }) {
  const shared = { className: `icon-button ${className}`, 'aria-label': name, 'data-label': label, ...props }
  if (href) {
    return (
      <a href={href} target="_blank" rel="noreferrer" {...shared}>
        <Icon name={icon} />
      </a>
    )
  }
  return (
    <button type="button" {...shared}>
      <Icon name={icon} />
    </button>
  )
}

const ROWS_AT_ONCE = 50

// A list that can get long: it adds rows as the end comes near, so it opens fast. Only what is drawn
// is limited; counts and bulk actions work on `items`. openIndex: a row that must stay drawn because
// it has an open form. children: draws one item as an <li>.
export function LazyRows({ items, openIndex = -1, children }) {
  const [limit, setLimit] = useState(ROWS_AT_ONCE)
  const end = useRef(null)
  const drawn = Math.max(limit, openIndex + 1)
  const more = drawn < items.length

  // Watches again after each addition: if the end is still near, that adds the next rows.
  useEffect(() => {
    if (!more) return undefined
    const observer = new IntersectionObserver(
      ([entry]) => entry.isIntersecting && setLimit(drawn + ROWS_AT_ONCE),
      { rootMargin: '800px' },
    )
    observer.observe(end.current)
    return () => observer.disconnect()
  }, [more, drawn])

  return (
    <ul className="rows panel">
      {items.slice(0, drawn).map(children)}
      {more && (
        <li ref={end} className="rows-end">
          <span className="hint">
            Showing {drawn} of {items.length}
          </span>
          <button type="button" className="link" onClick={() => setLimit(drawn + ROWS_AT_ONCE)}>
            Show more
          </button>
        </li>
      )}
    </ul>
  )
}

// The head of a row that opens and closes: a click anywhere on it calls onToggle. Controls in it
// keep their own job, and selecting text doesn't toggle. Keyboards use the row's Edit button.
export function RowHead({ className, onToggle, children }) {
  function handleClick(e) {
    if (e.target.closest('a, button, input, label') || window.getSelection().toString()) return
    onToggle()
  }
  return (
    <div className={onToggle ? `${className} toggles` : className} onClick={onToggle && handleClick}>
      {children}
    </div>
  )
}

// A checkbox with its explanation behind the info icon.
export function Choice({ label, info, checked, onChange }) {
  return (
    <div className="with-info">
      <label className="choice">
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
        <span>{label}</span>
      </label>
      <Info label={label}>{info}</Info>
    </div>
  )
}

// tone: 'error' | 'success' | 'warning'
export function Notice({ tone, children }) {
  return (
    <div className={`notice ${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <Icon name={tone === 'success' ? 'check' : 'alert'} />
      <div>{children}</div>
    </div>
  )
}

// What is left to do with work that isn't on YouTube yet. It stays in view at the bottom of the
// screen, so the last step can't be missed. children: its button.
export function ActionBar({ title, note, children }) {
  return (
    <section className="action-bar" aria-label="Next step">
      <div role="status">
        <strong>{title}</strong>
        <p>{note}</p>
      </div>
      {children}
    </section>
  )
}

// Work that goes through several things one by one. children: what the user should know meanwhile.
export function Progress({ label, done, total, stopping, onStop, children }) {
  return (
    <div className="panel job">
      <div className="job-text" role="status">
        <strong>
          {label}: {done + 1} of {total}
        </strong>
        <p className="hint">{children}</p>
      </div>
      <button type="button" className="secondary small" disabled={stopping} onClick={onStop}>
        {stopping ? 'Stopping after this one…' : 'Stop after this one'}
      </button>
      <progress max={total} value={done} aria-label={label} />
    </div>
  )
}

// Keeps a crash inside one screen, so the rest of the app still works. React has no hook for this.
export class ErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <Notice tone="error">
        <p>
          This screen stopped working. If you just updated the app, an older copy may still be running: stop it
          with Ctrl+C in its terminal, start it again and reload this page.
        </p>
        <p>
          <code>{String(this.state.error)}</code>
        </p>
        <button type="button" className="secondary small" onClick={() => window.location.reload()}>
          Reload
        </button>
      </Notice>
    )
  }
}

export function Empty({ icon, title, children }) {
  return (
    <div className="empty">
      <Icon name={icon} />
      <h2>{title}</h2>
      {children}
    </div>
  )
}

// A row of mutually exclusive choices, built on real radio inputs so arrow keys work.
export function Segmented({ legend, info, name, options, value, onChange }) {
  return (
    <fieldset className="segmented">
      <legend>{legend}</legend>
      <div className="with-info">
        <div className="segmented-options">
          {options.map((o) => (
            <label key={o.value}>
              <input
                type="radio"
                name={name}
                value={o.value}
                checked={value === o.value}
                onChange={() => onChange(o.value)}
              />
              <span>{o.label}</span>
            </label>
          ))}
        </div>
        {info && <Info label={legend}>{info}</Info>}
      </div>
    </fieldset>
  )
}

// Search and filters above a list. choices: [{ label, info, value, onChange, options }], where an
// option is { value, label, count } and '' is "no filter". Shows how much of the list is left.
export function Filters({ id, noun, searchInfo, search, onSearch, choices, shown, total }) {
  const active = Boolean(search.trim()) || choices.some((c) => c.value)
  return (
    <section className="filters" aria-label="Search and filters">
      <Field label="Search" htmlFor={`${id}-search`} info={searchInfo}>
        <input id={`${id}-search`} type="text" value={search} onChange={(e) => onSearch(e.target.value)} />
      </Field>
      {choices.map((c, i) => (
        <Field key={c.label} label={c.label} htmlFor={`${id}-filter-${i}`} info={c.info}>
          <select id={`${id}-filter-${i}`} value={c.value} onChange={(e) => c.onChange(e.target.value)}>
            {c.options.map((o) => (
              <option key={o.value} value={o.value}>{`${o.label} (${o.count})`}</option>
            ))}
          </select>
        </Field>
      ))}
      <p className="hint" role="status">
        {active && (
          <>
            {shown === 0 ? `None of the ${total} ${noun} match.` : `Showing ${shown} of ${total} ${noun}.`}{' '}
            <button
              type="button"
              className="link"
              onClick={() => {
                onSearch('')
                choices.forEach((c) => c.onChange(''))
              }}
            >
              Clear filters
            </button>
          </>
        )}
      </p>
    </section>
  )
}

// done: what it says once copied. children: words for the button; without them it is an icon.
export function CopyButton({ text, label, done = 'Copied', disabled, children }) {
  const [state, setState] = useState(null) // null | done | "Couldn't copy"
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setState(done)
    } catch {
      setState("Couldn't copy")
    }
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setState(null), 2500)
  }

  const icon = state === done ? 'check' : 'copy'
  return (
    <span className="with-info">
      {children ? (
        <button type="button" className="secondary small with-icon" disabled={disabled} onClick={copy}>
          <Icon name={icon} />
          {children}
        </button>
      ) : (
        <IconButton icon={icon} label={label} disabled={disabled} onClick={copy} />
      )}
      <span className="hint" role="status">
        {state}
      </span>
    </span>
  )
}
