import { useEffect, useState } from 'react'
import { Check, Expand, FileText, ShieldAlert } from 'lucide-react'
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
  const [loading, setLoading] = useState(false)
  const [approving, setApproving] = useState(false)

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
      <Card className='sticky top-20'>
        <CardHeader>
          <CardTitle className='text-sm'>Split-View Inspector</CardTitle>
          <CardDescription>
            Select any row or press <kbd className='rounded border px-1'>J</kbd>/
            <kbd className='rounded border px-1'>K</kbd> to inspect receipt OCR &amp; ledger preview.
          </CardDescription>
        </CardHeader>
      </Card>
    )
  }

  const latestVer = snap?.versions[snap.versions.length - 1]
  const run = latestVer ? snap?.extraction_runs[latestVer.submission_version_id] : undefined
  const canApprove = snap?.case.processing_status === 'READY_FOR_REVIEW' && Boolean(latestVer)
  const amountVnd = run?.base_total_cost_vnd ?? run?.total_cost_normalized ?? '0'

  async function handleQuickApprove() {
    if (!snap || !latestVer) return
    setApproving(true)
    try {
      await receiptFlowApi.submitReview(snap.case.expense_case_id, {
        submission_version_id: latestVer.submission_version_id,
        decision_type: 'APPROVE',
      })
      toast.success(`Approved ${snap.case.case_code} & posted Zero-Sum Ledger`)
      onApproved()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Approve failed')
    } finally {
      setApproving(false)
    }
  }

  return (
    <Card className='sticky top-20'>
      <CardHeader className='flex flex-row items-start justify-between gap-2 pb-3'>
        <div className='min-w-0'>
          <CardTitle className='truncate text-sm tabular-nums'>
            {snap?.case.case_code ?? 'Loading...'}
          </CardTitle>
          <CardDescription className='truncate text-xs'>
            {snap?.case.purpose ?? 'Fetching snapshot...'}
          </CardDescription>
        </div>
        <Button
          size='sm'
          variant='ghost'
          className='h-7 shrink-0 px-2 text-xs'
          onClick={() => onOpenFullDrawer(caseId)}
        >
          <Expand className='mr-1 h-3.5 w-3.5' />
          Full OCR
        </Button>
      </CardHeader>

      <CardContent className='space-y-3.5 text-xs'>
        {loading ? (
          <div className='py-8 text-center text-muted-foreground'>Loading receipt preview...</div>
        ) : (
          <>
            <div className='flex h-44 items-center justify-center overflow-hidden rounded-lg border bg-muted/40'>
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
            </div>

            <div className='divide-y rounded-lg border bg-background'>
              <div className='flex items-center justify-between px-3 py-2'>
                <span className='text-muted-foreground'>Merchant</span>
                <span className='font-medium'>{run?.seller_normalized || '—'}</span>
              </div>
              <div className='flex items-center justify-between px-3 py-2'>
                <span className='text-muted-foreground'>Date</span>
                <span className='tabular-nums'>{run?.timestamp_normalized || '—'}</span>
              </div>
              <div className='flex items-center justify-between px-3 py-2'>
                <span className='text-muted-foreground'>Total (VND)</span>
                <span className='font-semibold tabular-nums'>{formatVnd(amountVnd)}</span>
              </div>
              <div className='flex items-center justify-between px-3 py-2'>
                <span className='text-muted-foreground'>Pipeline</span>
                <Badge variant='secondary' className='text-[10px]'>
                  {run?.pipeline_code ?? 'PENDING'}
                </Badge>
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

            <div className='rounded-md border bg-muted/30 p-2.5 text-[11px] tabular-nums'>
              <div className='mb-1 font-semibold text-foreground'>Zero-Sum Ledger Preview</div>
              <div className='flex justify-between'>
                <span>DR 6428 EXPENSE:{snap?.case.category_code ?? 'GENERAL'}</span>
                <span className='font-medium'>{formatVnd(amountVnd)}</span>
              </div>
              <div className='flex justify-between text-muted-foreground'>
                <span>CR 1121 BUDGET:OPERATING</span>
                <span>{formatVnd(amountVnd)}</span>
              </div>
            </div>

            <div className='flex gap-2'>
              <Button
                size='sm'
                className='btn-ramp-primary flex-1'
                disabled={!canApprove || approving}
                onClick={() => void handleQuickApprove()}
              >
                <Check className='mr-1.5 h-3.5 w-3.5' />
                {approving ? 'Approving...' : 'Approve & Sync [A]'}
              </Button>
              <Button
                size='sm'
                variant='outline'
                onClick={() => onOpenFullDrawer(caseId)}
              >
                Edit / Reject
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}
