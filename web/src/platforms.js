// The places a video can go, in the order every screen lists them. The keys are the server's.
export const PLATFORMS = { youtube: 'YouTube', facebook: 'Facebook', instagram: 'Instagram', threads: 'Threads' }

export const platformName = (key) => PLATFORMS[key] ?? key

// ['A', 'B', 'C'] -> 'A, B and C'
export const nameList = (names) => new Intl.ListFormat('en-GB', { type: 'conjunction' }).format(names)

// ['youtube', 'instagram'] -> 'YouTube and Instagram'
export const platformList = (keys) => nameList(keys.map(platformName))
