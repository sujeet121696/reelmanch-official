import { useState } from 'react'

// The language AI writes video details in, remembered on this computer. Values as the API takes them.
const KEY = 'reelmanch-ai-language'

export const WRITE_IN = [
  { value: 'same', label: 'Same as the video' },
  { value: 'english', label: 'English' },
  { value: 'hindi', label: 'Hindi' },
  { value: 'hinglish', label: 'Hinglish' },
]

function saved() {
  try {
    const value = localStorage.getItem(KEY)
    return WRITE_IN.some((o) => o.value === value) ? value : 'same'
  } catch {
    return 'same' // storage is blocked: the choice just isn't remembered
  }
}

export function useWriteIn() {
  const [value, setValue] = useState(saved)

  function change(next) {
    setValue(next)
    try {
      localStorage.setItem(KEY, next)
    } catch {
      // as above
    }
  }

  return [value, change]
}
