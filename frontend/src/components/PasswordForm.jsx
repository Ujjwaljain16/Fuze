import { Eye, EyeOff } from 'lucide-react'
import { Button, IconButton } from './ui/Button'
import { FormField, TextField } from './ui/Field'

const PasswordForm = ({
  formData,
  onInputChange,
  onSubmit,
  loading,
  showPassword,
  setShowPassword,
  hasPassword = true,
}) => {
  const type = showPassword ? 'text' : 'password'
  return (
    <form onSubmit={onSubmit} className="max-w-[560px] space-y-5">
      {!hasPassword && (
        <p className="text-small text-muted">You sign in with Google. Set a password to also sign in with your email.</p>
      )}
      {hasPassword && (
        <FormField label="Current password" htmlFor="current-password">
          <div className="flex gap-1">
            <TextField id="current-password" className="flex-1" type={type} name="current_password" value={formData.current_password} onChange={onInputChange} autoComplete="current-password" required />
            <IconButton icon={showPassword ? EyeOff : Eye} label={showPassword ? 'Hide passwords' : 'Show passwords'} onClick={() => setShowPassword(!showPassword)} aria-pressed={showPassword} />
          </div>
        </FormField>
      )}
      <FormField label="New password" htmlFor="new-password" hint="At least 8 characters, with a letter and a number.">
        <div className="flex gap-1">
          <TextField id="new-password" className="flex-1" type={type} name="new_password" value={formData.new_password} onChange={onInputChange} autoComplete="new-password" required minLength={8} />
          {!hasPassword && (
            <IconButton icon={showPassword ? EyeOff : Eye} label={showPassword ? 'Hide passwords' : 'Show passwords'} onClick={() => setShowPassword(!showPassword)} aria-pressed={showPassword} />
          )}
        </div>
      </FormField>
      <FormField label="Confirm new password" htmlFor="confirm-password">
        <TextField id="confirm-password" type={type} name="confirm_password" value={formData.confirm_password} onChange={onInputChange} autoComplete="new-password" required minLength={8} />
      </FormField>
      <Button type="submit" variant="primary" disabled={loading}>
        {loading ? 'Saving…' : (hasPassword ? 'Change password' : 'Set password')}
      </Button>
    </form>
  )
}

export default PasswordForm
