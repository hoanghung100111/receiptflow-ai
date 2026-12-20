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

export const useReceiptFlowSession = create<ReceiptFlowSessionState>((set) => ({
  token: 'dev-admin-token',
  actor: null,
  setToken: (token) => set({ token }),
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
  listCases: (status = '') =>
    rfFetch<{ items: ExpenseCaseSummary[]; next_cursor: string | null }>(
      status ? `/v1/cases?processing_status=${encodeURIComponent(status)}` : '/v1/cases'
    ),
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
  listAdminJobs: () => rfFetch<{ items: AdminJobDto[] }>('/v1/admin/jobs?limit=30'),
  listAdminOutbox: () => rfFetch<{ items: AdminOutboxDto[] }>('/v1/admin/outbox?limit=30'),
  drainWorkers: () =>
    rfFetch<{ extracted: boolean; outbox_dispatched: number }>('/v1/admin/workers/drain', {
      method: 'POST',
    }),
}
