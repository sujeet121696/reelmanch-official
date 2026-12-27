import { useEffect, useId, useRef, useState } from 'react'
import Icon from './icons'

const TIP_WIDTH = 280
const EDGE = 8 // kept free at the sides of the window
const ROOM_ABOVE = 180 // less than this above the icon: the tip opens below it

// The info icon, for text that explains something. It opens on hover, click or Enter, and closes on
// Escape. label: what the text is about. id: only when something else refers to the text.
export default function Info({ id, label, children }) {
  const ownId = useId()
  const [place, setPlace] = useState(null) // where the open tip is, in the window
  const [pinned, setPinned] = useState(false) // opened by a click, so it stays without the mouse
  const wrapper = useRef(null)
  const open = place !== null

  function show() {
    const icon = wrapper.current.getBoundingClientRect()
    const viewport = document.documentElement
    const left = Math.max(EDGE, Math.min(icon.right - TIP_WIDTH, viewport.clientWidth - TIP_WIDTH - EDGE))
    setPlace(
      icon.top < ROOM_ABOVE ? { left, top: icon.bottom } : { left, bottom: viewport.clientHeight - icon.top },
    )
  }

  function hide() {
    setPlace(null)
    setPinned(false)
  }

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e) => {
      if (!wrapper.current.contains(e.target)) hide()
    }
    const onKeyDown = (e) => {
      if (e.key === 'Escape') hide()
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
    }
  }, [open])

  return (
    <span
      ref={wrapper}
      className="info"
      onPointerEnter={(e) => e.pointerType === 'mouse' && !open && show()}
      onPointerLeave={(e) => e.pointerType === 'mouse' && !pinned && hide()}
      onBlur={(e) => !wrapper.current.contains(e.relatedTarget) && hide()}
    >
      <button
        type="button"
        aria-label={`About ${label}`}
        aria-expanded={open}
        aria-controls={id ?? ownId}
        onClick={() => {
          if (pinned) return hide()
          show()
          setPinned(true)
        }}
      >
        <Icon name="info" />
      </button>
      {/* Always in the page, so a screen reader can read it with the field. */}
      <span className="info-tip" role="tooltip" id={id ?? ownId} hidden={!open} style={place ?? undefined}>
        <span>{children}</span>
      </span>
    </span>
  )
}
