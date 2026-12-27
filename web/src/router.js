import { useSyncExternalStore } from 'react'

// The open screen is the page's path (/queue, /help/ai), so reload, Back, bookmarks and opening
// a link in a new tab all work. Links are plain <a href="/queue">. The server answers every
// screen's path with the same page (WebApp in api/main.py).

const listeners = new Set()
const notify = () => listeners.forEach((listener) => listener())

// Addresses used to look like /#/queue. Bookmarks of those still open the right screen.
function replaceOldAddress() {
  if (window.location.hash.startsWith('#/')) {
    window.history.replaceState(null, '', `/${window.location.hash.slice(2)}`)
  }
}

function followLink(e) {
  const link = e.target.closest?.('a[href^="/"]')
  // Leave new-tab clicks, downloads and links to other places to the browser.
  if (!link || e.defaultPrevented || e.button !== 0) return
  if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
  if (link.target || link.hasAttribute('download') || link.origin !== window.location.origin) return
  e.preventDefault()
  if (link.pathname !== window.location.pathname) window.history.pushState(null, '', link.pathname)
  notify()
}

replaceOldAddress()
document.addEventListener('click', followLink)
window.addEventListener('popstate', notify)
window.addEventListener('hashchange', () => {
  replaceOldAddress()
  notify()
})

function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

// '/help/ai' -> ['help', 'ai']
export function usePath() {
  const path = useSyncExternalStore(subscribe, () => window.location.pathname)
  return path.split('/').filter(Boolean)
}
