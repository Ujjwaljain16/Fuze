import { useState } from 'react'
import { useNavigate } from 'react-router'
import { Download, Trash2 } from 'lucide-react'
import api from '../services/api'
import { useAuth } from '../contexts/AuthContext'
import { useToast } from '../contexts/ToastContext'
import { Button } from './ui/Button'
import { FormField, TextField } from './ui/Field'

const exportFilename = () => `fuze-export-${new Date().toISOString().slice(0, 10)}.json`

// The API is on another site, so Content-Disposition isn't readable here; save the blob ourselves.
const saveBlob = (blob, filename) => {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

const AccountData = ({ hasPassword = true }) => {
  const { logout } = useAuth()
  const { success, error: showError } = useToast()
  const navigate = useNavigate()
  const [exporting, setExporting] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [password, setPassword] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(null)

  const exportData = async () => {
    setExporting(true)
    try {
      const response = await api.get('/api/account/export', { responseType: 'blob' })
      saveBlob(response.data, exportFilename())
      success('Your data export has been downloaded')
    } catch (err) {
      showError(err.response?.status === 429
        ? 'Too many exports. Please try again later.'
        : 'Failed to export your data. Please try again.')
    } finally {
      setExporting(false)
    }
  }

  const cancelDelete = () => {
    setConfirming(false)
    setPassword('')
    setDeleteError(null)
  }

  const deleteAccount = async (e) => {
    e.preventDefault()
    if (hasPassword && !password) {
      setDeleteError('Enter your password to confirm')
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await api.delete('/api/account', { data: hasPassword ? { password } : {} })
      logout()
      navigate('/', { replace: true })
    } catch (err) {
      const data = err.response?.data
      setDeleteError(data?.error === 'recent_sign_in_required'
        ? 'For your security, sign out and sign in again, then delete your account.'
        : data?.message || 'Failed to delete your account. Please try again.')
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-10">
      <section aria-labelledby="your-data-heading">
        <h2 id="your-data-heading" className="text-title font-semibold text-ink">Your data</h2>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-[60ch] text-body text-muted">Download your profile, bookmarks, projects and feedback as a JSON file.</p>
          <Button icon={Download} onClick={exportData} disabled={exporting}>{exporting ? 'Preparing…' : 'Export my data'}</Button>
        </div>
      </section>

      <section aria-labelledby="delete-account-heading" className="rounded-md border border-danger/40 p-4">
        <h2 id="delete-account-heading" className="text-title font-semibold text-ink">Delete account</h2>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-[60ch] text-body text-muted">Permanently delete your account and everything in it. This cannot be undone.</p>
          {!confirming && (
            <Button icon={Trash2} onClick={() => setConfirming(true)}>Delete account</Button>
          )}
        </div>
        {confirming && (
          <form onSubmit={deleteAccount} className="mt-4 max-w-[560px] space-y-4">
            <p className="text-body text-ink">
              All your bookmarks, projects, tasks and recommendation history will be deleted, and you
              will be signed out everywhere. Consider exporting your data first.
            </p>
            {hasPassword && (
              <FormField label="Password" htmlFor="delete-account-password">
                <TextField
                  id="delete-account-password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  placeholder="Enter your password to confirm"
                />
              </FormField>
            )}
            {deleteError && <p role="alert" className="text-small text-danger">{deleteError}</p>}
            <div className="flex flex-wrap gap-2">
              <Button onClick={cancelDelete} disabled={deleting}>Cancel</Button>
              <Button type="submit" variant="danger" icon={Trash2} disabled={deleting}>{deleting ? 'Deleting…' : 'Delete permanently'}</Button>
            </div>
          </form>
        )}
      </section>
    </div>
  )
}

export default AccountData
