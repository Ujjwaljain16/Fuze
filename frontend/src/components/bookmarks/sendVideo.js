import api from '../../services/api'

const MAX_MB = 50

const problemWith = (error) => {
  const status = error.response?.status
  if (error.response?.data?.error === 'ai_quota_used_up') return error.response.data.message
  if (status === 413) return `That video is larger than ${MAX_MB} MB.`
  if (status === 415) return "That file isn't a video Fuze can read. Use an MP4, MOV or WebM file."
  if (status === 429) return 'That was a lot of videos in one hour. Try again later.'
  return "Couldn't send the video. Try again."
}

/** Sends a Reel's video file to be read. Returns what went wrong in the user's words, or ''. */
export async function sendVideo(bookmarkId, file) {
  if (file.size > MAX_MB * 1024 * 1024) return problemWith({ response: { status: 413 } })
  try {
    await api.put(`/api/bookmarks/${bookmarkId}/video`, file, {
      headers: { 'Content-Type': file.type || 'video/mp4' },
      timeout: 5 * 60 * 1000,
    })
    return ''
  } catch (error) {
    console.error('Error sending the video:', error)
    return problemWith(error)
  }
}
