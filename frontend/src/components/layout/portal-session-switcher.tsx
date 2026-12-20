import { useEffect, useState } from 'react'
import { KeyRound } from 'lucide-react'
import { toast } from 'sonner'
import { receiptFlowApi, useReceiptFlowSession } from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

const DEV_PRESETS = new Set(['dev-admin-token', 'dev-reviewer-token', 'dev-submitter-token'])

export function PortalSessionSwitcher() {
  const token = useReceiptFlowSession((s) => s.token)
  const actor = useReceiptFlowSession((s) => s.actor)
  const setToken = useReceiptFlowSession((s) => s.setToken)
  const setActor = useReceiptFlowSession((s) => s.setActor)
  const [customToken, setCustomToken] = useState('')
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!token) {
      setActor(null)
      return
    }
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

  const selectValue = DEV_PRESETS.has(token) ? token : 'custom'

  return (
    <div className='flex items-center gap-2'>
      {actor && (
        <Badge variant='secondary' className='hidden font-medium sm:inline-flex'>
          {actor.role}
        </Badge>
      )}
      <Select
        value={selectValue}
        onValueChange={(val) => {
          if (val === 'custom') setOpen(true)
          else setToken(val)
        }}
      >
        <SelectTrigger className='h-8 w-[195px] text-xs font-medium'>
          <SelectValue placeholder='Select session' />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value='dev-admin-token'>Admin (All 3 Portals)</SelectItem>
          <SelectItem value='dev-reviewer-token'>Finance Reviewer (1 + 2)</SelectItem>
          <SelectItem value='dev-submitter-token'>Employee Submitter (1)</SelectItem>
          <SelectItem value='custom'>Enterprise OIDC / JWT...</SelectItem>
        </SelectContent>
      </Select>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button variant='outline' size='icon' className='h-8 w-8' title='Set Enterprise JWT'>
            <KeyRound className='h-3.5 w-3.5' />
          </Button>
        </PopoverTrigger>
        <PopoverContent align='end' className='w-80 space-y-2'>
          <div className='text-xs font-semibold'>Enterprise OIDC / Bearer Token</div>
          <Input
            type='password'
            placeholder='Paste JWT or OIDC access token'
            value={customToken}
            onChange={(e) => setCustomToken(e.target.value)}
          />
          <div className='flex justify-end gap-2'>
            <Button
              size='sm'
              variant='ghost'
              onClick={() => {
                setToken('')
                setCustomToken('')
                setOpen(false)
              }}
            >
              Sign Out
            </Button>
            <Button
              size='sm'
              className='btn-ramp-primary'
              onClick={() => {
                if (!customToken.trim()) return
                setToken(customToken.trim())
                setCustomToken('')
                setOpen(false)
              }}
            >
              Apply Token
            </Button>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  )
}
