// Times come from the server as ISO 8601.

// For an <input type="datetime-local">, in the browser's timezone.
export function toLocalInputValue(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function format(iso, timeZone, options) {
  return new Date(iso).toLocaleString('en-GB', { timeZone, ...options })
}
