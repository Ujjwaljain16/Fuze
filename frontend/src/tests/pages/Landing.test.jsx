import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'

let authenticated = false
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: authenticated }),
}))

import Landing from '../../pages/Landing'

function Where() {
  const location = useLocation()
  return <p data-testid="where">{location.pathname + location.search}</p>
}

const renderLanding = () =>
  render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  )

describe('Landing page', () => {
  it('shows every section without waiting for a scroll', () => {
    authenticated = false
    renderLanding()
    expect(screen.getByRole('heading', { level: 1 })).toBeVisible()
    expect(screen.getByRole('heading', { name: 'How it works' })).toBeVisible()
    expect(screen.getByRole('heading', { name: 'What you can do with it' })).toBeVisible()
  })

  it('marks the sentence in the example that shares words with the search', () => {
    authenticated = false
    const { container } = renderLanding()
    const marks = container.querySelectorAll('mark')
    expect(marks).toHaveLength(1)
    expect(marks[0]).toHaveTextContent(/remove the container/)
  })

  it('sends a visitor to sign up', () => {
    authenticated = false
    renderLanding()
    fireEvent.click(screen.getAllByRole('button', { name: 'Create an account' })[0])
    expect(screen.getByTestId('where')).toHaveTextContent('/login?mode=signup')
  })

  it('sends a signed-in user to the dashboard', () => {
    authenticated = true
    renderLanding()
    fireEvent.click(screen.getAllByRole('button', { name: 'Open your dashboard' })[0])
    expect(screen.getByTestId('where')).toHaveTextContent('/dashboard')
  })
})
