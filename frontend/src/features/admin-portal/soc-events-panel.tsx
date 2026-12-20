import { useCallback, useEffect, useState } from 'react'
import { ShieldAlert } from 'lucide-react'
import { receiptFlowApi } from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'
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

interface SocEventRow {
  timestamp_utc: string
  event_type: string
  severity: string
  path: string
  source_ip: string
  detail: string
}

export function SocEventsPanel() {
  const [events, setEvents] = useState<SocEventRow[]>([])

  const loadEvents = useCallback(async () => {
    try {
      const res = await receiptFlowApi.listSocEvents()
      setEvents(res.items)
    } catch {
      // non-admin or unavailable
    }
  }, [])

  useEffect(() => {
    void loadEvents()
  }, [loadEvents])

  return (
    <Card>
      <CardHeader className='flex flex-row items-center justify-between'>
        <div>
          <CardTitle className='flex items-center gap-1.5'>
            <ShieldAlert className='h-4 w-4' />
            Live SOC Security Event Feed ({events.length})
          </CardTitle>
          <CardDescription>
            OWASP A09:2025 SIEM audit ring — redacted 401/403/429/500 security anomalies
          </CardDescription>
        </div>
        <Badge variant='secondary'>SIEM Redacted</Badge>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Time (UTC)</TableHead>
              <TableHead>Event</TableHead>
              <TableHead>Severity</TableHead>
              <TableHead>Path</TableHead>
              <TableHead>Detail</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {events.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className='text-center text-muted-foreground'>
                  No security anomalies recorded in current process window.
                </TableCell>
              </TableRow>
            ) : (
              events.slice(0, 12).map((ev, idx) => (
                <TableRow key={`${ev.timestamp_utc}-${idx}`}>
                  <TableCell className='tabular-nums text-xs text-muted-foreground'>
                    {ev.timestamp_utc.slice(11, 19)}
                  </TableCell>
                  <TableCell className='font-medium'>{ev.event_type}</TableCell>
                  <TableCell>
                    <Badge
                      variant={
                        ev.severity === 'CRITICAL' || ev.severity === 'HIGH'
                          ? 'destructive'
                          : 'outline'
                      }
                    >
                      {ev.severity}
                    </Badge>
                  </TableCell>
                  <TableCell className='text-xs tabular-nums'>{ev.path}</TableCell>
                  <TableCell className='max-w-[260px] truncate text-xs text-muted-foreground'>
                    {ev.detail}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}
