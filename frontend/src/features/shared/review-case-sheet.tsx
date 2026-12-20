import { useEffect, useState } from 'react'
import { RotateCw, Upload, ZoomIn, ZoomOut } from 'lucide-react'
import { toast } from 'sonner'
import {
  type AuditEventDto,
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'

interface EvidenceBox {
  line_id?: string
  text?: string
  bbox?: { x_min: number; y_min: number; x_max: number; y_max: number }
}

interface ReviewCaseSheetProps {
  caseId: string | null
  onClose: () => void
  onUpdated: () => void
}

export function ReviewCaseSheet({ caseId, onClose, onUpdated }: ReviewCaseSheetProps) {
  const actor = useReceiptFlowSession((s) => s.actor)
  const [snap, setSnap] = useState<CaseSnapshot | null>(null)
  const [auditEvents, setAuditEvents] = useState<AuditEventDto[]>([])
  const [imageUrl, setImageUrl] = useState<string | null>(null)
  const [imgSize, setImgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 })
  const [zoom, setZoom] = useState(1)
  const [rotation, setRotation] = useState(0)
  const [activeField, setActiveField] = useState<string | null>(null)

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
      setAuditEvents([])
      return
    }
    let revokedUrl: string | null = null
    let cancelled = false
    setZoom(1)
    setRotation(0)
    setActiveField(null)

    async function load() {
      try {
        const [data, auditRes] = await Promise.all([
          receiptFlowApi.getCase(caseId!),
          receiptFlowApi.getCaseAudit(caseId!),
        ])
        if (cancelled) return
        setSnap(data)
        setAuditEvents(auditRes.items)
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
  const isOwner = actor?.user_id === snap?.case.submitter_user_id
  const latest = snap?.versions[snap.versions.length - 1]
  const run = latest ? snap?.extraction_runs?.[latest.submission_version_id] : undefined
  const dec = latest ? snap?.review_decisions?.[latest.submission_version_id] : undefined

  const evidenceMap = (run?.evidence_map ?? {}) as Record<string, EvidenceBox[]>
  const allBoxes: Array<{ field: string; box: EvidenceBox }> = Object.entries(evidenceMap).flatMap(
    ([field, items]) => (Array.isArray(items) ? items.map((box) => ({ field, box })) : [])
  )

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

  async function handleResubmit(file: File | null) {
    if (!snap || !file) return
    setSubmitting(true)
    try {
      await receiptFlowApi.resubmitVersion(snap.case.expense_case_id, file)
      toast.success('Uploaded replacement receipt (v+1) — queued for extraction')
      onUpdated()
      onClose()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Resubmit failed')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleWithdraw() {
    if (!snap) return
    setSubmitting(true)
    try {
      await receiptFlowApi.withdrawCase(snap.case.expense_case_id)
      toast.success('Expense case withdrawn')
      onUpdated()
      onClose()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Withdraw failed')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Sheet open={Boolean(caseId)} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className='w-full overflow-y-auto sm:max-w-5xl'>
        <SheetHeader className='border-b pb-4'>
          <div className='flex flex-wrap items-center justify-between gap-2 pr-8'>
            <div>
              <SheetTitle className='tabular-nums'>
                {snap ? `${snap.case.case_code} — ${snap.case.purpose}` : 'Loading case...'}
              </SheetTitle>
              <SheetDescription>
                {snap && latest
                  ? `v${latest.version_number} · ${snap.case.processing_status} · Sync: ${snap.case.sync_status}`
                  : 'Fetching receipt evidence and OCR extraction run'}
              </SheetDescription>
            </div>
            <div className='flex items-center gap-2'>
              {canReview && snap && (
                <Button variant='outline' size='sm' onClick={() => void handleClaim()}>
                  Claim Lock
                </Button>
              )}
              {isOwner &&
                snap &&
                ['SUBMITTED', 'READY_FOR_REVIEW', 'CHANGES_REQUESTED'].includes(
                  snap.case.processing_status
                ) && (
                  <Button
                    variant='outline'
                    size='sm'
                    disabled={submitting}
                    onClick={() => void handleWithdraw()}
                  >
                    Withdraw
                  </Button>
                )}
            </div>
          </div>
        </SheetHeader>

        {snap && (
          <div className='mt-5 grid grid-cols-1 gap-6 md:grid-cols-2'>
            {/* Left Pane: Interactive Receipt Viewer + SVG Bounding-Box Overlay */}
            <div className='space-y-3'>
              <div className='flex items-center justify-between'>
                <span className='text-xs font-medium text-muted-foreground'>
                  Hover/focus a field on the right to highlight OCR bounding box
                </span>
                <div className='flex items-center gap-1'>
                  <Button
                    variant='outline'
                    size='icon'
                    className='h-7 w-7'
                    onClick={() => setZoom((z) => Math.min(2.2, Number((z + 0.25).toFixed(2))))}
                  >
                    <ZoomIn className='h-3.5 w-3.5' />
                  </Button>
                  <Button
                    variant='outline'
                    size='icon'
                    className='h-7 w-7'
                    onClick={() => setZoom((z) => Math.max(0.75, Number((z - 0.25).toFixed(2))))}
                  >
                    <ZoomOut className='h-3.5 w-3.5' />
                  </Button>
                  <Button
                    variant='outline'
                    size='icon'
                    className='h-7 w-7'
                    onClick={() => setRotation((r) => (r + 90) % 360)}
                  >
                    <RotateCw className='h-3.5 w-3.5' />
                  </Button>
                </div>
              </div>

              <div className='relative max-h-[420px] overflow-auto rounded-md border bg-muted p-2'>
                {imageUrl ? (
                  <div
                    className='relative inline-block origin-top-left transition-transform'
                    style={{ transform: `scale(${zoom}) rotate(${rotation}deg)` }}
                  >
                    <img
                      src={imageUrl}
                      alt='Receipt preview'
                      className='block max-h-96 w-auto rounded'
                      onLoad={(e) => {
                        const img = e.currentTarget
                        setImgSize({ w: img.naturalWidth, h: img.naturalHeight })
                      }}
                    />
                    {imgSize.w > 0 && imgSize.h > 0 && allBoxes.length > 0 && (
                      <svg
                        viewBox={`0 0 ${imgSize.w} ${imgSize.h}`}
                        className='pointer-events-none absolute inset-0 h-full w-full'
                      >
                        {allBoxes.map(({ field, box }, idx) => {
                          if (!box.bbox) return null
                          const isActive = activeField === field
                          return (
                            <rect
                              key={`${field}-${idx}`}
                              x={box.bbox.x_min}
                              y={box.bbox.y_min}
                              width={Math.max(4, box.bbox.x_max - box.bbox.x_min)}
                              height={Math.max(4, box.bbox.y_max - box.bbox.y_min)}
                              fill={isActive ? 'rgba(228, 242, 34, 0.35)' : 'rgba(26, 25, 25, 0.08)'}
                              stroke={isActive ? '#e4f222' : '#1a1919'}
                              strokeWidth={isActive ? 4 : 1.5}
                            />
                          )
                        })}
                      </svg>
                    )}
                  </div>
                ) : (
                  <div className='flex h-52 items-center justify-center text-sm text-muted-foreground'>
                    Loading receipt media...
                  </div>
                )}
              </div>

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
                {dec?.edited_fields?.length ? (
                  <Badge variant='outline'>Edited: {dec.edited_fields.join(', ')}</Badge>
                ) : null}
              </div>

              {snap.case.processing_status === 'CHANGES_REQUESTED' && (
                <div className='rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950'>
                  <div className='font-semibold'>Change Request from Finance:</div>
                  <div className='mt-1'>
                    {dec?.change_request_message || 'Please upload a clearer replacement receipt.'}
                  </div>
                  <Label
                    htmlFor='resubmit-file'
                    className='mt-2 inline-flex cursor-pointer items-center gap-1.5 rounded border bg-white px-2.5 py-1.5 font-semibold text-foreground hover:bg-muted'
                  >
                    <Upload className='h-3.5 w-3.5' />
                    Upload Replacement Receipt (v{snap.case.current_version_number + 1})
                  </Label>
                  <input
                    id='resubmit-file'
                    type='file'
                    className='hidden'
                    accept='image/*,.pdf,.xml'
                    onChange={(e) => void handleResubmit(e.target.files?.[0] ?? null)}
                  />
                </div>
              )}
            </div>

            {/* Right Pane: Review Form + Audit Trail Timeline */}
            <Tabs defaultValue='fields' className='w-full'>
              <TabsList className='mb-3 grid w-full grid-cols-2'>
                <TabsTrigger value='fields'>Review &amp; Fields</TabsTrigger>
                <TabsTrigger value='audit'>Audit Trail ({auditEvents.length})</TabsTrigger>
              </TabsList>

              <TabsContent value='fields' className='space-y-3'>
                <div
                  className='space-y-1.5'
                  onMouseEnter={() => setActiveField('seller')}
                  onMouseLeave={() => setActiveField(null)}
                >
                  <Label htmlFor='rf-seller'>Seller</Label>
                  <Input
                    id='rf-seller'
                    value={seller}
                    onFocus={() => setActiveField('seller')}
                    onChange={(e) => setSeller(e.target.value)}
                    disabled={!canReview}
                  />
                </div>
                <div
                  className='space-y-1.5'
                  onMouseEnter={() => setActiveField('seller_address')}
                  onMouseLeave={() => setActiveField(null)}
                >
                  <Label htmlFor='rf-address'>Seller Address</Label>
                  <Input
                    id='rf-address'
                    value={address}
                    onFocus={() => setActiveField('seller_address')}
                    onChange={(e) => setAddress(e.target.value)}
                    disabled={!canReview}
                  />
                </div>
                <div className='grid grid-cols-2 gap-3'>
                  <div
                    className='space-y-1.5'
                    onMouseEnter={() => setActiveField('timestamp')}
                    onMouseLeave={() => setActiveField(null)}
                  >
                    <Label htmlFor='rf-ts'>Timestamp (ISO)</Label>
                    <Input
                      id='rf-ts'
                      className='tabular-nums'
                      value={timestamp}
                      onFocus={() => setActiveField('timestamp')}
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
                <div
                  className='space-y-1.5'
                  onMouseEnter={() => setActiveField('total_cost')}
                  onMouseLeave={() => setActiveField(null)}
                >
                  <Label htmlFor='rf-total'>Total Cost</Label>
                  <Input
                    id='rf-total'
                    className='tabular-nums font-semibold'
                    value={totalCost}
                    onFocus={() => setActiveField('total_cost')}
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
                  <div className='flex flex-wrap gap-2 pt-2'>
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
              </TabsContent>

              <TabsContent value='audit' className='space-y-2.5'>
                {auditEvents.length === 0 ? (
                  <div className='rounded-md border p-4 text-sm text-muted-foreground'>
                    No audit events recorded yet.
                  </div>
                ) : (
                  auditEvents.map((ev) => (
                    <div key={ev.audit_event_id} className='rounded-md border bg-muted/30 p-3'>
                      <div className='flex items-center justify-between gap-2'>
                        <span className='text-xs font-semibold'>{ev.action_name}</span>
                        <Badge variant='secondary' className='text-[11px]'>
                          {ev.actor_role}
                        </Badge>
                      </div>
                      <div className='mt-1 tabular-nums text-[11px] text-muted-foreground'>
                        {ev.occurred_at.slice(0, 19).replace('T', ' ')} UTC
                      </div>
                      {Object.keys(ev.metadata || {}).length > 0 && (
                        <pre className='mt-1.5 overflow-auto text-[11px] text-muted-foreground'>
                          {JSON.stringify(ev.metadata)}
                        </pre>
                      )}
                    </div>
                  ))
                )}
              </TabsContent>
            </Tabs>
          </div>
        )}
      </SheetContent>
    </Sheet>
  )
}
