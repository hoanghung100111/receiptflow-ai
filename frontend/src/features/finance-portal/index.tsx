import { useCallback, useEffect, useMemo, useState } from 'react'
import { CheckCheck, Download, Radio, RefreshCw, Search as SearchIcon } from 'lucide-react'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { toast } from 'sonner'
import {
  type ExpenseCaseSummary,
  type SpendSummaryDto,
  exportCasesToCsv,
  formatVnd,
  receiptFlowApi,
  useLivePortalEvents,
  useReceiptFlowSession,
} from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { KpiMetricStrip } from '@/components/ui/kpi-metric-strip'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Header } from '@/components/layout/header'
import { Main } from '@/components/layout/main'
import { PortalSessionSwitcher } from '@/components/layout/portal-session-switcher'
import { Search } from '@/components/search'
import { ThemeSwitch } from '@/components/theme-switch'
import { ReviewCaseSheet } from '@/features/shared/review-case-sheet'
import { DepartmentBudgetsTab } from './department-budgets-tab'
import { InlineCaseInspector } from './inline-case-inspector'
import { VendorsCrmTab } from './vendors-crm-tab'
import { VietQrPayoutDialog } from './vietqr-payout-dialog'

export function FinancePortal() {
  const token = useReceiptFlowSession((s) => s.token)
  const actor = useReceiptFlowSession((s) => s.actor)
  const [summary, setSummary] = useState<SpendSummaryDto | null>(null)
  const [cases, setCases] = useState<ExpenseCaseSummary[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const [compactRows, setCompactRows] = useState(false)
  const [focusedIdx, setFocusedIdx] = useState(0)
  const [workspaceTab, setWorkspaceTab] = useState<'inbox' | 'vendors' | 'budgets' | 'analytics'>('inbox')
  const [statusFilter, setStatusFilter] = useState('ALL')
  const [categoryFilter, setCategoryFilter] = useState('ALL')
  const [tierFilter, setTierFilter] = useState('ALL')
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [bulkApproving, setBulkApproving] = useState(false)
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null)

  const hasAccess = actor?.role === 'REVIEWER' || actor?.role === 'ADMIN'

  const loadData = useCallback(async () => {
    if (!hasAccess) return
    try {
      const [sum, list] = await Promise.all([
        receiptFlowApi.getSpendSummary(),
        receiptFlowApi.listCases(statusFilter === 'ALL' ? '' : statusFilter),
      ])
      setSummary(sum)
      setCases(list.items)
      setNextCursor(list.next_cursor)
      setSelectedIds([])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load finance portal')
    }
  }, [hasAccess, statusFilter])

  const liveConnected = useLivePortalEvents(loadData)

  useEffect(() => {
    void loadData()
  }, [token, loadData])

  const filteredCases = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return cases.filter((c) => {
      if (categoryFilter !== 'ALL' && c.category_code !== categoryFilter) return false
      if (tierFilter !== 'ALL' && String(c.required_approval_tier) !== tierFilter) return false
      if (!q) return true
      return (
        c.case_code.toLowerCase().includes(q) ||
        c.purpose.toLowerCase().includes(q) ||
        c.category_code.toLowerCase().includes(q)
      )
    })
  }, [cases, categoryFilter, tierFilter, searchQuery])

  async function handleLoadMore() {
    if (!nextCursor) return
    setLoadingMore(true)
    try {
      const page = await receiptFlowApi.listCases(
        statusFilter === 'ALL' ? '' : statusFilter,
        nextCursor
      )
      setCases((prev) => [...prev, ...page.items])
      setNextCursor(page.next_cursor)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Load more failed')
    } finally {
      setLoadingMore(false)
    }
  }

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (!hasAccess || selectedCaseId || filteredCases.length === 0) return
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      if (e.key === 'j' || e.key === 'ArrowDown') {
        e.preventDefault()
        setFocusedIdx((i) => Math.min(filteredCases.length - 1, i + 1))
      } else if (e.key === 'k' || e.key === 'ArrowUp') {
        e.preventDefault()
        setFocusedIdx((i) => Math.max(0, i - 1))
      } else if (e.key === 'Enter') {
        const target = filteredCases[focusedIdx]
        if (target) setSelectedCaseId(target.expense_case_id)
      } else if (e.key === 'a') {
        const target = filteredCases[focusedIdx]
        if (!target || target.processing_status !== 'READY_FOR_REVIEW') return
        e.preventDefault()
        void (async () => {
          try {
            const snap = await receiptFlowApi.getCase(target.expense_case_id)
            const latest = snap.versions[snap.versions.length - 1]
            await receiptFlowApi.submitReview(target.expense_case_id, {
              submission_version_id: latest.submission_version_id,
              decision_type: 'APPROVE',
            })
            toast.success(`Quick-approved ${target.case_code}`)
            await loadData()
          } catch (err) {
            toast.error(err instanceof Error ? err.message : 'Quick approve failed')
          }
        })()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [hasAccess, selectedCaseId, filteredCases, focusedIdx, loadData])

  const chartData = Object.entries(summary?.category_totals_vnd ?? {}).map(([name, val]) => ({
    name,
    amount: Number(val),
  }))

  function toggleSelect(caseId: string) {
    setSelectedIds((prev) =>
      prev.includes(caseId) ? prev.filter((id) => id !== caseId) : [...prev, caseId]
    )
  }

  async function handleBulkApprove() {
    if (selectedIds.length === 0) return
    setBulkApproving(true)
    let ok = 0
    let failed = 0
    for (const cid of selectedIds) {
      try {
        const snap = await receiptFlowApi.getCase(cid)
        const latest = snap.versions[snap.versions.length - 1]
        await receiptFlowApi.submitReview(cid, {
          submission_version_id: latest.submission_version_id,
          decision_type: 'APPROVE',
        })
        ok += 1
      } catch {
        failed += 1
      }
    }
    setBulkApproving(false)
    toast.success(`Bulk approve finished: ${ok} approved, ${failed} skipped/failed`)
    await loadData()
  }

  return (
    <>
      <Header fixed>
        <Search />
        <div className='ms-auto flex items-center space-x-3'>
          <Badge variant={liveConnected ? 'secondary' : 'outline'} className='gap-1 text-xs'>
            <Radio className={`h-3 w-3 ${liveConnected ? 'text-emerald-600' : 'text-muted-foreground'}`} />
            {liveConnected ? 'Live SSE' : 'Polling'}
          </Badge>
          <PortalSessionSwitcher />
          <ThemeSwitch />
        </div>
      </Header>

      <Main>
        <div className='mb-4 flex flex-wrap items-center justify-between gap-2'>
          <div>
            <h1 className='text-2xl font-semibold tracking-tight'>
              Spend &amp; Approval Operations
            </h1>
            <p className='text-sm text-muted-foreground'>
              Real-time expense auditing, department budget guardrails, and accounting sync.
            </p>
          </div>
          <div className='flex flex-wrap items-center gap-2'>
            {hasAccess && <VietQrPayoutDialog />}
            <Button
              variant='outline'
              size='sm'
              className='shadow-2xs'
              disabled={!hasAccess || filteredCases.length === 0}
              onClick={() => exportCasesToCsv(filteredCases)}
            >
              <Download className='mr-1.5 h-3.5 w-3.5' />
              Export CSV
            </Button>
            <Button
              size='sm'
              className='btn-ramp-charcoal'
              disabled={!hasAccess}
              onClick={() =>
                void receiptFlowApi.downloadMisaCsv().catch((e: unknown) => toast.error(String(e)))
              }
            >
              <Download className='mr-1.5 h-3.5 w-3.5' />
              Sync MISA AMIS
            </Button>
            {selectedIds.length > 0 && (
              <Button
                size='sm'
                className='btn-ramp-primary gap-1.5'
                disabled={bulkApproving}
                onClick={() => void handleBulkApprove()}
              >
                <CheckCheck className='h-3.5 w-3.5' />
                <span>Approve {selectedIds.length} Selected</span>
                <span className='rf-keycap'>A</span>
              </Button>
            )}
            <Button
              variant='ghost'
              size='icon'
              className='h-8 w-8'
              title='Refresh'
              onClick={() => void loadData()}
              disabled={!hasAccess}
            >
              <RefreshCw className='h-4 w-4' />
            </Button>
          </div>
        </div>

        {!hasAccess ? (
          <Card>
            <CardHeader>
              <CardTitle>Access Restricted (403)</CardTitle>
              <CardDescription>
                Switch session to Finance Reviewer or Admin to access the Approval Inbox &amp; Spend
                Analytics.
              </CardDescription>
            </CardHeader>
          </Card>
        ) : (
          <div className='space-y-5'>
            <div className='flex items-center gap-6 border-b pb-2.5 text-sm'>
              {(
                [
                  ['inbox', 'Approval Inbox', summary?.status_counts?.READY_FOR_REVIEW ?? 0],
                  ['vendors', 'Vendors CRM', null],
                  ['budgets', 'Department Budgets', null],
                  ['analytics', 'Spend Analytics', null],
                ] as const
              ).map(([id, label, count]) => {
                const active = workspaceTab === id
                return (
                  <button
                    key={id}
                    type='button'
                    onClick={() => setWorkspaceTab(id)}
                    className={`flex items-center gap-2 pb-1 text-xs font-medium transition-colors ${
                      active
                        ? 'border-b-2 border-foreground font-semibold text-foreground'
                        : 'text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    <span>{label}</span>
                    {count !== null && (
                      <Badge
                        variant={active ? 'default' : 'secondary'}
                        className='h-4 px-1.5 text-[10px] tabular-nums'
                      >
                        {count}
                      </Badge>
                    )}
                  </button>
                )
              })}
            </div>

            <KpiMetricStrip
              items={[
                {
                  label: 'Approved Spend (VND)',
                  value: formatVnd(summary?.total_approved_vnd),
                  subtext: 'Posted to Zero-Sum Ledger & ERP/Sheets',
                  tone: 'success',
                },
                {
                  label: 'Pending Sign-Off (VND)',
                  value: formatVnd(summary?.total_pending_vnd),
                  subtext: `${summary?.status_counts?.READY_FOR_REVIEW ?? 0} cases awaiting Finance review`,
                  tone: 'warn',
                },
                {
                  label: 'STP Auto-Approved',
                  value: String(summary?.stp_auto_approved_count ?? 0),
                  subtext: 'Zero-touch GDT XML & policy compliant',
                },
                {
                  label: 'Human Correction / Risk',
                  value: `${Math.round((summary?.human_correction_rate ?? 0) * 100)}%`,
                  subtext: `${summary?.risk_flagged_count ?? 0} risk-flagged · feeds MLOps Drift Gate`,
                  tone: (summary?.risk_flagged_count ?? 0) > 0 ? 'danger' : 'default',
                },
              ]}
            />

            {workspaceTab === 'vendors' ? (
              <VendorsCrmTab
                cases={cases}
                onFilterCategory={(cat) => {
                  setCategoryFilter(cat)
                  setWorkspaceTab('inbox')
                }}
              />
            ) : workspaceTab === 'budgets' ? (
              <DepartmentBudgetsTab summary={summary} isAdmin={actor?.role === 'ADMIN'} />
            ) : workspaceTab === 'analytics' ? (
              <Card>
                <CardHeader>
                  <CardTitle>Spend by Category</CardTitle>
                  <CardDescription>Aggregated VND across active cases</CardDescription>
                </CardHeader>
                <CardContent className='h-72'>
                  {chartData.length === 0 ? (
                    <div className='flex h-full items-center justify-center text-sm text-muted-foreground'>
                      Submit and process receipts to populate category analytics.
                    </div>
                  ) : (
                    <ResponsiveContainer width='100%' height='100%'>
                      <BarChart data={chartData}>
                        <XAxis dataKey='name' fontSize={12} />
                        <YAxis fontSize={12} />
                        <Tooltip />
                        <Bar dataKey='amount' fill='#171615' radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </CardContent>
              </Card>
            ) : (
              <div className='grid grid-cols-1 gap-6 lg:grid-cols-12'>
              <Card className='lg:col-span-8'>
                <CardHeader className='space-y-3'>
                  <div className='flex flex-row flex-wrap items-center justify-between gap-2'>
                    <div>
                      <CardTitle>Unified Approval Inbox ({filteredCases.length})</CardTitle>
                      <CardDescription>
                        Ramp/Linear Master-Detail Split View — move with J/K, approve with A.
                      </CardDescription>
                    </div>
                    <Tabs value={statusFilter} onValueChange={setStatusFilter}>
                      <TabsList>
                        <TabsTrigger value='ALL'>All ({summary?.total_cases ?? cases.length})</TabsTrigger>
                        <TabsTrigger value='READY_FOR_REVIEW'>
                          Ready ({summary?.status_counts?.READY_FOR_REVIEW ?? 0})
                        </TabsTrigger>
                        <TabsTrigger value='APPROVED'>
                          Approved ({summary?.status_counts?.APPROVED ?? 0})
                        </TabsTrigger>
                        <TabsTrigger value='CHANGES_REQUESTED'>
                          Changes ({summary?.status_counts?.CHANGES_REQUESTED ?? 0})
                        </TabsTrigger>
                      </TabsList>
                    </Tabs>
                  </div>
                  <div className='flex flex-wrap items-center gap-2'>
                    <div className='relative flex-1 min-w-[180px]'>
                      <SearchIcon className='absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground' />
                      <Input
                        className='h-8 pl-8 text-xs'
                        placeholder='Search case code or purpose...'
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                      />
                    </div>
                    <Select value={categoryFilter} onValueChange={setCategoryFilter}>
                      <SelectTrigger className='h-8 w-36 text-xs'>
                        <SelectValue placeholder='Category' />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value='ALL'>All Categories</SelectItem>
                        <SelectItem value='GENERAL'>GENERAL</SelectItem>
                        <SelectItem value='TRAVEL'>TRAVEL</SelectItem>
                        <SelectItem value='MEALS'>MEALS</SelectItem>
                        <SelectItem value='OFFICE'>OFFICE</SelectItem>
                        <SelectItem value='SOFTWARE'>SOFTWARE</SelectItem>
                      </SelectContent>
                    </Select>
                    <Select value={tierFilter} onValueChange={setTierFilter}>
                      <SelectTrigger className='h-8 w-28 text-xs'>
                        <SelectValue placeholder='Tier' />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value='ALL'>All Tiers</SelectItem>
                        <SelectItem value='1'>Tier 1</SelectItem>
                        <SelectItem value='2'>Tier 2</SelectItem>
                      </SelectContent>
                    </Select>
                    <Button
                      variant='ghost'
                      size='sm'
                      className='h-8 text-xs'
                      onClick={() => setCompactRows((v) => !v)}
                    >
                      {compactRows ? 'Comfortable' : 'Compact'}
                    </Button>
                  </div>
                  <div className='text-[11px] text-muted-foreground'>
                    Keyboard: <kbd className='rounded border px-1'>J</kbd>/
                    <kbd className='rounded border px-1'>K</kbd> navigate ·{' '}
                    <kbd className='rounded border px-1'>Enter</kbd> inspect ·{' '}
                    <kbd className='rounded border px-1'>A</kbd> quick-approve ·{' '}
                    <kbd className='rounded border px-1'>⌘K</kbd> commands
                  </div>
                </CardHeader>
                <CardContent>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead className='w-8' />
                        <TableHead>Expense &amp; Case Code</TableHead>
                        <TableHead>Category</TableHead>
                        <TableHead>Tier</TableHead>
                        <TableHead>Status</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {filteredCases.length === 0 ? (
                        <TableRow>
                          <TableCell colSpan={6} className='text-center text-muted-foreground'>
                            No cases matching filter.
                          </TableCell>
                        </TableRow>
                      ) : (
                        filteredCases.map((c, idx) => {
                          const selectable = c.processing_status === 'READY_FOR_REVIEW'
                          const isFocused = idx === focusedIdx
                          const pad = compactRows ? 'py-1.5' : ''
                          return (
                            <TableRow
                              key={c.expense_case_id}
                              className={`cursor-pointer ${isFocused ? 'bg-muted/70' : ''}`}
                              onMouseEnter={() => setFocusedIdx(idx)}
                              onClick={() => setSelectedCaseId(c.expense_case_id)}
                            >
                              <TableCell className={pad} onClick={(e) => e.stopPropagation()}>
                                <Checkbox
                                  disabled={!selectable}
                                  checked={selectedIds.includes(c.expense_case_id)}
                                  onCheckedChange={() => toggleSelect(c.expense_case_id)}
                                />
                              </TableCell>
                              <TableCell className={pad}>
                                <div className='flex items-center gap-2.5'>
                                  <span
                                    className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[11px] font-semibold ${
                                      isFocused
                                        ? 'bg-foreground text-background'
                                        : 'bg-muted text-foreground'
                                    }`}
                                  >
                                    {(c.purpose || c.category_code).slice(0, 2).toUpperCase()}
                                  </span>
                                  <div className='min-w-0'>
                                    <div className='truncate font-medium'>{c.purpose}</div>
                                    <div className='text-[11px] text-muted-foreground tabular-nums'>
                                      {c.case_code}
                                    </div>
                                  </div>
                                </div>
                              </TableCell>
                              <TableCell className={pad}>
                                <Badge variant='secondary'>{c.category_code}</Badge>
                              </TableCell>
                              <TableCell className={`tabular-nums ${pad}`}>
                                T{c.required_approval_tier}
                              </TableCell>
                              <TableCell className={pad}>
                                <Badge variant='outline'>{c.processing_status}</Badge>
                              </TableCell>
                            </TableRow>
                          )
                        })
                      )}
                    </TableBody>
                  </Table>
                  {nextCursor && (
                    <div className='mt-3 flex justify-center'>
                      <Button
                        variant='outline'
                        size='sm'
                        disabled={loadingMore}
                        onClick={() => void handleLoadMore()}
                      >
                        {loadingMore ? 'Loading...' : 'Load More Cases'}
                      </Button>
                    </div>
                  )}
                </CardContent>
              </Card>

              <div className='lg:col-span-4'>
                <InlineCaseInspector
                  caseId={filteredCases[focusedIdx]?.expense_case_id ?? null}
                  onOpenFullDrawer={(id) => setSelectedCaseId(id)}
                  onApproved={() => void loadData()}
                />
              </div>
            </div>
            )}
          </div>
        )}
      </Main>

      <ReviewCaseSheet
        caseId={selectedCaseId}
        onClose={() => setSelectedCaseId(null)}
        onUpdated={() => void loadData()}
      />
    </>
  )
}
