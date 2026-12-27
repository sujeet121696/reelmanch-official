// The items of a comma-separated text, trimmed, without empty ones.
export const splitList = (text) => text.split(',').map((item) => item.trim()).filter(Boolean)
