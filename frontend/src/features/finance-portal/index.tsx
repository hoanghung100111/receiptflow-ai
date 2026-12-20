import { useCallback, useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { toast } from 'sonner'
import {
  type ExpenseCaseSummary,
  type SpendSummaryDto,
  formatVnd,
  receiptFlowApi,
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
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load finance portal')
    }
  }, [hasAccess, statusFilter])

  useEffect(() => {
    void loadData()
  }, [token, loadData])

  const chartData = Object.entries(summary?.category_totals_vnd ?? {}).map(([name, val]) => ({
    name,
    amount: Number(val),
  }))

  return (
    <>
      <Header fixed>
        <Search />
        <div className='ms-auto flex items-center space-x-3'>
          <PortalSessionSwitcher />
          <ThemeSwitch />
        </div>
      </Header>

      <Main>
        <div className='mb-4 flex flex-wrap items-center justify-between gap-2'>
          <div>
            <h1 className='text-2xl font-semibold tracking-tight'>Finance &amp; Approval Portal</h1>
            <p className='text-sm text-muted-foreground'>
              Unified Approval Inbox, OCR grounding inspection, and category spend analytics.
            </p>
          </div>
          <Button variant='outline' size='sm' onClick={() => void loadData()} disabled={!hasAccess}>
            <RefreshCw className='mr-1.5 h-4 w-4' />
            Refresh
          </Button>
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
                <CardHeader className='flex flex-row flex-wrap items-center justify-between gap-2'>
                  <div>
                    <CardTitle>Unified Approval Inbox</CardTitle>
                    <CardDescription>
                      Click any case to open the Split-Screen OCR Grounding &amp; Review Drawer.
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
                </CardHeader>
                <CardContent>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Case Code</TableHead>
                        <TableHead>Purpose</TableHead>
                        <TableHead>Category</TableHead>
                        <TableHead>Tier</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Sync</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {cases.length === 0 ? (
                        <TableRow>
                          <TableCell colSpan={6} className='text-center text-muted-foreground'>
                            No cases matching filter.
                          </TableCell>
                        </TableRow>
                      ) : (
                        cases.map((c) => (
                          <TableRow
                            key={c.expense_case_id}
                            className='cursor-pointer'
                            onClick={() => setSelectedCaseId(c.expense_case_id)}
                          >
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
                            <TableCell>
                              <Badge variant='secondary'>{c.sync_status}</Badge>
                            </TableCell>
                          </TableRow>
                        ))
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
