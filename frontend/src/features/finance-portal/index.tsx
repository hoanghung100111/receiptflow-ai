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

export function FinancePortal() {
  const token = useReceiptFlowSession((s) => s.token)
  const actor = useReceiptFlowSession((s) => s.actor)
  const [summary, setSummary] = useState<SpendSummaryDto | null>(null)
  const [cases, setCases] = useState<ExpenseCaseSummary[]>([])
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
            <h1 className='text-2xl font-semibold tracking-tight'>Finance &amp; Approval Portal</h1>
            <p className='text-sm text-muted-foreground'>
              Unified Approval Inbox with Bulk Approve, CSV Export, OCR Grounding, and Category
              Spend Analytics.
            </p>
          </div>
          <div className='flex items-center gap-2'>
            {selectedIds.length > 0 && (
              <Button
                size='sm'
                className='btn-ramp-primary'
                disabled={bulkApproving}
                onClick={() => void handleBulkApprove()}
              >
                <CheckCheck className='mr-1.5 h-4 w-4' />
                Approve Selected ({selectedIds.length})
              </Button>
            )}
            <Button
              variant='outline'
              size='sm'
              disabled={!hasAccess}
              onClick={() => void receiptFlowApi.downloadMisaCsv().catch((e: unknown) => toast.error(String(e)))}
            >
              <Download className='mr-1.5 h-4 w-4' />
              Export MISA CSV
            </Button>
            <Button
              variant='outline'
              size='sm'
              disabled={!hasAccess || filteredCases.length === 0}
              onClick={() => exportCasesToCsv(filteredCases)}
            >
              <Download className='mr-1.5 h-4 w-4' />
              Export CSV
            </Button>
            <Button variant='outline' size='sm' onClick={() => void loadData()} disabled={!hasAccess}>
              <RefreshCw className='mr-1.5 h-4 w-4' />
              Refresh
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
          <div className='space-y-6'>
            <div className='grid gap-4 sm:grid-cols-2 lg:grid-cols-4'>
              <Card>
                <CardHeader className='pb-2'>
                  <CardDescription>Approved Spend (VND)</CardDescription>
                  <CardTitle className='tabular-nums text-2xl'>
                    {formatVnd(summary?.total_approved_vnd)}
                  </CardTitle>
                </CardHeader>
                <CardContent className='text-xs text-muted-foreground'>
                  Queued or synced to ERP / Google Sheets
                </CardContent>
              </Card>
              <Card>
                <CardHeader className='pb-2'>
                  <CardDescription>Pending Review (VND)</CardDescription>
                  <CardTitle className='tabular-nums text-2xl'>
                    {formatVnd(summary?.total_pending_vnd)}
                  </CardTitle>
                </CardHeader>
                <CardContent className='text-xs text-muted-foreground'>
                  Awaiting Finance sign-off
                </CardContent>
              </Card>
              <Card>
                <CardHeader className='pb-2'>
                  <CardDescription>STP Auto-Approved</CardDescription>
                  <CardTitle className='tabular-nums text-2xl'>
                    {summary?.stp_auto_approved_count ?? 0}
                  </CardTitle>
                </CardHeader>
                <CardContent className='text-xs text-muted-foreground'>
                  Zero-touch policy compliant cases
                </CardContent>
              </Card>
              <Card>
                <CardHeader className='pb-2'>
                  <CardDescription>Human Correction Rate</CardDescription>
                  <CardTitle className='tabular-nums text-2xl'>
                    {Math.round((summary?.human_correction_rate ?? 0) * 100)}%
                  </CardTitle>
                </CardHeader>
                <CardContent className='text-xs text-muted-foreground'>
                  Feeds weekly Airflow MLOps Drift Gate
                </CardContent>
              </Card>
            </div>

            <div className='grid grid-cols-1 gap-6 lg:grid-cols-12'>
              <Card className='lg:col-span-8'>
                <CardHeader className='space-y-3'>
                  <div className='flex flex-row flex-wrap items-center justify-between gap-2'>
                    <div>
                      <CardTitle>Unified Approval Inbox ({filteredCases.length})</CardTitle>
                      <CardDescription>
                        Click any row for Split-Screen SVG OCR Grounding &amp; Audit Trail.
                      </CardDescription>
                    </div>
                    <Tabs value={statusFilter} onValueChange={setStatusFilter}>
                      <TabsList>
                        <TabsTrigger value='ALL'>All</TabsTrigger>
                        <TabsTrigger value='READY_FOR_REVIEW'>Ready</TabsTrigger>
                        <TabsTrigger value='APPROVED'>Approved</TabsTrigger>
                        <TabsTrigger value='CHANGES_REQUESTED'>Changes</TabsTrigger>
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
                  </div>
                </CardHeader>
                <CardContent>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead className='w-8' />
                        <TableHead>Case Code</TableHead>
                        <TableHead>Purpose</TableHead>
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
                        filteredCases.map((c) => {
                          const selectable = c.processing_status === 'READY_FOR_REVIEW'
                          return (
                            <TableRow
                              key={c.expense_case_id}
                              className='cursor-pointer'
                              onClick={() => setSelectedCaseId(c.expense_case_id)}
                            >
                              <TableCell onClick={(e) => e.stopPropagation()}>
                                <Checkbox
                                  disabled={!selectable}
                                  checked={selectedIds.includes(c.expense_case_id)}
                                  onCheckedChange={() => toggleSelect(c.expense_case_id)}
                                />
                              </TableCell>
                              <TableCell className='tabular-nums font-medium'>
                                {c.case_code}
                              </TableCell>
                              <TableCell>{c.purpose}</TableCell>
                              <TableCell>
                                <Badge variant='secondary'>{c.category_code}</Badge>
                              </TableCell>
                              <TableCell className='tabular-nums'>
                                T{c.required_approval_tier}
                              </TableCell>
                              <TableCell>
                                <Badge variant='outline'>{c.processing_status}</Badge>
                              </TableCell>
                            </TableRow>
                          )
                        })
                      )}
                    </TableBody>
                  </Table>
                </CardContent>
              </Card>

              <Card className='lg:col-span-4'>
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
                        <Bar dataKey='amount' fill='#1a1919' radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </CardContent>
              </Card>
            </div>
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
