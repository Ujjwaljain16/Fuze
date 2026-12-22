/**
 * Unit tests for Button component
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Button } from '../../components/ui/Button'

describe('Button', () => {
  it('renders button with text', () => {
    render(<Button>Click me</Button>)
    expect(screen.getByText('Click me')).toBeInTheDocument()
  })

  it('calls onClick when clicked', () => {
    const handleClick = vi.fn()
    render(<Button onClick={handleClick}>Click me</Button>)
    
    fireEvent.click(screen.getByText('Click me'))
    expect(handleClick).toHaveBeenCalledTimes(1)
  })

  it('disables button when disabled prop is true', () => {
    render(<Button disabled>Disabled</Button>)
    expect(screen.getByText('Disabled')).toBeDisabled()
  })

  it('applies variant classes', () => {
    const { container } = render(<Button variant="primary">Primary</Button>)
    const button = container.querySelector('button')
    // The primary variant is the one filled with the accent colour
    expect(button.className).toContain('bg-accent')
    expect(button.className).toContain('text-on-accent')
  })
})


describe('Button variants', () => {
  it('makes secondary look different from primary (Cancel used to look exactly like Save)', async () => {
    const { render: r } = await import('@testing-library/react')
    const { Button: Btn } = await import('../../components/ui/Button')
    const primary = r(<Btn variant="primary">Save</Btn>).container.firstChild.className
    const secondary = r(<Btn variant="secondary">Cancel</Btn>).container.firstChild.className
    expect(primary).toMatch(/(^|\s)bg-accent(\s|$)/)
    expect(secondary).not.toMatch(/(^|\s)bg-accent(\s|$)/)
  })
})
