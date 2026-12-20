import { type ExpenseCaseSummary } from '@/lib/receiptflow-api'
import { Badge } from '@/components/ui/badge'

const COLUMNS = [
  {
    id: 'submitted',
    title: 'SUBMITTED / OCR',
    statuses: ['SUBMITTED', 'EXTRACTING'],
    badgeVariant: 'secondary' as const,
  },
  {
    id: 'changes',
    title: 'NEEDS CHANGES',
    statuses: ['CHANGES_REQUESTED', 'EXTRACTION_FAILED', 'REJECTED'],
    badgeVariant: 'destructive' as const,
  },
  {
    id: 'review',
    title: 'IN FINANCE REVIEW',
    statuses: ['READY_FOR_REVIEW'],
    badgeVariant: 'outline' as const,
  },
  {
    id: 'approved',
    title: 'APPROVED & SYNCED',
    statuses: ['APPROVED', 'SYNCED', 'PENDING_SYNC'],
    badgeVariant: 'default' as const,
  },
]

export function EmployeeKanbanBoard({
  cases,
  onSelectCase,
}: {
  cases: ExpenseCaseSummary[]
  onSelectCase: (caseId: string) => void
}) {
  return (
    <div className='grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4'>
      {COLUMNS.map((col) => {
        const items = cases.filter((c) => col.statuses.includes(c.processing_status))
        return (
          <div key={col.id} className='flex flex-col gap-2.5 rounded-[10px] bg-muted/60 p-3'>
            <div className='flex items-center justify-between px-1'>
              <span className='text-[11px] font-bold tracking-wide text-muted-foreground'>
                {col.title}
              </span>
              <Badge variant={col.badgeVariant} className='h-5 px-1.5 text-[10px] tabular-nums'>
                {items.length}
              </Badge>
            </div>
            <div className='space-y-2.5'>
              {items.length === 0 ? (
                <div className='rounded-lg border border-dashed bg-background/60 p-4 text-center text-xs text-muted-foreground'>
                  No cases in stage
                </div>
              ) : (
                items.map((c) => (
                  <button
                    key={c.expense_case_id}
                    type='button'
                    onClick={() => onSelectCase(c.expense_case_id)}
                    className='w-full rounded-lg border bg-card p-3 text-left shadow-2xs transition-colors hover:border-foreground/40'
                  >
                    <div className='flex items-center justify-between gap-2'>
                      <span className='truncate text-xs font-semibold'>{c.purpose}</span>
                      <Badge variant='secondary' className='shrink-0 text-[10px]'>
                        T{c.required_approval_tier}
                      </Badge>
                    </div>
                    <div className='mt-1 text-[11px] text-muted-foreground tabular-nums'>
                      {c.case_code} · {c.category_code}
                    </div>
                    <div className='mt-2 flex items-center justify-between'>
                      <Badge variant={col.badgeVariant} className='text-[10px]'>
                        {c.processing_status}
                      </Badge>
                      <span className='text-[10px] text-muted-foreground tabular-nums'>
                        v{c.current_version_number}
                      </span>
                    </div>
                  </button>
                ))
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}
