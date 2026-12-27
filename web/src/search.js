// Mirrors comments.py's normalize_video_id() - accepts a bare 11-char video
// ID or a full URL (youtu.be, watch?v=, /shorts/, /embed/, /live/) and
// returns just the ID, for building an embed src client-side. Kept in sync
// with the backend's patterns rather than round-tripping through an API
// call just to resolve a URL we already have locally.
const VIDEO_URL_PATTERNS = [
  /youtu\.be\/([\w-]{11})/,
  /youtube\.com\/watch\?v=([\w-]{11})/,
  /youtube\.com\/shorts\/([\w-]{11})/,
  /youtube\.com\/embed\/([\w-]{11})/,
  /youtube\.com\/live\/([\w-]{11})/,
]

export function extractVideoId(value) {
  const trimmed = (value || '').trim()
  for (const pattern of VIDEO_URL_PATTERNS) {
    const match = trimmed.match(pattern)
    if (match) return match[1]
  }
  return trimmed
}

const plain = (text) => text.normalize('NFC').toLowerCase()

// Whether every word of `query` is somewhere in `texts`, or it is the ID or link of a video whose
// ID is one of them.
export function matches(query, texts) {
  if (texts.includes(extractVideoId(query))) return true
  const all = plain(texts.filter(Boolean).join('\n'))
  return plain(query).split(/\s+/).every((word) => all.includes(word))
}

// Options for Filters, each with how many of `items` it would leave.
export function countOptions(allLabel, tests, items) {
  return [
    { value: '', label: allLabel, count: items.length },
    ...Object.entries(tests).map(([value, { label, test }]) => ({ value, label, count: items.filter(test).length })),
  ]
}
