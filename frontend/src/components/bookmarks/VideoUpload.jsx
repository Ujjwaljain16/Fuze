import { useEffect, useRef, useState } from 'react'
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

/** Picks a Reel's video file and sends it to be read, for when Fuze could not get it from Instagram itself. */
export default function VideoUpload({ bookmark, onDone }) {
  const picker = useRef(null)
  const [state, setState] = useState('choosing')
  const [problem, setProblem] = useState('')

  useEffect(() => {
    // An element, not a prop: React's onCancel does not cover a file input's cancel event everywhere.
    const input = picker.current
    input.addEventListener('cancel', onDone)
    input.click()
    return () => input.removeEventListener('cancel', onDone)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps -- opens the file picker once

  const send = async (e) => {
    const file = e.target.files[0]
    if (!file) return
    e.target.value = '' // or picking the same file again after a failure counts as "cancel", not as a change
    if (file.size > MAX_MB * 1024 * 1024) {
      setProblem(problemWith({ response: { status: 413 } }))
      return
    }
    setProblem('')
    setState('sending')
    try {
      await api.put(`/api/bookmarks/${bookmark.id}/video`, file, {
        headers: { 'Content-Type': file.type || 'video/mp4' },
        timeout: 5 * 60 * 1000,
      })
      setState('sent')
    } catch (error) {
      console.error('Error sending the video:', error)
      setProblem(problemWith(error))
      setState('choosing')
    }
  }

  return (
    <div className="mt-2 max-w-[68ch] text-small text-muted">
      <label className={state === 'choosing' ? 'block' : 'hidden'}>
        <span className="font-medium text-ink">The Reel&apos;s video</span>
        <input ref={picker} type="file" accept="video/*" onChange={send} className="mt-1.5 block w-full" />
      </label>
      <p role="status">
        {state === 'sending' && 'Sending the video…'}
        {state === 'sent' && 'Fuze is reading the video. Refresh in a minute; if nothing changed, it could not be read.'}
      </p>
      {problem && <p role="alert" className="mt-1 text-danger">{problem}</p>}
    </div>
  )
}
