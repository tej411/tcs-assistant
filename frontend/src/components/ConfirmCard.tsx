import type { Card } from '../types'

const LABELS: Record<string, string> = {
  ELIGIBLE: 'Eligible',
  NOT_ELIGIBLE: 'Needs approval',
  NEEDS_REVIEW: 'Needs review',
}

function pretty(key: string): string {
  return key.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
}

interface Props {
  card: Card
  status: 'open' | 'submitting' | 'done' | 'cancelled'
  error?: string
  onSubmit: () => void
  onCancel: () => void
}

// Confirmation card (R1). All text is rendered as plain React text nodes: never as HTML (T10).
export default function ConfirmCard({ card, status, error, onSubmit, onCancel }: Props) {
  const busy = status === 'submitting'
  const closed = status === 'done' || status === 'cancelled'
  return (
    <div className={`confirm-card ${closed ? 'closed' : ''}`} data-testid="confirm-card">
      <div className="card-head">
        <strong>{card.item}</strong>
        <span className={`badge ${card.decision.toLowerCase()}`}>{LABELS[card.decision] ?? card.decision}</span>
      </div>
      <table className="details">
        <tbody>
          {Object.entries(card.details).map(([k, v]) => (
            <tr key={k}>
              <th>{pretty(k)}</th>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="route">
        Route: <strong>{card.route}</strong>
      </p>
      {card.reasons.length > 0 && (
        <ul className="reasons">
          {card.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      )}
      {card.citations.length > 0 && <p className="muted small">Policy: {card.citations.join(', ')}</p>}
      {error && <p className="error">{error}</p>}
      {!closed && (
        <div className="actions">
          {/* Disabled while submitting AND the same idempotency key is reused on retry (T11) */}
          <button className="primary" onClick={onSubmit} disabled={busy}>
            {busy ? 'Submitting…' : error ? 'Try again' : 'Submit request'}
          </button>
          <button onClick={onCancel} disabled={busy}>Cancel</button>
        </div>
      )}
      {status === 'done' && <p className="muted small">Submitted.</p>}
      {status === 'cancelled' && <p className="muted small">Cancelled.</p>}
    </div>
  )
}
