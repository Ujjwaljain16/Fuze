import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'

const oauth = vi.hoisted(() => ({
  getResetProof: vi.fn(), clearResetProof: vi.fn(), resetPassword: vi.fn(), startGoogleOAuth: vi.fn(), OAUTH_MODES: { RESET: 'reset' },
}))
vi.mock('../../services/oauth', () => oauth)

import ResetPassword from '../../pages/ResetPassword'

const open = () => render(
  <MemoryRouter initialEntries={['/reset-password']}>
    <Routes>
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/dashboard" element={<p>the dashboard</p>} />
    </Routes>
  </MemoryRouter>
)
const choose = (password, again = password) => {
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: password } })
  fireEvent.change(screen.getByLabelText('Confirm new password'), { target: { value: again } })
  fireEvent.click(screen.getByRole('button', { name: 'Save and log in' }))
}

describe('reset password page', () => {
  beforeEach(() => {
    Object.values(oauth).forEach((f) => f.mockReset?.())
  })

  it('asks for Google first', () => {
    open()
    expect(screen.queryByLabelText('New password')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Continue with Google' }))
    expect(oauth.startGoogleOAuth).toHaveBeenCalledWith('reset')
  })

  it('then sets the password and opens the dashboard', async () => {
    oauth.getResetProof.mockReturnValue('supa')
    oauth.resetPassword.mockResolvedValue({})
    open()
    choose('new-password-1')
    expect(await screen.findByText('the dashboard')).toBeTruthy()
    expect(oauth.resetPassword).toHaveBeenCalledWith('new-password-1')
  })

  it.each([['short1', 'short1'], ['12345678', '12345678'], ['new-password-1', 'new-password-2']])('does not send %s / %s', (a, b) => {
    oauth.getResetProof.mockReturnValue('supa')
    open()
    choose(a, b)
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(oauth.resetPassword).not.toHaveBeenCalled()
  })

  it('goes back to Google when the account was refused, and says why', async () => {
    oauth.getResetProof.mockReturnValue('supa')
    oauth.resetPassword.mockRejectedValue({ response: { data: { error: 'reset_rejected', message: 'No Fuze account uses that.' } } })
    open()
    choose('new-password-1')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Continue with Google' })).toBeTruthy())
    expect(screen.getByRole('alert').textContent).toBe('No Fuze account uses that.')
    expect(oauth.clearResetProof).toHaveBeenCalled()
  })
})
