import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ToastProvider } from '../../contexts/ToastContext'

vi.mock('../../services/api', async (importOriginal) => ({
  ...(await importOriginal()),
  default: { get: vi.fn(() => Promise.resolve({ data: { has_api_key: false } })), post: vi.fn(), delete: vi.fn() },
}))

import api from '../../services/api'
import ApiKeyManager from '../../components/ApiKeyManager'

const saveKey = (key) => {
  const { container } = render(<ToastProvider><ApiKeyManager /></ToastProvider>)
  const field = container.querySelector('input[type="password"]')
  fireEvent.change(field, { target: { value: key } })
  fireEvent.submit(field.closest('form'))
}

describe('Gemini key errors', () => {
  beforeEach(() => vi.clearAllMocks())

  it('says why the server refused the key', async () => {
    api.post.mockRejectedValue({ response: { status: 400, data: { error: 'invalid_api_key', message: 'Google did not accept this key' } } })
    saveKey('k'.repeat(39))
    expect(await screen.findByText('Google did not accept this key')).toBeInTheDocument()
    expect(screen.queryByText(/unexpected error/i)).not.toBeInTheDocument()
  })

  it('says that a key is too short, without asking the server', async () => {
    saveKey('short')
    expect(await screen.findByText(/Keys are at least 20 characters/)).toBeInTheDocument()
    expect(api.post).not.toHaveBeenCalled()
  })
})
