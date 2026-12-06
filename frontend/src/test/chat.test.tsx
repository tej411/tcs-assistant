import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Chat from '../pages/Chat'

const card = {
  item: 'Second Monitor',
  details: { monitor_size: '27 inch' },
  decision: 'ELIGIBLE',
  route: 'auto-approval',
  reasons: ['ok'],
  citations: ['POL-HW-001 v2 s2'],
}

function reply(body: object, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
}

describe('Chat', () => {
  beforeEach(() => localStorage.setItem('demoUser', 'U01'))
  afterEach(() => vi.restoreAllMocks())

  it('renders a <script> message as plain text, never as HTML (T10)', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() =>
      reply({ reply: "I can't help with that.", intent: 'UNSAFE', confidence: 1, options: [], card: null, requests: [] }))
    const { container } = render(<Chat />)
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: '<script>alert(1)</script>' } })
    fireEvent.click(screen.getByText('Send'))
    expect(await screen.findByText('<script>alert(1)</script>')).toBeInTheDocument()
    expect(container.querySelector('script')).toBeNull()
  })

  it('disables Submit while submitting and reuses one idempotency key on retry (T11/T12)', async () => {
    const keys: string[] = []
    let submitCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init) => {
      if (String(url).endsWith('/chat')) {
        return reply({ reply: 'Please confirm', intent: 'REQUEST_ITEM', confidence: 1, options: [], card, requests: [] })
      }
      keys.push(new Headers(init?.headers).get('Idempotency-Key') ?? '')
      submitCalls += 1
      return submitCalls === 1 ? reply({ detail: 'ServiceNow is temporarily unavailable.' }, 503)
        : reply({ number: 'RITM0010021', approval: 'approved', message: 'RITM0010021 approved' })
    })
    render(<Chat />)
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'I need a monitor' } })
    fireEvent.click(screen.getByText('Send'))
    const submit = await screen.findByText('Submit request')
    fireEvent.click(submit)
    expect(screen.getByText('Submitting…')).toBeDisabled()
    const retry = await screen.findByText('Try again')                 // 503 -> card stays open
    fireEvent.click(retry)
    await waitFor(() => expect(screen.getByText('RITM0010021 approved')).toBeInTheDocument())
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBeTruthy()
    expect(keys[0]).toBe(keys[1])                                     // same key on retry
  })

  it('limits input to 2,000 characters', () => {
    render(<Chat />)
    expect(screen.getByLabelText('Message')).toHaveAttribute('maxLength', '2000')
  })
})
