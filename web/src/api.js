import { APP_NAME } from './brand'

// Thin fetch wrapper for the FastAPI backend (api/main.py). Every function
// here maps to exactly one backend endpoint — keep it that way, no client-side
// business logic.

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(path, options)
  } catch {
    const error = new Error(`Can't reach ${APP_NAME}. Check that it is still running: \`reelmanch serve\`.`)
    error.unreachable = true
    throw error
  }
  if (!response.ok) {
    let detail = response.statusText
    try {
      const body = await response.json()
      // A list is several reasons, or FastAPI's own validation errors, which are { msg }.
      detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg ?? d).join(' ') : body.detail || detail
    } catch {
      // response wasn't JSON — keep statusText
    }
    const error = new Error(detail)
    error.status = response.status
    throw error
  }
  return response.status === 204 ? null : response.json()
}

export function getChannels() {
  return request('/api/channels')
}

export function getUnansweredComments(channelKey, videoId) {
  // video_id is a query param (not a path segment) so it can safely hold a
  // full pasted YouTube URL, including slashes.
  const params = new URLSearchParams({ video_id: videoId })
  return request(`/api/comments/${encodeURIComponent(channelKey)}?${params}`)
}

export function scanChannelComments(channelKey) {
  // Checks every video on the channel, so the caller doesn't need to
  // already know which video ID has unanswered comments.
  return request(`/api/comments/${encodeURIComponent(channelKey)}/scan`)
}

export function getAnalyticsSummary(channelKey, days = 28) {
  const params = new URLSearchParams({ days })
  return request(`/api/analytics/${encodeURIComponent(channelKey)}?${params}`)
}

export function getPostQueue(channelKey, refresh = true) {
  const params = new URLSearchParams({ refresh })
  return request(`/api/posts/${encodeURIComponent(channelKey)}?${params}`)
}

// Post folders under the channel's video folder that aren't queued yet.
export function getNewPosts(channelKey) {
  return request(`/api/posts/${encodeURIComponent(channelKey)}/new`)
}

export function planPosts(channelKey, postKeys) {
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/plan`, { post_keys: postKeys })
}

export function schedulePosts(channelKey, postKeys, approved) {
  // Answers when every video is uploaded.
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/schedule`, { post_keys: postKeys, approved })
}

export function adoptPost(channelKey, post, videoId) {
  const { post_key, platform } = post
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/adopt`, { post_key, platform, video_id: videoId })
}

export function forgetPost(channelKey, post) {
  const { post_key, platform } = post
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/forget`, { post_key, platform })
}

// Asks the platform what became of an upload that was never confirmed.
export function checkPost(channelKey, post) {
  const { post_key, platform } = post
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/check`, { post_key, platform })
}

// Sends a failed or waiting post: at its own time if that is still ahead, else now.
export function retryPost(channelKey, post) {
  const { post_key, platform } = post
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/retry`, { post_key, platform })
}

export function reschedulePost(channelKey, post, publishAt) {
  const { post_key, platform } = post
  return postJson(`/api/posts/${encodeURIComponent(channelKey)}/reschedule`, {
    post_key,
    platform,
    publish_at: publishAt,
  })
}

export function getVideoDetails(channelKey, videoId) {
  const params = new URLSearchParams({ video_id: videoId })
  return request(`/api/videos/${encodeURIComponent(channelKey)}?${params}`)
}

function postJson(path, body, method = 'POST') {
  return request(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

// Every upload on the channel, newest first.
export function getVideos(channelKey) {
  return request(`/api/videos/${encodeURIComponent(channelKey)}/all`)
}

// What `edit` would make of these texts, each with the problem YouTube would have with it.
// Without an edit it only checks them. Sends nothing to YouTube.
export function previewVideos(videos, edit = {}) {
  return postJson('/api/videos/preview', { videos, edit })
}

// The channel's next free posting times, one for each video. Schedules nothing.
export function getFreeTimes(channelKey, body) {
  return postJson(`/api/videos/${encodeURIComponent(channelKey)}/free-times`, body)
}

// { [video id]: what is wrong with its publish time }, for { [video id]: time }.
export function checkTimes(channelKey, times) {
  return postJson(`/api/videos/${encodeURIComponent(channelKey)}/check-times`, { times })
}

// Files picked in the browser, as the API takes them.
function encodeFiles(files) {
  return Promise.all(
    files.map(
      (file) =>
        new Promise((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => resolve({ name: file.name, data: reader.result.split(',')[1] ?? '' })
          reader.onerror = () => reject(new Error(`Can't read ${file.name}. Remove it and attach it again.`))
          reader.readAsDataURL(file)
        }),
    ),
  )
}

// Status 422: too little is known about this one video. 429: YouTube's daily limit is used up.
export async function suggestForVideo(channelKey, body, files) {
  return postJson(`/api/videos/${encodeURIComponent(channelKey)}/suggest`, { ...body, files: await encodeFiles(files) })
}

export function updateVideo(body) {
  return postJson('/api/videos/update', body)
}

// image: a JPEG or PNG file. Separate from updateVideo, so a refused image never blocks the text.
export function setVideoThumbnail(channelKey, videoId, image) {
  const formData = new FormData()
  formData.append('video_id', videoId)
  formData.append('image', image)
  return request(`/api/videos/${encodeURIComponent(channelKey)}/thumbnail`, { method: 'POST', body: formData })
}

export function draftReply(commentText) {
  return postJson('/api/comments/draft', { comment_text: commentText })
}

export async function suggestDetails(source, files, writeIn) {
  return postJson('/api/ai/details', { source, files: await encodeFiles(files), write_in: writeIn })
}

export function findClips(srt) {
  return postJson('/api/ai/clips', { srt })
}

export function postReply(channelKey, commentId, text) {
  return postJson('/api/comments/reply', { channel_key: channelKey, comment_id: commentId, text })
}

export function addChannel(body) {
  return postJson('/api/channels', body)
}

export function updateChannel(key, body) {
  return postJson(`/api/channels/${encodeURIComponent(key)}`, body, 'PUT')
}

export function removeChannel(key) {
  return request(`/api/channels/${encodeURIComponent(key)}`, { method: 'DELETE' })
}

export function orderChannels(keys) {
  return postJson('/api/channels', { keys }, 'PUT')
}

export function getSignInStates(key) {
  // { label: 'signed_in' | 'expired' | 'not_signed_in' | 'unknown' }, checked with Google.
  return request(`/api/channels/${encodeURIComponent(key)}/sign-ins`)
}

export function signInChannel(key, label) {
  // Answers only once the person has finished (or given up on) Google's sign-in page.
  return postJson(`/api/channels/${encodeURIComponent(key)}/sign-in`, { label })
}

// { app_id }: null until the user has saved their Meta app. The secret never comes back.
export function getMetaApp() {
  return request('/api/meta/app')
}

export function saveMetaApp(appId, appSecret) {
  return postJson('/api/meta/app', { app_id: appId, app_secret: appSecret }, 'PUT')
}

// The Facebook Pages an access token can use, each with its Instagram account.
export function findMetaPages(token) {
  return postJson('/api/meta/pages', { token })
}

export function connectMeta(key, token, pageId) {
  return postJson(`/api/channels/${encodeURIComponent(key)}/meta`, { token, page_id: pageId }, 'PUT')
}

export function disconnectMeta(key) {
  return request(`/api/channels/${encodeURIComponent(key)}/meta`, { method: 'DELETE' })
}

export function connectThreads(key, token, appSecret) {
  return postJson(`/api/channels/${encodeURIComponent(key)}/threads`, { token, app_secret: appSecret }, 'PUT')
}

export function disconnectThreads(key) {
  return request(`/api/channels/${encodeURIComponent(key)}/threads`, { method: 'DELETE' })
}

export function getThreadsStatus(key) {
  return request(`/api/channels/${encodeURIComponent(key)}/threads`)
}

// { state: 'connected' | 'broken' | 'unknown', problem, reconnect_by }, checked with Meta.
export function getMetaStatus(key) {
  return request(`/api/channels/${encodeURIComponent(key)}/meta`)
}

export function getWakeTask() {
  return request('/api/wake-task')
}

export function setWakeTask(on) {
  return postJson('/api/wake-task', { on }, 'PUT')
}

// { facebook: [problem], instagram: [problem], threads: [problem] } for { seconds, width, height, size }.
export function checkVideoFacts(facts) {
  return postJson('/api/upload/check', facts)
}

export function uploadVideo(formData) {
  return request('/api/upload', { method: 'POST', body: formData })
}

// edit/* operate on local file paths already on this machine, not uploads —
// this is a local tool editing your own files in place.
export function editTrim(body) {
  return postJson('/api/edit/trim', body)
}

export function editConcat(body) {
  return postJson('/api/edit/concat', body)
}

export function editSilenceCut(body) {
  return postJson('/api/edit/silence-cut', body)
}

export function editCaptions(body) {
  return postJson('/api/edit/captions', body)
}

export function editBurnCaptions(body) {
  return postJson('/api/edit/burn-captions', body)
}

export function editAddMusic(body) {
  return postJson('/api/edit/add-music', body)
}

export function editVertical(body) {
  return postJson('/api/edit/vertical', body)
}

// [{ at, image }]: small pictures from moments all through a video.
export function getFrames(inputPath) {
  return postJson('/api/edit/frames', { input_path: inputPath })
}

export function editThumbnail(body) {
  return postJson('/api/edit/thumbnail', body)
}
