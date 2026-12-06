import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, api, formatHours } from '../api'
import ConfirmCard from '../components/ConfirmCard'
import type { Card, ChatOut, RequestStatus, SubmitOut } from '../types'

const MAX_CHARS = 2000

interface Message {
  id: string
  role: 'user' | 'assistant'
  text: string
  options?: string[]
  card?: Card
  cardStatus?: 'open' | 'submitting' | 'done' | 'cancelled'
  cardError?: string
  idempotencyKey?: string // created ONCE when the card appears, reused on every retry (T11/T12)
  requests?: RequestStatus[]
}

const newId = () => crypto.randomUUID()

const WELCOME: Message = {
  id: 'welcome',
  role: 'assistant',
  text: 'Hi! Tell me what you need, for example "I need a second monitor", or ask about one of your requests.',
  options: ['I need a second monitor', 'Where are my requests?', 'Am I allowed a second monitor?'],
}

export default function Chat() {
  const [sessionId, setSessionId] = useState(newId)
  const [messages, setMessages] = useState<Message[]>([WELCOME])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: 'smooth' })
  }, [messages])

  const update = (id: string, patch: Partial<Message>) =>
    setMessages((ms) => ms.map((m) => (m.id === id ? { ...m, ...patch } : m)))

  async function send(text: string) {
    const clean = text.trim()
    if (!clean || sending) return
    setError('')
    setInput('')
    setMessages((ms) => [...ms, { id: newId(), role: 'user', text: clean }])
    setSending(true)
    try {
      const out = await api<ChatOut>('/chat', {
        method: 'POST',
        body: JSON.stringify({ session_id: sessionId, message: clean }),
      })
      setMessages((ms) => [
        ...ms.map((m) => (m.card && m.cardStatus === 'open' ? { ...m, cardStatus: 'cancelled' as const } : m)),
        {
          id: newId(),
          role: 'assistant',
          text: out.reply,
          options: out.options,
          card: out.card ?? undefined,
          cardStatus: out.card ? 'open' : undefined,
          idempotencyKey: out.card ? newId() : undefined,
          requests: out.requests,
        },
      ])
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong')
    } finally {
      setSending(false)
    }
  }

  async function submit(m: Message) {
    if (m.cardStatus !== 'open' || !m.idempotencyKey) return
    update(m.id, { cardStatus: 'submitting', cardError: undefined })
    try {
      const res = await api<SubmitOut>('/requests', {
        method: 'POST',
        headers: { 'Idempotency-Key': m.idempotencyKey },
        body: JSON.stringify({ session_id: sessionId }),
      })
      update(m.id, { cardStatus: 'done' })
      setMessages((ms) => [...ms, { id: newId(), role: 'assistant', text: res.message }])
    } catch (e) {
      // 503: keep the card open with the SAME idempotency key so a retry cannot duplicate (T12)
      const msg = e instanceof ApiError ? e.message : 'Submission failed'
      update(m.id, { cardStatus: e instanceof ApiError && e.status === 409 ? 'cancelled' : 'open', cardError: msg })
    }
  }

  function cancelCard(m: Message) {
    update(m.id, { cardStatus: 'cancelled' })
    void send('cancel')
  }

  function onSubmitForm(e: FormEvent) {
    e.preventDefault()
    void send(input)
  }

  function newChat() {
    setSessionId(newId())
    setMessages([WELCOME])
    setError('')
  }

  const last = messages[messages.length - 1]

  return (
    <div className="chat">
      <div className="chat-toolbar">
        <span className="muted small">Session {sessionId.slice(0, 8)}</span>
        <button className="link" onClick={newChat}>New conversation</button>
      </div>
      <div className="messages" aria-live="polite">
        {messages.map((m) => (
          <div key={m.id} className={`msg ${m.role}`}>
            {/* Plain text rendering: a "<script>" message is shown, never executed (T10) */}
            <p className="bubble">{m.text}</p>
            {m.requests && m.requests.length > 0 && (
              <ul className="mini-requests">
                {m.requests.map((r) => (
                  <li key={r.number}>
                    <strong>{r.number}</strong> {r.item}: {r.stage}
                    {r.pending_type && (
                      <span className="muted">
                        {' '}
                        · with {r.pending_with.join(', ')} for {formatHours(r.pending_hours)}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {m.card && (
              <ConfirmCard
                card={m.card}
                status={m.cardStatus ?? 'open'}
                error={m.cardError}
                onSubmit={() => submit(m)}
                onCancel={() => cancelCard(m)}
              />
            )}
            {m === last && m.role === 'assistant' && m.options && m.options.length > 0 && (
              <div className="options">
                {m.options.map((o) => (
                  <button key={o} onClick={() => send(o)} disabled={sending}>
                    {o}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        {sending && <div className="msg assistant"><p className="bubble typing">…</p></div>}
        <div ref={endRef} />
      </div>
      {error && <p className="error">{error}</p>}
      <form className="composer" onSubmit={onSubmitForm}>
        <input
          aria-label="Message"
          value={input}
          maxLength={MAX_CHARS}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Type your request…"
          disabled={sending}
        />
        <span className="muted small counter">{input.length}/{MAX_CHARS}</span>
        <button className="primary" type="submit" disabled={sending || !input.trim()}>
          Send
        </button>
      </form>
    </div>
  )
}
