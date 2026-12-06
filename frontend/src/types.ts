// Mirrors the backend's Pydantic models (backend/app/services/chat.py, status.py, api_admin.py).

export interface DemoUser {
  key: string
  name: string
  department: string
  title: string
  grade: string
  is_admin: boolean
}

export interface RequestStatus {
  number: string
  request_number: string
  item: string
  submitted: string
  state: string
  stage: string
  approval: string
  pending_type: 'approval' | 'fulfilment' | null
  pending_with: string[]
  pending_since: string | null
  pending_hours: number | null
  ai_decision: string
  ai_policy_ref: string
  ai_reason: string
}

export interface Card {
  item: string
  details: Record<string, string>
  decision: 'ELIGIBLE' | 'NOT_ELIGIBLE' | 'NEEDS_REVIEW'
  route: string
  reasons: string[]
  citations: string[]
}

export interface ChatOut {
  reply: string
  intent: string | null
  confidence: number | null
  options: string[]
  card: Card | null
  requests: RequestStatus[]
}

export interface SubmitOut {
  number: string
  approval: string
  message: string
}

export interface UsageSummary {
  total_tokens: number
  prompt_tokens: number
  completion_tokens: number
  total_cost: number
  currency: string
  calls: number
  requests: number
  avg_cost_per_request: number
}

export interface TrendPoint { date: string; tokens: number; cost: number; calls: number }
export interface TopUser { sys_id: string; name: string; department: string; tokens: number; cost: number; requests: number }
export interface TopItem { catalog_item: string; tokens: number; cost: number; calls: number }
export interface StageRow { stage: string; tokens: number; cost: number; calls: number }

export interface UsageCall {
  id: number
  timestamp: string
  user_name: string | null
  department: string | null
  session_id: string | null
  request_number: string | null
  catalog_item: string | null
  intent: string | null
  stage: string
  model: string
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  latency_ms: number
  cost: number
  currency: string
  error: string | null
}

export interface CallsPage { total: number; page: number; page_size: number; rows: UsageCall[] }

export interface FilterOptions {
  catalog_items: string[]
  departments: string[]
  intents: string[]
  stages: string[]
  models: string[]
  users: { sys_id: string; name: string }[]
}

export interface AlertRule {
  id: number
  scope: 'overall' | 'user'
  user_sys_id: string | null
  period: 'daily' | 'monthly'
  metric: 'tokens' | 'cost'
  threshold: number
}

export interface Breach {
  alert_id: number
  scope: string
  period: string
  metric: string
  threshold: number
  when: string
  value: number
  user_sys_id: string | null
  user_name: string | null
}
