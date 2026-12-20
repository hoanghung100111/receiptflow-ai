import { useCallback, useEffect, useState } from 'react'
import { FileUp, FolderPlus, RefreshCw } from 'lucide-react'
import { toast } from 'sonner'
import {
  type ExpenseCaseSummary,
  type ExpenseReportDto,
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
import { Header } from '@/components/layout/header'
import { Main } from '@/components/layout/main'
import { PortalSessionSwitcher } from '@/components/layout/portal-session-switcher'
import { Search } from '@/components/search'
import { ThemeSwitch } from '@/components/theme-switch'
import { ReviewCaseSheet } from '@/features/shared/review-case-sheet'

function statusBadgeVariant(status: string): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (['APPROVED', 'SYNCED'].includes(status)) return 'default'
  if (['REJECTED', 'SYNC_FAILED', 'EXTRACTION_FAILED'].includes(status)) return 'destructive'
  if (['READY_FOR_REVIEW', 'CHANGES_REQUESTED', 'PENDING_SYNC'].includes(status)) return 'outline'
  return 'secondary'
}

export function EmployeePortal() {
  const token = useReceiptFlowSession((s) => s.token)
  const [cases, setCases] = useState<ExpenseCaseSummary[]>([])
  const [reports, setReports] = useState<ExpenseReportDto[]>([])
  const [file, setFile] = useState<File | null>(null)
  const [purpose, setPurpose] = useState('')
  const [category, setCategory] = useState('GENERAL')
  const [reportId, setReportId] = useState('none')
  const [description, setDescription] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null)

  const loadData = useCallback(async () => {
    try {
      const [casesRes, reportsRes] = await Promise.all([
        receiptFlowApi.listCases(),
        receiptFlowApi.listReports(),
      ])
      setCases(casesRes.items)
      setReports(reportsRes.items)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load cases')
    }
  }, [])

  useEffect(() => {
    void loadData()
  }, [token, loadData])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!file) {
      toast.error('Please select a receipt image, PDF, or GDT XML file')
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
          <PortalSessionSwitcher />
          <ThemeSwitch />
        </div>
      </Header>

      <Main>
        <div className='mb-4 flex flex-wrap items-center justify-between gap-2'>
          <div>
            <h1 className='text-2xl font-semibold tracking-tight'>Employee Portal</h1>
            <p className='text-sm text-muted-foreground'>
              Submit receipts (JPEG, PNG, HEIC, PDF, GDT XML) and track reimbursement status.
            </p>
          </div>
          <div className='flex items-center gap-2'>
            <Button variant='outline' size='sm' onClick={() => void handleCreateReport()}>
              <FolderPlus className='mr-1.5 h-4 w-4' />
              New Expense Report
            </Button>
            <Button variant='outline' size='sm' onClick={() => void loadData()}>
              <RefreshCw className='mr-1.5 h-4 w-4' />
              Refresh
            </Button>
          </div>
        </div>

        <div className='grid grid-cols-1 gap-6 lg:grid-cols-12'>
          <Card className='lg:col-span-5'>
            <CardHeader>
              <CardTitle>Submit Expense Receipt</CardTitle>
              <CardDescription>
                Fast-Path GDT XML &amp; QR parsed deterministically in &lt;20ms; photos routed to
                Cloud OCR/VLM.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleSubmit(e)} className='space-y-4'>
                <div className='space-y-1.5'>
                  <Label htmlFor='emp-file'>Receipt File</Label>
                  <Input
                    id='emp-file'
                    type='file'
                    accept='image/*,.pdf,.xml'
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                    required
                  />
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
            <CardHeader>
              <CardTitle>My Submitted Expense Cases ({cases.length})</CardTitle>
              <CardDescription>Click any row to inspect receipt media and OCR output.</CardDescription>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Case Code</TableHead>
                    <TableHead>Purpose</TableHead>
                    <TableHead>Category</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Sync</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {cases.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} className='text-center text-muted-foreground'>
                        No expense cases submitted yet.
                      </TableCell>
                    </TableRow>
                  ) : (
                    cases.map((c) => (
                      <TableRow
                        key={c.expense_case_id}
                        className='cursor-pointer'
                        onClick={() => setSelectedCaseId(c.expense_case_id)}
                      >
                        <TableCell className='tabular-nums font-medium'>{c.case_code}</TableCell>
                        <TableCell>{c.purpose}</TableCell>
                        <TableCell>
                          <Badge variant='secondary'>{c.category_code}</Badge>
                        </TableCell>
                        <TableCell>
                          <Badge variant={statusBadgeVariant(c.processing_status)}>
                            {c.processing_status}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          <Badge variant={statusBadgeVariant(c.sync_status)}>{c.sync_status}</Badge>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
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
