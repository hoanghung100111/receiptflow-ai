import { useEffect, useState } from 'react'
import { Check, Expand, FileText, Flag, ShieldAlert, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import {
  type CaseSnapshot,
  formatVnd,
  receiptFlowApi,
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

export function InlineCaseInspector({
  caseId,
  onOpenFullDrawer,
  onApproved,
}: {
  caseId: string | null
  onOpenFullDrawer: (id: string) => void
  onApproved: () => void
}) {
  const [snap, setSnap] = useState<CaseSnapshot | null>(null)
  const [imgUrl, setImgUrl] = useState<string | null>(null)
  const [editSeller, setEditSeller] = useState('')
  const [editAmount, setEditAmount] = useState('')
  const [loading, setLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!caseId) {
      setSnap(null)
      setImgUrl(null)
      return
    }
    let cancelled = false
    let objectUrl: string | null = null
    async function load() {
      setLoading(true)
      try {
        const data = await receiptFlowApi.getCase(caseId!)
        if (cancelled) return
        setSnap(data)
        const latest = data.versions[data.versions.length - 1]
        const run = latest ? data.extraction_runs[latest.submission_version_id] : undefined
        setEditSeller(run?.seller_normalized ?? '')
        setEditAmount(run?.total_cost_normalized ?? '')
        if (latest && !latest.mime_type.includes('xml')) {
          try {
            objectUrl = await receiptFlowApi.fetchImageBlobUrl(caseId!, latest.version_number)
            if (!cancelled) setImgUrl(objectUrl)
          } catch {
            if (!cancelled) setImgUrl(null)
          }
        } else {
          setImgUrl(null)
        }
      } catch {
        if (!cancelled) setSnap(null)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void load()
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [caseId])

  if (!caseId) {
    return (
      <Card className='sticky top-20 shadow-xs'>
        <CardHeader>
          <CardTitle className='text-sm'>Split-View Inspector</CardTitle>
          <CardDescription>
            Select any row or press <kbd className='rf-keycap'>J</kbd>/
            <kbd className='rf-keycap'>K</kbd> to inspect receipt OCR, edit inline, and post ledger.
          </CardDescription>
        </CardHeader>
      </Card>
    )
  }

  const latestVer = snap?.versions[snap.versions.length - 1]
  const run = latestVer ? snap?.extraction_runs[latestVer.submission_version_id] : undefined
  const canDecide = snap?.case.processing_status === 'READY_FOR_REVIEW' && Boolean(latestVer)
  const displayAmount = editAmount || run?.base_total_cost_vnd || run?.total_cost_normalized || '0'

  async function handleApprove() {
    if (!snap || !latestVer) return
    setSubmitting(true)
    try {
      await receiptFlowApi.submitReview(snap.case.expense_case_id, {
        submission_version_id: latestVer.submission_version_id,
        decision_type: 'APPROVE',
        seller: editSeller.trim() || undefined,
        total_cost: editAmount.trim() || undefined,
      })
      toast.success(`Approved ${snap.case.case_code} & posted Zero-Sum Ledger`)
      onApproved()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Approve failed')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Card className='sticky top-20 shadow-xs'>
      <CardHeader className='flex flex-row items-start justify-between gap-2 pb-3'>
        <div className='min-w-0'>
          <CardTitle className='truncate text-sm font-semibold'>
            {editSeller || snap?.case.case_code || 'Loading...'}
          </CardTitle>
          <CardDescription className='truncate text-xs tabular-nums'>
            {snap?.case.case_code} · {snap?.case.purpose}
          </CardDescription>
        </div>
        <Button
          size='sm'
          variant='outline'
          className='h-7 shrink-0 px-2.5 text-xs shadow-2xs'
          onClick={() => onOpenFullDrawer(caseId)}
        >
          <Expand className='mr-1 h-3 w-3' />
          Full OCR
        </Button>
      </CardHeader>

      <CardContent className='space-y-3 text-xs'>
        {loading ? (
          <div className='py-8 text-center text-muted-foreground'>Loading receipt preview...</div>
        ) : (
          <>
            <div className='relative flex h-40 items-center justify-center overflow-hidden rounded-lg border bg-muted/40'>
              {imgUrl ? (
                <img
                  src={imgUrl}
                  alt={snap?.case.case_code ?? 'Receipt'}
                  className='h-full w-full object-contain'
                />
              ) : (
                <div className='flex flex-col items-center gap-1 text-muted-foreground'>
                  <FileText className='h-6 w-6' />
                  <span>{latestVer?.mime_type ?? 'No image preview'}</span>
                </div>
              )}
              <div className='absolute bottom-2 right-2 flex gap-1'>
                <Badge variant='secondary' className='gap-1 bg-background/90 text-[10px]'>
                  <ShieldCheck className='h-3 w-3 text-emerald-600' />
                  {run?.pipeline_code ?? 'PENDING'}
                </Badge>
              </div>
            </div>

            <div className='space-y-2'>
              <div className='rounded-lg border px-3 py-2'>
                <div className='mb-1 flex items-center justify-between text-[10px] font-medium text-muted-foreground'>
                  <span>MERCHANT (INLINE EDIT)</span>
                  <Badge variant='secondary' className='h-4 px-1.5 text-[10px]'>
                    OCR
                  </Badge>
                </div>
                <Input
                  value={editSeller}
                  disabled={!canDecide}
                  onChange={(e) => setEditSeller(e.target.value)}
                  className='h-7 border-0 p-0 text-xs font-semibold shadow-none focus-visible:ring-0'
                  placeholder='Merchant name'
                />
              </div>

              <div className='rounded-lg border px-3 py-2'>
                <div className='mb-1 flex items-center justify-between text-[10px] font-medium text-muted-foreground'>
                  <span>TOTAL AMOUNT ({run?.currency ?? 'VND'})</span>
                  <Badge variant='secondary' className='h-4 px-1.5 text-[10px]'>
                    {run?.timestamp_normalized || 'No date'}
                  </Badge>
                </div>
                <Input
                  value={editAmount}
                  disabled={!canDecide}
                  onChange={(e) => setEditAmount(e.target.value)}
                  className='h-7 border-0 p-0 text-sm font-semibold tabular-nums shadow-none focus-visible:ring-0'
                  placeholder='0'
                />
              </div>
            </div>

            {run && run.risk_flags.length > 0 && (
              <div className='flex flex-wrap items-center gap-1 rounded-md border border-destructive/30 bg-destructive/5 p-2'>
                <ShieldAlert className='h-3.5 w-3.5 text-destructive' />
                {run.risk_flags.map((flag) => (
                  <Badge key={flag} variant='destructive' className='text-[10px]'>
                    {flag}
                  </Badge>
                ))}
              </div>
            )}

            <div className='rounded-lg border bg-muted/30 p-2.5 text-[11px] tabular-nums'>
              <div className='mb-1 font-semibold text-foreground'>
                Automated Double-Entry Ledger (Zero-Sum)
              </div>
              <div className='flex justify-between'>
                <span>DR 6428 EXPENSE:{snap?.case.category_code ?? 'GENERAL'}</span>
                <span className='font-medium'>{formatVnd(displayAmount)}</span>
              </div>
              <div className='flex justify-between text-muted-foreground'>
                <span>CR 1121 BUDGET:OPERATING</span>
                <span>{formatVnd(displayAmount)}</span>
              </div>
            </div>

            <div className='flex gap-2 pt-1'>
              <Button
                size='sm'
                className='btn-ramp-primary flex-1 gap-1.5'
                disabled={!canDecide || submitting}
                onClick={() => void handleApprove()}
              >
                <Check className='h-3.5 w-3.5' />
                <span>{submitting ? 'Posting...' : 'Approve & Post Ledger'}</span>
                <span className='rf-keycap'>A</span>
              </Button>
              <Button
                size='sm'
                variant='outline'
                className='gap-1 shadow-2xs'
                onClick={() => onOpenFullDrawer(caseId)}
              >
                <Flag className='h-3.5 w-3.5' />
                <span>Flag</span>
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}
