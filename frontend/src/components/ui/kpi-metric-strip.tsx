import { cn } from '@/lib/utils'

export interface MetricStripItem {
  label: string
  value: string
  subtext: string
  tone?: 'default' | 'success' | 'warn' | 'danger'
}

export function KpiMetricStrip({
  items,
  className,
}: {
  items: MetricStripItem[]
  className?: string
}) {
  return (
    <div
      className={cn(
        'grid grid-cols-1 divide-y rounded-[10px] border bg-card sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x',
        className
      )}
    >
      {items.map((item) => (
        <div key={item.label} className='flex flex-col justify-between px-5 py-4'>
          <span className='text-xs font-medium text-muted-foreground'>{item.label}</span>
          <span
            className={cn(
              'mt-1.5 text-[22px] font-semibold leading-tight tracking-tight tabular-nums',
              item.tone === 'danger' && 'text-destructive',
              item.tone === 'success' && 'text-emerald-700 dark:text-emerald-400',
              item.tone === 'warn' && 'text-amber-700 dark:text-amber-400'
            )}
          >
            {item.value}
          </span>
          <span className='mt-1 text-[11px] text-muted-foreground'>{item.subtext}</span>
        </div>
      ))}
    </div>
  )
}
