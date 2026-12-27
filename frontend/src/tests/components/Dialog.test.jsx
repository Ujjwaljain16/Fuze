import { describe, it, expect } from 'vitest'
import { useState } from 'react'
import { render, screen, fireEvent } from '@testing-library/react'
import { ConfirmDialog } from '../../components/ui/Dialog'

const Page = () => {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Delete</button>
      <ConfirmDialog open={open} title="Delete it?" confirmLabel="Yes" onConfirm={() => {}} onCancel={() => setOpen(false)} />
    </>
  )
}

describe('Dialog', () => {
  it('gives focus back to the button that opened it', () => {
    render(<Page />)
    const opener = screen.getByRole('button', { name: 'Delete' })
    opener.focus()
    fireEvent.click(opener)
    const cancel = screen.getByRole('button', { name: 'Cancel', hidden: true })
    cancel.focus()
    fireEvent.click(cancel)
    expect(document.activeElement).toBe(opener)
  })
})
