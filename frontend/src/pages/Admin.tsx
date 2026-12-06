import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { API_BASE, ApiError, api, apiRaw, money, query } from '../api'
import type {
  AlertRule, Breach, CallsPage, FilterOptions, StageRow, TopItem, TopUser, TrendPoint, UsageSummary,
} from '../types'

interface Filters {
  date_from: string
  date_to: string
  catalog_item: string
  user: string
  department: string
  intent: string
  stage: string
  model: string
}

const EMPTY: Filters = { date_from: '', date_to: '', catalog_item: '', user: '', department: '', intent: '', stage: '', model: '' }
const PAGE_SIZE = 25

function daysAgo(n: number): string {
  const d = new Date()
  d.setDate(d.getDate() - n)
  return d.toISOString().slice(0, 10)
}

export default function Admin() {
  const [filters, setFilters] = useState<Filters>({ ...EMPTY, date_from: daysAgo(30), date_to: daysAgo(0) })
  const [opts, setOpts] = useState<FilterOptions | null>(null)
  const [summary, setSummary] = useState<UsageSummary | null>(null)
  const [trend, setTrend] = useState<TrendPoint[]>([])
  const [users, setUsers] = useState<TopUser[]>([])
  const [items, setItems] = useState<TopItem[]>([])
  const [stages, setStages] = useState<StageRow[]>([])
  const [calls, setCalls] = useState<CallsPage | null>(null)
  const [page, setPage] = useState(1)
  const [alerts, setAlerts] = useState<AlertRule[]>([])
  const [breaches, setBreaches] = useState<Breach[]>([])
  const [error, setError] = useState('')
  const [denied, setDenied] = useState(false)

  const q = useMemo(() => query({ ...filters }), [filters])

  const loadAlerts = useCallback(async () => {
    const [a, b] = await Promise.all([api<AlertRule[]>('/admin/alerts'), api<Breach[]>('/admin/alerts/breaches')])
    setAlerts(a)
    setBreaches(b)
  }, [])

  useEffect(() => {
    api<FilterOptions>('/admin/usage/options')
      .then(setOpts)
      .catch((e) => (e instanceof ApiError && e.status === 403 ? setDenied(true) : setError(e.message)))
    Promise.all([api<AlertRule[]>('/admin/alerts'), api<Breach[]>('/admin/alerts/breaches')])
      .then(([a, b]) => {
        setAlerts(a)
        setBreaches(b)
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (denied) return
    Promise.all([
      api<UsageSummary>(`/admin/usage/summary${q}`),
      api<TrendPoint[]>(`/admin/usage/trend${q}`),
      api<TopUser[]>(`/admin/usage/top-users${q}`),
      api<TopItem[]>(`/admin/usage/top-items${q}`),
      api<StageRow[]>(`/admin/usage/by-stage${q}`),
    ])
      .then(([s, t, u, i, st]) => {
        setError('')
        setSummary(s)
        setTrend(t)
        setUsers(u)
        setItems(i)
        setStages(st)
      })
      .catch((e) => (e instanceof ApiError && e.status === 403 ? setDenied(true) : setError(e.message)))
  }, [q, denied])

  useEffect(() => {
    if (denied) return
    const sep = q ? '&' : '?'
    api<CallsPage>(`/admin/usage/calls${q}${sep}page=${page}&page_size=${PAGE_SIZE}`)
      .then(setCalls)
      .catch(() => {})
  }, [q, page, denied])

  const set = (k: keyof Filters) => (e: { target: { value: string } }) => {
    setPage(1)
    setFilters((f) => ({ ...f, [k]: e.target.value }))
  }

  async function exportCsv() {
    // A plain link can't send the auth header, so fetch the CSV and download the blob.
    const res = await apiRaw(`/admin/usage/export.csv${q}`)
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a')
    a.href = url
    a.download = 'usage.csv'
    a.click()
    URL.revokeObjectURL(url)
  }

  if (denied) return <div className="page"><p className="error">Access denied: this page is for administrators only.</p></div>

  const userName = (id: string | null) => opts?.users.find((u) => u.sys_id === id)?.name ?? id ?? ''
  const pages = calls ? Math.max(1, Math.ceil(calls.total / PAGE_SIZE)) : 1

  return (
    <div className="page admin">
      <div className="page-head">
        <h2>LLM usage &amp; cost</h2>
        <button onClick={() => exportCsv().catch((e) => setError(e.message))}>Export CSV</button>
      </div>

      <div className="filters">
        <label>From<input type="date" value={filters.date_from} onChange={set('date_from')} /></label>
        <label>To<input type="date" value={filters.date_to} onChange={set('date_to')} /></label>
        <Select label="Catalog item" value={filters.catalog_item} onChange={set('catalog_item')} values={opts?.catalog_items} />
        <label>User
          <select value={filters.user} onChange={set('user')}>
            <option value="">All</option>
            {opts?.users.map((u) => <option key={u.sys_id} value={u.sys_id}>{u.name}</option>)}
          </select>
        </label>
        <Select label="Department" value={filters.department} onChange={set('department')} values={opts?.departments} />
        <Select label="Intent" value={filters.intent} onChange={set('intent')} values={opts?.intents} />
        <label>Stage
          <select value={filters.stage} onChange={set('stage')}>
            <option value="">All</option>
            <option value="rag">RAG (embedding + retrieval)</option>
            {opts?.stages.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <Select label="Model" value={filters.model} onChange={set('model')} values={opts?.models} />
        <button className="link" onClick={() => { setPage(1); setFilters(EMPTY) }}>Clear</button>
      </div>
      {error && <p className="error">{error}</p>}

      {breaches.length > 0 && (
        <div className="breaches">
          <strong>⚠ {breaches.length} alert threshold breach{breaches.length > 1 ? 'es' : ''}</strong>
          <ul>
            {breaches.slice(0, 6).map((b, i) => (
              <li key={i}>
                {b.when}: {b.scope === 'user' ? b.user_name : 'All users'}: {b.period} {b.metric}{' '}
                <strong>{b.metric === 'cost' ? money(b.value) : b.value.toLocaleString()}</strong> &gt;{' '}
                {b.metric === 'cost' ? money(b.threshold) : b.threshold.toLocaleString()}
              </li>
            ))}
          </ul>
        </div>
      )}

      {summary && (
        <div className="cards">
          <Stat label="Total tokens" value={summary.total_tokens.toLocaleString()}
                sub={`${summary.prompt_tokens.toLocaleString()} in · ${summary.completion_tokens.toLocaleString()} out`} />
          <Stat label="Total cost" value={money(summary.total_cost, summary.currency)} />
          <Stat label="LLM calls" value={summary.calls.toLocaleString()} sub={`${summary.requests} requests`} />
          <Stat label="Avg cost / request" value={money(summary.avg_cost_per_request, summary.currency)} />
        </div>
      )}

      <section className="panel">
        <h3>Trend</h3>
        <ResponsiveContainer width="100%" height={240}>
          <LineChart data={trend}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="date" tick={{ fontSize: 11 }} />
            <YAxis yAxisId="t" tick={{ fontSize: 11 }} />
            <YAxis yAxisId="c" orientation="right" tick={{ fontSize: 11 }} />
            <Tooltip />
            <Legend />
            <Line yAxisId="t" type="monotone" dataKey="tokens" stroke="#2563eb" dot={false} name="Tokens" />
            <Line yAxisId="c" type="monotone" dataKey="cost" stroke="#d97706" dot={false} name="Cost (EUR)" />
          </LineChart>
        </ResponsiveContainer>
      </section>

      <div className="two-col">
        <section className="panel">
          <h3>Top 10 users by cost</h3>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={users} layout="vertical" margin={{ left: 40 }}>
              <XAxis type="number" tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Bar dataKey="cost" fill="#2563eb" name="Cost (EUR)" />
            </BarChart>
          </ResponsiveContainer>
        </section>
        <section className="panel">
          <h3>Catalog items by cost</h3>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={items} layout="vertical" margin={{ left: 40 }}>
              <XAxis type="number" tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="catalog_item" width={130} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Bar dataKey="cost" fill="#059669" name="Cost (EUR)" />
            </BarChart>
          </ResponsiveContainer>
        </section>
      </div>

      <section className="panel">
        <h3>By pipeline stage</h3>
        <table className="grid compact">
          <thead><tr><th>Stage</th><th>Calls</th><th>Tokens</th><th>Cost</th></tr></thead>
          <tbody>
            {stages.map((s) => (
              <tr key={s.stage}><td>{s.stage}</td><td>{s.calls}</td><td>{s.tokens.toLocaleString()}</td><td>{money(s.cost)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h3>Individual calls {calls && <span className="muted small">({calls.total})</span>}</h3>
        <div className="table-wrap">
          <table className="grid compact">
            <thead>
              <tr><th>Time</th><th>User</th><th>Request</th><th>Item</th><th>Intent</th><th>Stage</th><th>Model</th><th>In</th><th>Out</th><th>ms</th><th>Cost</th></tr>
            </thead>
            <tbody>
              {calls?.rows.map((r) => (
                <tr key={r.id} className={r.error ? 'row-error' : ''}>
                  <td>{r.timestamp}</td><td>{r.user_name}</td><td>{r.request_number ?? '-'}</td><td>{r.catalog_item ?? '-'}</td>
                  <td>{r.intent ?? '-'}</td><td>{r.stage}</td><td>{r.model}</td><td>{r.prompt_tokens}</td>
                  <td>{r.completion_tokens}</td><td>{r.latency_ms}</td><td>{money(r.cost, r.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="pager">
          <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
          <span className="muted small">Page {page} of {pages}</span>
          <button disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</button>
        </div>
      </section>

      <AlertsPanel alerts={alerts} users={opts?.users ?? []} userName={userName} onChange={() => loadAlerts().catch(() => {})} />
      <p className="muted small">API: {API_BASE}. Prices are notional demo values (see data/usage/price_table.json).</p>
    </div>
  )
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="stat">
      <span className="muted small">{label}</span>
      <strong>{value}</strong>
      {sub && <span className="muted small">{sub}</span>}
    </div>
  )
}

function Select({ label, value, onChange, values }: {
  label: string; value: string; onChange: (e: { target: { value: string } }) => void; values?: string[]
}) {
  return (
    <label>{label}
      <select value={value} onChange={onChange}>
        <option value="">All</option>
        {values?.map((v) => <option key={v} value={v}>{v}</option>)}
      </select>
    </label>
  )
}

function AlertsPanel({ alerts, users, userName, onChange }: {
  alerts: AlertRule[]; users: { sys_id: string; name: string }[]; userName: (id: string | null) => string; onChange: () => void
}) {
  const [form, setForm] = useState({ scope: 'user', user_sys_id: '', period: 'daily', metric: 'tokens', threshold: '' })
  const [err, setErr] = useState('')

  async function add(e: FormEvent) {
    e.preventDefault()
    setErr('')
    try {
      await api('/admin/alerts', {
        method: 'POST',
        body: JSON.stringify({ ...form, user_sys_id: form.scope === 'user' && form.user_sys_id ? form.user_sys_id : null,
          threshold: Number(form.threshold) }),
      })
      setForm((f) => ({ ...f, threshold: '' }))
      onChange()
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : 'Could not save')
    }
  }

  async function remove(id: number) {
    await api(`/admin/alerts/${id}`, { method: 'DELETE' })
    onChange()
  }

  return (
    <section className="panel">
      <h3>Usage alerts</h3>
      <table className="grid compact">
        <thead><tr><th>Scope</th><th>Period</th><th>Metric</th><th>Threshold</th><th /></tr></thead>
        <tbody>
          {alerts.map((a) => (
            <tr key={a.id}>
              <td>{a.scope === 'overall' ? 'All users combined' : a.user_sys_id ? userName(a.user_sys_id) : 'Each user'}</td>
              <td>{a.period}</td><td>{a.metric}</td>
              <td>{a.metric === 'cost' ? money(a.threshold) : a.threshold.toLocaleString()}</td>
              <td><button className="link" onClick={() => remove(a.id)}>Delete</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="alert-form" onSubmit={add}>
        <select value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value })}>
          <option value="overall">Overall</option><option value="user">Per user</option>
        </select>
        {form.scope === 'user' && (
          <select value={form.user_sys_id} onChange={(e) => setForm({ ...form, user_sys_id: e.target.value })}>
            <option value="">Each user</option>
            {users.map((u) => <option key={u.sys_id} value={u.sys_id}>{u.name}</option>)}
          </select>
        )}
        <select value={form.period} onChange={(e) => setForm({ ...form, period: e.target.value })}>
          <option value="daily">Daily</option><option value="monthly">Monthly</option>
        </select>
        <select value={form.metric} onChange={(e) => setForm({ ...form, metric: e.target.value })}>
          <option value="tokens">Tokens</option><option value="cost">Cost (EUR)</option>
        </select>
        <input type="number" min="0" step="any" placeholder="Threshold" required value={form.threshold}
               onChange={(e) => setForm({ ...form, threshold: e.target.value })} />
        <button className="primary" type="submit">Add alert</button>
      </form>
      {err && <p className="error">{err}</p>}
    </section>
  )
}
