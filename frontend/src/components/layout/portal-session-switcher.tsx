import { useEffect } from 'react'
import { toast } from 'sonner'
import { receiptFlowApi, useReceiptFlowSession } from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

export function PortalSessionSwitcher() {
  const token = useReceiptFlowSession((s) => s.token)
  const actor = useReceiptFlowSession((s) => s.actor)
  const setToken = useReceiptFlowSession((s) => s.setToken)
  const setActor = useReceiptFlowSession((s) => s.setActor)

  useEffect(() => {
    let cancelled = false
    async function syncMe() {
      try {
        const me = await receiptFlowApi.getMe()
        if (!cancelled) setActor(me)
      } catch (err) {
        if (!cancelled) {
          setActor(null)
          toast.error(err instanceof Error ? err.message : 'Session check failed')
        }
      }
    }
    void syncMe()
    return () => {
      cancelled = true
    }
  }, [token, setActor])

  return (
    <div className='flex items-center gap-2'>
      {actor && (
        <Badge variant='secondary' className='hidden font-medium sm:inline-flex'>
          {actor.role}
        </Badge>
      )}
      <Select value={token} onValueChange={setToken}>
        <SelectTrigger className='h-8 w-[205px] text-xs font-medium'>
          <SelectValue placeholder='Select role session' />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value='dev-admin-token'>Admin (All 3 Portals)</SelectItem>
          <SelectItem value='dev-reviewer-token'>Finance Reviewer (1 + 2)</SelectItem>
          <SelectItem value='dev-submitter-token'>Employee Submitter (1)</SelectItem>
        </SelectContent>
      </Select>
    </div>
  )
}
