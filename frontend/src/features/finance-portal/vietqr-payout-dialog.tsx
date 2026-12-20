import { useState } from 'react'
import { CheckCircle2, Copy, QrCode, ShieldAlert, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import { receiptFlowApi } from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

export function VietQrPayoutDialog() {
  const [bankBin, setBankBin] = useState('970436')
  const [accountNumber, setAccountNumber] = useState('')
  const [amountVnd, setAmountVnd] = useState('250000')
  const [reference, setReference] = useState('EXP-PAYOUT')
  const [emvPayload, setEmvPayload] = useState('')
  const [loadingQr, setLoadingQr] = useState(false)

  const [taxId, setTaxId] = useState('')
  const [mstResult, setMstResult] = useState<{
    tax_id: string
    is_valid: boolean
    is_branch: boolean
    reason: string
  } | null>(null)

  async function handleMintQr(e: React.FormEvent) {
    e.preventDefault()
    setLoadingQr(true)
    try {
      const res = await receiptFlowApi.generateVietQr({
        bank_bin: bankBin.trim(),
        account_number: accountNumber.trim(),
        amount_vnd: amountVnd.trim(),
        reference: reference.trim(),
      })
      setEmvPayload(res.emv_qr_payload)
      toast.success('Generated Napas 247 EMVCo VietQR payload')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'VietQR generation failed')
    } finally {
      setLoadingQr(false)
    }
  }

  async function handleVerifyMst(e: React.FormEvent) {
    e.preventDefault()
    if (!taxId.trim()) return
    try {
      const res = await receiptFlowApi.validateMst(taxId.trim())
      setMstResult(res)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'MST validation failed')
    }
  }

  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant='outline' size='sm'>
          <QrCode className='mr-1.5 h-4 w-4' />
          VietQR &amp; MST
        </Button>
      </DialogTrigger>
      <DialogContent className='sm:max-w-lg'>
        <DialogHeader>
          <DialogTitle>Vietnam Payout &amp; Tax Verification</DialogTitle>
          <DialogDescription>
            Generate Napas 247 EMVCo VietQR transfer payloads or validate GDT modulo-11 Tax IDs.
          </DialogDescription>
        </DialogHeader>
        <Tabs defaultValue='vietqr'>
          <TabsList className='mb-3 grid w-full grid-cols-2'>
            <TabsTrigger value='vietqr'>VietQR Payout</TabsTrigger>
            <TabsTrigger value='mst'>Verify MST (Tax ID)</TabsTrigger>
          </TabsList>

          <TabsContent value='vietqr' className='space-y-3'>
            <form onSubmit={handleMintQr} className='space-y-3'>
              <div className='grid grid-cols-2 gap-3'>
                <div className='space-y-1'>
                  <Label className='text-xs'>Napas Bank BIN (6 digits)</Label>
                  <Input
                    value={bankBin}
                    onChange={(e) => setBankBin(e.target.value)}
                    placeholder='970436 (VCB)'
                    required
                  />
                </div>
                <div className='space-y-1'>
                  <Label className='text-xs'>Account Number</Label>
                  <Input
                    value={accountNumber}
                    onChange={(e) => setAccountNumber(e.target.value)}
                    placeholder='0011001234567'
                    required
                  />
                </div>
              </div>
              <div className='grid grid-cols-2 gap-3'>
                <div className='space-y-1'>
                  <Label className='text-xs'>Amount (VND)</Label>
                  <Input
                    type='number'
                    value={amountVnd}
                    onChange={(e) => setAmountVnd(e.target.value)}
                    required
                  />
                </div>
                <div className='space-y-1'>
                  <Label className='text-xs'>Payment Reference</Label>
                  <Input
                    value={reference}
                    onChange={(e) => setReference(e.target.value)}
                    required
                  />
                </div>
              </div>
              <Button type='submit' size='sm' className='btn-ramp-primary w-full' disabled={loadingQr}>
                {loadingQr ? 'Generating...' : 'Generate EMVCo VietQR Payload'}
              </Button>
            </form>
            {emvPayload && (
              <div className='rounded-md border bg-muted/40 p-3 text-xs'>
                <div className='mb-1 flex items-center justify-between'>
                  <span className='font-semibold'>EMVCo CRC16 Payload</span>
                  <Button
                    type='button'
                    size='sm'
                    variant='ghost'
                    className='h-6 px-2 text-xs'
                    onClick={() => {
                      void navigator.clipboard.writeText(emvPayload)
                      toast.success('Copied VietQR payload')
                    }}
                  >
                    <Copy className='mr-1 h-3 w-3' />
                    Copy
                  </Button>
                </div>
                <code className='block break-all text-[11px] text-muted-foreground'>
                  {emvPayload}
                </code>
              </div>
            )}
          </TabsContent>

          <TabsContent value='mst' className='space-y-3'>
            <form onSubmit={handleVerifyMst} className='flex gap-2'>
              <Input
                placeholder='Enter 10 or 13-digit MST (e.g. 0100112437)'
                value={taxId}
                onChange={(e) => setTaxId(e.target.value)}
                required
              />
              <Button type='submit' size='sm' className='btn-ramp-primary'>
                Verify
              </Button>
            </form>
            {mstResult && (
              <div className='flex items-center justify-between rounded-md border p-3 text-sm'>
                <div className='flex items-center gap-2'>
                  {mstResult.is_valid ? (
                    <ShieldCheck className='h-4 w-4 text-emerald-600' />
                  ) : (
                    <ShieldAlert className='h-4 w-4 text-destructive' />
                  )}
                  <div>
                    <div className='font-medium tabular-nums'>{mstResult.tax_id}</div>
                    <div className='text-xs text-muted-foreground'>{mstResult.reason}</div>
                  </div>
                </div>
                <Badge variant={mstResult.is_valid ? 'secondary' : 'destructive'}>
                  {mstResult.is_valid ? (
                    <span className='flex items-center gap-1'>
                      <CheckCircle2 className='h-3 w-3' />
                      {mstResult.is_branch ? 'Valid Branch' : 'Valid GDT'}
                    </span>
                  ) : (
                    'Invalid Checksum'
                  )}
                </Badge>
              </div>
            )}
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  )
}
