import { useEffect, useState } from 'react'
import { create } from 'zustand'

export type PortalId = 'employee' | 'finance' | 'admin'
export type UserRole = 'SUBMITTER' | 'REVIEWER' | 'ADMIN'

export interface ActorMe {
  user_id: string
  role: UserRole
  approval_limit_vnd: string
  can_force_reclaim: boolean
  allowed_portals: PortalId[]
}

export interface ExpenseCaseSummary {
  expense_case_id: string
  case_code: string
  submitter_user_id: string
  purpose: string
  description: string
  category_code: string
  expense_report_id: string | null
  current_version_number: number
  processing_status: string
  sync_status: string
  required_approval_tier: number
  claimed_by_user_id: string | null
  created_at: string
  updated_at: string
}

export interface SubmissionVersionDto {
  submission_version_id: string
  version_number: number
  mime_type: string
  sharpness_score: number
  source_kind: string
}

export interface ExtractionRunDto {
  extraction_run_id: string
  pipeline_code: string
  seller_normalized: string | null
  seller_address_normalized: string | null
  timestamp_normalized: string | null
  total_cost_normalized: string | null
  currency: string | null
  base_total_cost_vnd: string | null
  risk_flags: string[]
  evidence_map: Record<string, unknown>
}

export interface ReviewDecisionDto {
  decision_type: string
  reviewer_user_id: string
  final_seller: string | null
  final_seller_address: string | null
  final_timestamp: string | null
  final_total_cost: string | null
  final_currency: string | null
  change_request_message: string | null
  edited_fields: string[]
}

export interface CaseSnapshot {
  case: ExpenseCaseSummary
  versions: SubmissionVersionDto[]
  extraction_runs: Record<string, ExtractionRunDto>
  review_decisions: Record<string, ReviewDecisionDto>
}

export interface ExpenseReportDto {
  expense_report_id: string
  report_code: string
  title: string
  advance_amount_vnd: string
  status: string
  created_at: string
}

export interface SpendSummaryDto {
  total_cases: number
  total_approved_vnd: string
  total_pending_vnd: string
  stp_auto_approved_count: number
  risk_flagged_count: number
  human_correction_rate: number
  status_counts: Record<string, number>
  category_totals_vnd: Record<string, string>
}

export interface AdminOverviewDto {
  platform: {
    environment: string
    service_role: string
    active_pipeline: string
    database_backend: string
    storage_backend: string
    config_sha256: string
    prompts_sha256: string
    auto_approve_enabled: boolean
    auto_approve_limit_vnd: number
    tier1_approval_limit_vnd: number
  }
  queues: {
    jobs: Record<string, number>
    outbox: Record<string, number>
  }
  sre: {
    severity: string
    fault_domain: string
    summary: string
  }
}

export interface AdminJobDto {
  job_id: string
  expense_case_id: string
  job_status: string
  attempt_count: number
  max_attempts: number
  lease_epoch: number
  last_error_code: string | null
  created_at: string
}

export interface AuditEventDto {
  audit_event_id: string
  action_name: string
  actor_user_id: string | null
  actor_role: string
  metadata: Record<string, unknown>
  occurred_at: string
}

export interface DbaHealthDto {
  backend: string
  xid_age: number
  wraparound_pct: number
  tables: Array<{
    table_name: string
    n_live_tup: number
    n_dead_tup: number
    dead_tuple_pct: number | null
    n_tup_hot_upd: number
  }>
  indexes: Array<{
    table_name: string
    index_name: string
    idx_scan: number
    index_size: string
  }>
}

export interface DepartmentDto {
  department_id: string
  department_code: string
  department_name: string
  monthly_budget_vnd: string
  is_active: boolean
}

export interface DirectoryUserDto {
  user_id: string
  email: string
  full_name: string
  role: UserRole
  approval_limit_vnd: string
  department_id: string | null
  is_active: boolean
}

export interface ApprovalPolicyDto {
  policy_id: string
  department_id: string | null
  category_code: string
  min_amount_vnd: string
  max_amount_vnd: string | null
  required_tier: number
  auto_approve_allowed: boolean
  sla_hours: number
  is_active: boolean
}

export interface AdminOutboxDto {
  outbox_event_id: string
  event_type: string
  expense_case_id: string
  event_status: string
  attempt_count: number
  max_attempts: number
  idempotency_key: string
  last_error: string | null
  created_at: string
}

interface ReceiptFlowSessionState {
  token: string
  actor: ActorMe | null
  setToken: (token: string) => void
  setActor: (actor: ActorMe | null) => void
}

const SESSION_STORAGE_KEY = 'receiptflow_bearer_token'

function getInitialToken(): string {
  if (typeof window === 'undefined') return ''
  const saved = window.sessionStorage.getItem(SESSION_STORAGE_KEY)
  if (saved) return saved
  const host = window.location.hostname
  return host === 'localhost' || host === '127.0.0.1' ? 'dev-admin-token' : ''
}

export const useReceiptFlowSession = create<ReceiptFlowSessionState>((set) => ({
  token: getInitialToken(),
  actor: null,
  setToken: (token) => {
    if (typeof window !== 'undefined') {
      if (token) window.sessionStorage.setItem(SESSION_STORAGE_KEY, token)
      else window.sessionStorage.removeItem(SESSION_STORAGE_KEY)
    }
    set({ token })
  },
  setActor: (actor) => set({ actor }),
}))

export function formatVnd(raw: string | number | null | undefined): string {
  const num = Number(raw || 0)
  return `${Math.round(num).toLocaleString('vi-VN')} ₫`
}

async function rfFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = useReceiptFlowSession.getState().token
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const resp = await fetch(path, { ...init, headers })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const problem = (await resp.json()) as { detail?: string; title?: string }
      detail = problem.detail || problem.title || detail
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail)
  }
  return resp.json() as Promise<T>
}

export const receiptFlowApi = {
  getMe: () => rfFetch<ActorMe>('/v1/auth/me'),
  listCases: (status = '', cursor = '') => {
    const params = new URLSearchParams()
    if (status) params.set('processing_status', status)
    if (cursor) params.set('cursor', cursor)
    const qs = params.toString()
    return rfFetch<{ items: ExpenseCaseSummary[]; next_cursor: string | null }>(
      qs ? `/v1/cases?${qs}` : '/v1/cases'
    )
  },
  getCase: (caseId: string) => rfFetch<CaseSnapshot>(`/v1/cases/${encodeURIComponent(caseId)}`),
  fetchImageBlobUrl: async (caseId: string, versionNumber: number): Promise<string> => {
    const token = useReceiptFlowSession.getState().token
    const resp = await fetch(
      `/v1/cases/${encodeURIComponent(caseId)}/versions/${versionNumber}/image`,
      { headers: { Authorization: `Bearer ${token}` } }
    )
    if (!resp.ok) throw new Error(`Image fetch failed (${resp.status})`)
    const blob = await resp.blob()
    return URL.createObjectURL(blob)
  },
  submitCase: (formData: FormData) =>
    rfFetch<CaseSnapshot>('/v1/cases', { method: 'POST', body: formData }),
  resubmitVersion: (caseId: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return rfFetch<CaseSnapshot>(`/v1/cases/${encodeURIComponent(caseId)}/versions`, {
      method: 'POST',
      body: fd,
    })
  },
  withdrawCase: (caseId: string) =>
    rfFetch<CaseSnapshot>(`/v1/cases/${encodeURIComponent(caseId)}/withdraw`, { method: 'POST' }),
  getCaseAudit: (caseId: string) =>
    rfFetch<{ items: AuditEventDto[] }>(`/v1/cases/${encodeURIComponent(caseId)}/audit`),
  listReports: () => rfFetch<{ items: ExpenseReportDto[] }>('/v1/reports'),
  createReport: (title: string, advanceAmountVnd = 0) =>
    rfFetch<ExpenseReportDto>('/v1/reports', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, advance_amount_vnd: String(advanceAmountVnd) }),
    }),
  claimCase: (caseId: string) =>
    rfFetch<CaseSnapshot>(`/v1/cases/${encodeURIComponent(caseId)}/claim`, { method: 'POST' }),
  submitReview: (caseId: string, payload: Record<string, unknown>) =>
    rfFetch<CaseSnapshot>(`/v1/cases/${encodeURIComponent(caseId)}/reviews`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  getSpendSummary: () => rfFetch<SpendSummaryDto>('/v1/analytics/spend-summary'),
  getAdminOverview: () => rfFetch<AdminOverviewDto>('/v1/admin/overview'),
  getDbaHealth: () => rfFetch<DbaHealthDto>('/v1/admin/dba-health'),
  listAdminJobs: () => rfFetch<{ items: AdminJobDto[] }>('/v1/admin/jobs?limit=30'),
  listAdminOutbox: () => rfFetch<{ items: AdminOutboxDto[] }>('/v1/admin/outbox?limit=30'),
  drainWorkers: () =>
    rfFetch<{ extracted: boolean; outbox_dispatched: number }>('/v1/admin/workers/drain', {
      method: 'POST',
    }),
  retryOutboxEvent: (outboxEventId: string) =>
    rfFetch<{ outbox_event_id: string; event_status: string }>(
      `/v1/admin/outbox/${encodeURIComponent(outboxEventId)}/retry`,
      { method: 'POST' }
    ),
  createSseTicket: () =>
    rfFetch<{ ticket: string; ttl_seconds: number }>('/v1/events/ticket', { method: 'POST' }),
  listSocEvents: () =>
    rfFetch<{
      items: Array<{
        timestamp_utc: string
        event_type: string
        severity: string
        path: string
        source_ip: string
        detail: string
      }>
    }>('/v1/admin/soc-events?limit=30'),
  validateMst: (taxId: string) =>
    rfFetch<{ tax_id: string; is_valid: boolean; is_branch: boolean; reason: string }>(
      `/v1/accounting/validate-mst/${encodeURIComponent(taxId)}`
    ),
  generateVietQr: (payload: {
    bank_bin: string
    account_number: string
    amount_vnd: string
    reference: string
  }) =>
    rfFetch<{
      bank_bin: string
      account_number: string
      amount_vnd: string
      reference: string
      emv_qr_payload: string
    }>('/v1/accounting/vietqr', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  downloadMisaCsv: async () => {
    const token = useReceiptFlowSession.getState().token
    const resp = await fetch('/v1/accounting/export/misa-csv', {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!resp.ok) throw new Error(`MISA CSV export failed (${resp.status})`)
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'receiptflow_misa_export.csv'
    link.click()
    URL.revokeObjectURL(url)
  },
  listDepartments: () => rfFetch<{ items: DepartmentDto[] }>('/v1/admin/departments'),
  upsertDepartment: (payload: {
    department_code: string
    department_name: string
    monthly_budget_vnd: string
  }) =>
    rfFetch<DepartmentDto>('/v1/admin/departments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  listUsers: () => rfFetch<{ items: DirectoryUserDto[] }>('/v1/admin/users'),
  upsertUser: (payload: {
    email: string
    full_name: string
    role: UserRole
    approval_limit_vnd: string
  }) =>
    rfFetch<DirectoryUserDto>('/v1/admin/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  listPolicies: () => rfFetch<{ items: ApprovalPolicyDto[] }>('/v1/admin/policies'),
  upsertPolicy: (payload: {
    category_code: string
    min_amount_vnd: string
    max_amount_vnd: string | null
    required_tier: number
    auto_approve_allowed: boolean
    sla_hours: number
  }) =>
    rfFetch<ApprovalPolicyDto>('/v1/admin/policies', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
}

export function useLivePortalEvents(onSummary: () => void): boolean {
  const token = useReceiptFlowSession((s) => s.token)
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    if (!token) return
    let active = true
    let es: EventSource | null = null
    async function connect() {
      try {
        const { ticket } = await receiptFlowApi.createSseTicket()
        if (!active) return
        es = new EventSource(`/v1/events/stream?ticket=${encodeURIComponent(ticket)}`)
        es.onopen = () => setConnected(true)
        es.onerror = () => setConnected(false)
        es.addEventListener('summary', () => {
          onSummary()
        })
      } catch {
        setConnected(false)
      }
    }
    void connect()
    return () => {
      active = false
      setConnected(false)
      es?.close()
    }
  }, [token, onSummary])

  return connected
}

export function exportCasesToCsv(cases: ExpenseCaseSummary[], filename = 'receiptflow_cases.csv') {
  const headers = [
    'Case Code',
    'Purpose',
    'Category',
    'Tier',
    'Processing Status',
    'Sync Status',
    'Updated At',
  ]
  const rows = cases.map((c) => [
    c.case_code,
    `"${(c.purpose || '').replace(/"/g, '""')}"`,
    c.category_code,
    `T${c.required_approval_tier}`,
    c.processing_status,
    c.sync_status,
    c.updated_at,
  ])
  const csv = '\uFEFF' + [headers.join(','), ...rows.map((r) => r.join(','))].join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}
