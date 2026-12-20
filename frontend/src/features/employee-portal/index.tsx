import { useCallback, useEffect, useMemo, useState } from 'react'
import { FileUp, FolderPlus, Radio, RefreshCw, Search as SearchIcon, UploadCloud } from 'lucide-react'
import { toast } from 'sonner'
import {
  type ExpenseCaseSummary,
  type ExpenseReportDto,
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
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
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
import { EmployeeKanbanBoard } from './employee-kanban-board'

function statusBadgeVariant(status: string): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (['APPROVED', 'SYNCED'].includes(status)) return 'default'
  if (['REJECTED', 'SYNC_FAILED', 'EXTRACTION_FAILED'].includes(status)) return 'destructive'
  if (['READY_FOR_REVIEW', 'CHANGES_REQUESTED', 'PENDING_SYNC'].includes(status)) return 'outline'
  return 'secondary'
}

function lifecycleStep(status: string): number {
  if (status === 'SUBMITTED') return 1
  if (status === 'EXTRACTING') return 2
  if (status === 'READY_FOR_REVIEW' || status === 'CHANGES_REQUESTED') return 3
  if (status === 'APPROVED') return 4
  return 1
}

export function EmployeePortal() {
  const token = useReceiptFlowSession((s) => s.token)
  const [cases, setCases] = useState<ExpenseCaseSummary[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const [reports, setReports] = useState<ExpenseReportDto[]>([])
  const [file, setFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const [purpose, setPurpose] = useState('')
  const [category, setCategory] = useState('GENERAL')
  const [reportId, setReportId] = useState('none')
  const [description, setDescription] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('ALL')
  const [viewMode, setViewMode] = useState<'table' | 'kanban'>('table')
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null)

  const loadData = useCallback(async () => {
    try {
      const [casesRes, reportsRes] = await Promise.all([
        receiptFlowApi.listCases(),
        receiptFlowApi.listReports(),
      ])
      setCases(casesRes.items)
      setNextCursor(casesRes.next_cursor)
      setReports(reportsRes.items)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load cases')
    }
  }, [])

  async function handleLoadMore() {
    if (!nextCursor) return
    setLoadingMore(true)
    try {
      const page = await receiptFlowApi.listCases('', nextCursor)
      setCases((prev) => [...prev, ...page.items])
      setNextCursor(page.next_cursor)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Load more failed')
    } finally {
      setLoadingMore(false)
    }
  }

  const liveConnected = useLivePortalEvents(loadData)

  useEffect(() => {
    void loadData()
  }, [token, loadData])

  useEffect(() => {
    if (!file || !file.type.startsWith('image/')) {
      setPreviewUrl(null)
      return
    }
    const url = URL.createObjectURL(file)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  const filteredCases = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return cases.filter((c) => {
      if (statusFilter !== 'ALL' && c.processing_status !== statusFilter) return false
      if (!q) return true
      return (
        c.case_code.toLowerCase().includes(q) ||
        c.purpose.toLowerCase().includes(q) ||
        c.category_code.toLowerCase().includes(q)
      )
    })
  }, [cases, searchQuery, statusFilter])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!file) {
      toast.error('Please drop or select a receipt image, PDF, or GDT XML file')
      return
    }
    setSubmitting(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('purpose', purpose)
      fd.append('category_code', category)
      fd.append('description', description)
      if (reportId !== 'none') fd.append('expense_report_id', reportId)
      const created = await receiptFlowApi.submitCase(fd)
      toast.success(`Submitted ${created.case.case_code} — queued for AI extraction`)
      setPurpose('')
      setDescription('')
      setFile(null)
      await loadData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleCreateReport() {
    const title = window.prompt('Expense Report title (e.g., Q4 Client Trip):')
    if (!title?.trim()) return
    try {
      const rep = await receiptFlowApi.createReport(title.trim())
      toast.success(`Created report ${rep.report_code}`)
      await loadData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to create report')
    }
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
            <h1 className='text-2xl font-semibold tracking-tight'>Employee Portal</h1>
            <p className='text-sm text-muted-foreground'>
              Drag &amp; drop receipts (JPEG, PNG, HEIC, PDF, GDT XML), track live AI progress, or
              resubmit requested changes.
            </p>
          </div>
          <div className='flex flex-wrap items-center gap-2'>
            <Button
              size='sm'
              className={viewMode === 'kanban' ? 'btn-ramp-charcoal' : ''}
              variant={viewMode === 'kanban' ? 'default' : 'outline'}
              onClick={() => setViewMode('kanban')}
            >
              Kanban Board
            </Button>
            <Button
              size='sm'
              className={viewMode === 'table' ? 'btn-ramp-charcoal' : ''}
              variant={viewMode === 'table' ? 'default' : 'outline'}
              onClick={() => setViewMode('table')}
            >
              Table View
            </Button>
            <Button variant='outline' size='sm' onClick={() => void handleCreateReport()}>
              <FolderPlus className='mr-1.5 h-4 w-4' />
              New Expense Report
            </Button>
            <Button variant='ghost' size='icon' className='h-8 w-8' onClick={() => void loadData()}>
              <RefreshCw className='h-4 w-4' />
            </Button>
          </div>
        </div>

        <div className='grid grid-cols-1 gap-6 lg:grid-cols-12'>
          <Card className='lg:col-span-5'>
            <CardHeader>
              <CardTitle>Submit Expense Receipt</CardTitle>
              <CardDescription>
                Fast-Path GDT XML &amp; QR parsed in &lt;20ms; photos routed to Cloud OCR/VLM.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleSubmit(e)} className='space-y-4'>
                <div
                  onDragOver={(e) => {
                    e.preventDefault()
                    setDragging(true)
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault()
                    setDragging(false)
                    const dropped = e.dataTransfer.files?.[0]
                    if (dropped) setFile(dropped)
                  }}
                  className={`rounded-md border-2 border-dashed p-4 text-center transition-colors ${
                    dragging ? 'border-foreground bg-muted' : 'border-border bg-muted/40'
                  }`}
                >
                  <UploadCloud className='mx-auto h-7 w-7 text-muted-foreground' />
                  <Label
                    htmlFor='emp-file'
                    className='mt-2 block cursor-pointer text-sm font-medium underline-offset-4 hover:underline'
                  >
                    {file ? file.name : 'Drop receipt here or click to browse'}
                  </Label>
                  <Input
                    id='emp-file'
                    type='file'
                    className='hidden'
                    accept='image/*,.pdf,.xml'
                    capture='environment'
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  />
                  {previewUrl && (
                    <img
                      src={previewUrl}
                      alt='Selected preview'
                      className='mx-auto mt-3 max-h-36 rounded border object-contain'
                    />
                  )}
                </div>

                <div className='space-y-1.5'>
                  <Label htmlFor='emp-purpose'>Business Purpose</Label>
                  <Input
                    id='emp-purpose'
                    value={purpose}
                    onChange={(e) => setPurpose(e.target.value)}
                    placeholder='VD: Tiếp khách đối tác Q4, Mua văn phòng phẩm...'
                    required
                  />
                </div>
                <div className='grid grid-cols-2 gap-3'>
                  <div className='space-y-1.5'>
                    <Label>Category</Label>
                    <Select value={category} onValueChange={setCategory}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value='GENERAL'>GENERAL</SelectItem>
                        <SelectItem value='TRAVEL'>TRAVEL</SelectItem>
                        <SelectItem value='MEALS'>MEALS</SelectItem>
                        <SelectItem value='OFFICE'>OFFICE</SelectItem>
                        <SelectItem value='SOFTWARE'>SOFTWARE</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className='space-y-1.5'>
                    <Label>Expense Report</Label>
                    <Select value={reportId} onValueChange={setReportId}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value='none'>Standalone Expense</SelectItem>
                        {reports.map((r) => (
                          <SelectItem key={r.expense_report_id} value={r.expense_report_id}>
                            {r.report_code} — {r.title}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                </div>
                <div className='space-y-1.5'>
                  <Label htmlFor='emp-desc'>Notes / Cost Center</Label>
                  <Input
                    id='emp-desc'
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder='Optional details for Finance Reviewer'
                  />
                </div>
                <Button type='submit' className='btn-ramp-primary w-full' disabled={submitting}>
                  <FileUp className='mr-2 h-4 w-4' />
                  {submitting ? 'Submitting...' : 'Submit Expense Case'}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className='lg:col-span-7'>
            <CardHeader className='space-y-3'>
              <div className='flex flex-wrap items-center justify-between gap-2'>
                <div>
                  <CardTitle>My Submitted Expense Cases ({filteredCases.length})</CardTitle>
                  <CardDescription>
                    Click any row to inspect OCR overlay, Audit Trail, Resubmit v2, or Withdraw.
                  </CardDescription>
                </div>
                <div className='relative w-56'>
                  <SearchIcon className='absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground' />
                  <Input
                    className='h-8 pl-8 text-xs'
                    placeholder='Search code or purpose...'
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                </div>
              </div>
              <Tabs value={statusFilter} onValueChange={setStatusFilter}>
                <TabsList>
                  <TabsTrigger value='ALL'>All</TabsTrigger>
                  <TabsTrigger value='READY_FOR_REVIEW'>In Review</TabsTrigger>
                  <TabsTrigger value='CHANGES_REQUESTED'>Changes</TabsTrigger>
                  <TabsTrigger value='APPROVED'>Approved</TabsTrigger>
                </TabsList>
              </Tabs>
            </CardHeader>
            <CardContent>
              {viewMode === 'kanban' ? (
                <EmployeeKanbanBoard
                  cases={filteredCases}
                  onSelectCase={(id) => setSelectedCaseId(id)}
                />
              ) : (
                <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Case Code</TableHead>
                    <TableHead>Purpose</TableHead>
                    <TableHead>Progress</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Sync</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredCases.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} className='text-center text-muted-foreground'>
                        No matching expense cases.
                      </TableCell>
                    </TableRow>
                  ) : (
                    filteredCases.map((c) => {
                      const step = lifecycleStep(c.processing_status)
                      return (
                        <TableRow
                          key={c.expense_case_id}
                          className='cursor-pointer'
                          onClick={() => setSelectedCaseId(c.expense_case_id)}
                        >
                          <TableCell className='tabular-nums font-medium'>{c.case_code}</TableCell>
                          <TableCell>
                            <div className='font-medium'>{c.purpose}</div>
                            <span className='text-xs text-muted-foreground'>{c.category_code}</span>
                          </TableCell>
                          <TableCell>
                            <div className='flex items-center gap-1'>
                              {[1, 2, 3, 4].map((n) => (
                                <span
                                  key={n}
                                  className={`h-1.5 w-4 rounded-full ${
                                    n <= step ? 'bg-foreground' : 'bg-border'
                                  }`}
                                />
                              ))}
                            </div>
                          </TableCell>
                          <TableCell>
                            <Badge variant={statusBadgeVariant(c.processing_status)}>
                              {c.processing_status}
                            </Badge>
                          </TableCell>
                          <TableCell>
                            <Badge variant={statusBadgeVariant(c.sync_status)}>
                              {c.sync_status}
                            </Badge>
                          </TableCell>
                        </TableRow>
                      )
                    })
                  )}
                </TableBody>
              </Table>
              )}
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
        </div>
      </Main>

      <ReviewCaseSheet
        caseId={selectedCaseId}
        onClose={() => setSelectedCaseId(null)}
        onUpdated={() => void loadData()}
      />
    </>
  )
}
