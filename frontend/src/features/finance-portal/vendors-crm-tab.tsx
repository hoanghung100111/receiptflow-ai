import { useMemo } from 'react'
import { Building2, CheckCircle2, ShieldAlert } from 'lucide-react'
import { type ExpenseCaseSummary } from '@/lib/receiptflow-api'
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

interface VendorGroupRow {
  key: string
  category: string
  totalCases: number
  approvedCount: number
  pendingCount: number
  tier2Count: number
  latestUpdate: string
}

export function VendorsCrmTab({
  cases,
  onFilterCategory,
}: {
  cases: ExpenseCaseSummary[]
  onFilterCategory: (category: string) => void
}) {
  const groups = useMemo<VendorGroupRow[]>(() => {
    const map = new Map<string, VendorGroupRow>()
    for (const c of cases) {
      const key = `${c.category_code}`
      const cur = map.get(key) ?? {
        key,
        category: c.category_code,
        totalCases: 0,
        approvedCount: 0,
        pendingCount: 0,
        tier2Count: 0,
        latestUpdate: c.updated_at,
      }
      cur.totalCases += 1
      if (c.processing_status === 'APPROVED') cur.approvedCount += 1
      if (c.processing_status === 'READY_FOR_REVIEW') cur.pendingCount += 1
      if (c.required_approval_tier >= 2) cur.tier2Count += 1
      if (c.updated_at > cur.latestUpdate) cur.latestUpdate = c.updated_at
      map.set(key, cur)
    }
    return Array.from(map.values()).sort((a, b) => b.totalCases - a.totalCases)
  }, [cases])

  return (
    <Card>
      <CardHeader className='flex flex-row items-center justify-between'>
        <div>
          <CardTitle className='flex items-center gap-2 text-base'>
            <Building2 className='h-4 w-4' />
            Vendors &amp; Spend Category CRM Directory ({groups.length})
          </CardTitle>
          <CardDescription>
            Auto-grouped from live ExpenseCases — click any row to drill into the Approval Inbox.
          </CardDescription>
        </div>
        <Badge variant='secondary'>{cases.length} Total Invoices</Badge>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Category / Cost Center</TableHead>
              <TableHead>Total Invoices</TableHead>
              <TableHead>Approved</TableHead>
              <TableHead>Pending Review</TableHead>
              <TableHead>Risk / Tier 2</TableHead>
              <TableHead>Last Activity</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {groups.length === 0 ? (
              <TableRow>
                <TableCell colSpan={6} className='text-center text-muted-foreground'>
                  No vendor or category activity recorded yet.
                </TableCell>
              </TableRow>
            ) : (
              groups.map((g) => (
                <TableRow
                  key={g.key}
                  className='cursor-pointer'
                  onClick={() => onFilterCategory(g.category)}
                >
                  <TableCell className='font-semibold'>{g.category}</TableCell>
                  <TableCell className='tabular-nums'>{g.totalCases}</TableCell>
                  <TableCell className='tabular-nums'>
                    <Badge variant='secondary' className='gap-1'>
                      <CheckCircle2 className='h-3 w-3 text-emerald-600' />
                      {g.approvedCount}
                    </Badge>
                  </TableCell>
                  <TableCell className='tabular-nums'>{g.pendingCount}</TableCell>
                  <TableCell>
                    {g.tier2Count > 0 ? (
                      <Badge variant='destructive' className='gap-1'>
                        <ShieldAlert className='h-3 w-3' />
                        {g.tier2Count} Tier 2
                      </Badge>
                    ) : (
                      <Badge variant='outline'>Standard</Badge>
                    )}
                  </TableCell>
                  <TableCell className='text-xs text-muted-foreground tabular-nums'>
                    {g.latestUpdate.slice(0, 10)}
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
