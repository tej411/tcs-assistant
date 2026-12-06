import { useEffect, useState } from 'react'
import { api, formatHours } from '../api'
import type { RequestStatus } from '../types'

// R10: only the signed-in user's own requests; refreshed on every view and on demand.
export default function MyRequests() {
  const [rows, setRows] = useState<RequestStatus[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [updated, setUpdated] = useState<Date | null>(null)
  const [tick, setTick] = useState(0)          // bump to refresh

  useEffect(() => {
    let cancelled = false
    api<RequestStatus[]>('/requests')
      .then((r) => {
        if (cancelled) return
        setRows(r)
        setError('')
        setUpdated(new Date())
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : 'Could not load requests'))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [tick])

  const load = () => {
    setLoading(true)
    setTick((t) => t + 1)
  }

  return (
    <div className="page">
      <div className="page-head">
        <h2>My Requests</h2>
        <div>
          {updated && <span className="muted small">Updated {updated.toLocaleTimeString()} </span>}
          <button onClick={load} disabled={loading}>{loading ? 'Refreshing…' : 'Refresh'}</button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {!loading && rows.length === 0 && !error && <p className="muted">You have no requests yet.</p>}
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th>Number</th>
                <th>Item</th>
                <th>Submitted</th>
                <th>State</th>
                <th>Stage</th>
                <th>Approval</th>
                <th>Pending with</th>
                <th>Time pending</th>
                <th>AI decision</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.number}>
                  <td>
                    <strong>{r.number}</strong>
                    <div className="muted small">{r.request_number}</div>
                  </td>
                  <td>{r.item}</td>
                  <td>{new Date(r.submitted).toLocaleDateString()}</td>
                  <td>{r.state}</td>
                  <td>{r.stage}</td>
                  <td><span className={`badge appr-${r.approval.replace(/\s/g, '-')}`}>{r.approval}</span></td>
                  <td>
                    {r.pending_type ? (
                      <>
                        <span className="muted small">{r.pending_type === 'approval' ? 'Approver: ' : 'Fulfilment: '}</span>
                        {r.pending_with.join(', ')}
                      </>
                    ) : (
                      '-'
                    )}
                  </td>
                  <td>{r.pending_type ? formatHours(r.pending_hours) : '-'}</td>
                  <td className="small">
                    {r.ai_decision ? <span className={`badge ${r.ai_decision.toLowerCase()}`}>{r.ai_decision}</span> : '-'}
                    {r.ai_reason && <div className="muted">{r.ai_reason}</div>}
                    {r.ai_policy_ref && <div className="muted">{r.ai_policy_ref}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
