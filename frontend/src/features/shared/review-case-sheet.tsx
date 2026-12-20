import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  type CaseSnapshot,
  receiptFlowApi,
  useReceiptFlowSession,
} from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Textarea } from '@/components/ui/textarea'

interface ReviewCaseSheetProps {
  caseId: string | null
  onClose: () => void
  onUpdated: () => void
}

export function ReviewCaseSheet({ caseId, onClose, onUpdated }: ReviewCaseSheetProps) {
  const actor = useReceiptFlowSession((s) => s.actor)
  const [snap, setSnap] = useState<CaseSnapshot | null>(null)
  const [imageUrl, setImageUrl] = useState<string | null>(null)
  const [seller, setSeller] = useState('')
  const [address, setAddress] = useState('')
  const [timestamp, setTimestamp] = useState('')
  const [totalCost, setTotalCost] = useState('')
  const [currency, setCurrency] = useState('VND')
  const [note, setNote] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!caseId) {
      setSnap(null)
      return
    }
    let revokedUrl: string | null = null
    let cancelled = false

    async function load() {
      try {
        const data = await receiptFlowApi.getCase(caseId!)
        if (cancelled) return
        setSnap(data)
        const latest = data.versions[data.versions.length - 1]
        const run = data.extraction_runs?.[latest.submission_version_id]
        const dec = data.review_decisions?.[latest.submission_version_id]
        setSeller(dec?.final_seller ?? run?.seller_normalized ?? '')
        setAddress(dec?.final_seller_address ?? run?.seller_address_normalized ?? '')
        setTimestamp(dec?.final_timestamp ?? run?.timestamp_normalized ?? '')
        setTotalCost(dec?.final_total_cost ?? run?.total_cost_normalized ?? '')
        setCurrency(dec?.final_currency ?? run?.currency ?? 'VND')
        setNote(dec?.change_request_message ?? '')
        const url = await receiptFlowApi.fetchImageBlobUrl(caseId!, latest.version_number)
        if (cancelled) {
          URL.revokeObjectURL(url)
        } else {
          revokedUrl = url
          setImageUrl(url)
        }
      } catch (err) {
        toast.error(err instanceof Error ? err.message : 'Failed to load case')
      }
    }
    void load()
    return () => {
      cancelled = true
      if (revokedUrl) URL.revokeObjectURL(revokedUrl)
    }
  }, [caseId])

  const canReview = actor?.role === 'REVIEWER' || actor?.role === 'ADMIN'
  const latest = snap?.versions[snap.versions.length - 1]
  const run = latest ? snap?.extraction_runs?.[latest.submission_version_id] : undefined

  async function handleClaim() {
    if (!snap) return
    try {
      await receiptFlowApi.claimCase(snap.case.expense_case_id)
      toast.success('Soft-lock claim acquired')
      onUpdated()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Claim failed')
    }
  }

  async function handleDecision(decisionType: 'APPROVE' | 'REQUEST_CHANGES' | 'REJECT') {
    if (!snap || !latest) return
    setSubmitting(true)
    try {
      await receiptFlowApi.submitReview(snap.case.expense_case_id, {
        submission_version_id: latest.submission_version_id,
        decision_type: decisionType,
        seller: seller || null,
        seller_address: address || null,
        timestamp: timestamp || null,
        total_cost: totalCost || null,
        currency: currency || 'VND',
        change_request_message: note || null,
      })
      toast.success(`Decision ${decisionType} recorded`)
      onUpdated()
      onClose()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Review failed')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Sheet open={Boolean(caseId)} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className='w-full overflow-y-auto sm:max-w-4xl'>
        <SheetHeader className='border-b pb-4'>
          <div className='flex items-center justify-between gap-2 pr-8'>
            <div>
              <SheetTitle className='tabular-nums'>
                {snap ? `${snap.case.case_code} — ${snap.case.purpose}` : 'Loading case...'}
              </SheetTitle>
              <SheetDescription>
                {snap && latest
                  ? `v${latest.version_number} · Status: ${snap.case.processing_status} · Sync: ${snap.case.sync_status}`
                  : 'Fetching receipt evidence and OCR extraction run'}
              </SheetDescription>
            </div>
            {canReview && snap && (
              <Button variant='outline' size='sm' onClick={handleClaim}>
                Claim Lock
              </Button>
            )}
          </div>
        </SheetHeader>

        {snap && (
          <div className='mt-5 grid grid-cols-1 gap-6 md:grid-cols-2'>
            <div className='space-y-4'>
              {imageUrl ? (
                <img
                  src={imageUrl}
                  alt='Receipt preview'
                  className='max-h-80 w-full rounded-md border bg-muted object-contain'
                />
              ) : (
                <div className='flex h-52 items-center justify-center rounded-md border bg-muted text-sm text-muted-foreground'>
                  Loading receipt media...
                </div>
              )}

              <div className='flex flex-wrap gap-1.5'>
                {run?.risk_flags?.length ? (
                  run.risk_flags.map((flag) => (
                    <Badge key={flag} variant='destructive'>
                      {flag}
                    </Badge>
                  ))
                ) : (
                  <Badge variant='secondary'>No Risk Flags</Badge>
                )}
              </div>

              <div className='rounded-md border bg-muted/50 p-3'>
                <div className='mb-1 text-xs font-semibold text-muted-foreground'>
                  OCR Spatial Grounding Evidence
                </div>
                <pre className='max-h-56 overflow-auto text-xs'>
                  {run?.evidence_map
                    ? JSON.stringify(run.evidence_map, null, 2)
                    : 'Pending extraction run.'}
                </pre>
              </div>
            </div>

            <div className='space-y-3'>
              <div className='space-y-1.5'>
                <Label htmlFor='rf-seller'>Seller</Label>
                <Input
                  id='rf-seller'
                  value={seller}
                  onChange={(e) => setSeller(e.target.value)}
                  disabled={!canReview}
                />
              </div>
              <div className='space-y-1.5'>
                <Label htmlFor='rf-address'>Seller Address</Label>
                <Input
                  id='rf-address'
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  disabled={!canReview}
                />
              </div>
              <div className='grid grid-cols-2 gap-3'>
                <div className='space-y-1.5'>
                  <Label htmlFor='rf-ts'>Timestamp (ISO)</Label>
                  <Input
                    id='rf-ts'
                    className='tabular-nums'
                    value={timestamp}
                    onChange={(e) => setTimestamp(e.target.value)}
                    disabled={!canReview}
                  />
                </div>
                <div className='space-y-1.5'>
                  <Label htmlFor='rf-cur'>Currency</Label>
                  <Input
                    id='rf-cur'
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value)}
                    disabled={!canReview}
                  />
                </div>
              </div>
              <div className='space-y-1.5'>
                <Label htmlFor='rf-total'>Total Cost</Label>
                <Input
                  id='rf-total'
                  className='tabular-nums font-semibold'
                  value={totalCost}
                  onChange={(e) => setTotalCost(e.target.value)}
                  disabled={!canReview}
                />
              </div>
              <div className='space-y-1.5'>
                <Label htmlFor='rf-note'>Change Request / Rejection Note</Label>
                <Textarea
                  id='rf-note'
                  rows={2}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder='Required when requesting changes'
                  disabled={!canReview}
                />
              </div>

              {canReview && (
                <div className='flex flex-wrap gap-2 pt-3'>
                  <Button
                    className='btn-ramp-primary flex-1'
                    disabled={submitting}
                    onClick={() => void handleDecision('APPROVE')}
                  >
                    Approve &amp; Sync
                  </Button>
                  <Button
                    variant='outline'
                    disabled={submitting}
                    onClick={() => void handleDecision('REQUEST_CHANGES')}
                  >
                    Request Changes
                  </Button>
                  <Button
                    variant='destructive'
                    disabled={submitting}
                    onClick={() => void handleDecision('REJECT')}
                  >
                    Reject
                  </Button>
                </div>
              )}
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  )
}
