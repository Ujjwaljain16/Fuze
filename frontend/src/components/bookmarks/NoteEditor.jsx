import { useId, useState } from 'react'
import api from '../../services/api'
import { Button } from '../ui/Button'
import { TextAreaField } from '../ui/Field'

/** Writes a bookmark's note in place. Search and recommendations use the note, so this is how to fix a poor match. */
export default function NoteEditor({ bookmark, onSaved, onCancel }) {
  const [note, setNote] = useState(bookmark.description || '')
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)
  const id = useId()

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setFailed(false)
    try {
      const response = await api.put(`/api/bookmarks/${bookmark.id}/notes`, { notes: note })
      onSaved(response.data.bookmark.description)
    } catch (error) {
      console.error('Error saving the note:', error)
      setFailed(true)
      setSaving(false)
    }
  }

  return (
    <form onSubmit={save} onKeyDown={(e) => e.key === 'Escape' && onCancel()} className="mt-2 max-w-[68ch]">
      <label htmlFor={id} className="block text-small font-medium text-ink">Note</label>
      <TextAreaField
        id={id}
        rows={3}
        autoFocus
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="What it's about, or why you saved it"
        className="mt-1.5"
      />
      {failed && <p role="alert" className="mt-1 text-small text-danger">Couldn&apos;t save the note. Try again.</p>}
      <div className="mt-2 flex gap-2">
        <Button type="submit" size="sm" variant="primary" disabled={saving}>{saving ? 'Saving…' : 'Save note'}</Button>
        <Button size="sm" onClick={onCancel} disabled={saving}>Cancel</Button>
      </div>
    </form>
  )
}
