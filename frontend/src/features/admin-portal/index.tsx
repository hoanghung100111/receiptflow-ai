import { useCallback, useEffect, useMemo, useState } from 'react'
import { Database, Download, Play, Radio, RefreshCw, RotateCcw } from 'lucide-react'
import { toast } from 'sonner'
import {
  type AdminJobDto,
  type AdminOutboxDto,
  type AdminOverviewDto,
  type DbaHealthDto,
  formatVnd,
  receiptFlowApi,
  useLivePortalEvents,
  useReceiptFlowSession,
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
import { KpiMetricStrip } from '@/components/ui/kpi-metric-strip'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Header } from '@/components/layout/header'
import { Main } from '@/components/layout/main'
import { PortalSessionSwitcher } from '@/components/layout/portal-session-switcher'
import { Search } from '@/components/search'
import { ThemeSwitch } from '@/components/theme-switch'
import { MasterDataPanel } from './master-data-panel'
import { SocEventsPanel } from './soc-events-panel'

const DE_STAGES = [
  { title: '1. PostgreSQL 16 WAL', sub: 'PgBouncer Tx Pool + Direct LISTEN' },
  { title: '2. Debezium CDC', sub: 'pgoutput WAL (Zero Outbox Overlap)' },
  { title: '3. Redpanda / Kafka', sub: 'cdc.receiptflow.* topics' },
  { title: '4. PySpark + dbt', sub: 'EOD Bank Recon + Spend Marts' },
  { title: '5. Apache Airflow', sub: 'Recon + MLOps + DBA Maintenance' },
]

const SPARK_BARS = [24, 38, 30, 48, 56, 44, 62, 52, 42, 60, 68, 54, 48, 58, 50, 38]

export function AdminPortal() {
  const token = useReceiptFlowSession((s) => s.token)
  const actor = useReceiptFlowSession((s) => s.actor)
  const [overview, setOverview] = useState<AdminOverviewDto | null>(null)
  const [dbaHealth, setDbaHealth] = useState<DbaHealthDto | null>(null)
  const [jobs, setJobs] = useState<AdminJobDto[]>([])
  const [outbox, setOutbox] = useState<AdminOutboxDto[]>([])
  const [adminTab, setAdminTab] = useState<'control' | 'master' | 'dba' | 'soc'>('control')
  const [jobStatusFilter, setJobStatusFilter] = useState('ALL')
  const [selectedOutbox, setSelectedOutbox] = useState<AdminOutboxDto | null>(null)
  const [draining, setDraining] = useState(false)

  const hasAccess = actor?.role === 'ADMIN'

  const loadData = useCallback(async () => {
    if (!hasAccess) return
    try {
      const [ov, dba, jb, ob] = await Promise.all([
        receiptFlowApi.getAdminOverview(),
        receiptFlowApi.getDbaHealth(),
        receiptFlowApi.listAdminJobs(),
        receiptFlowApi.listAdminOutbox(),
      ])
      setOverview(ov)
      setDbaHealth(dba)
      setJobs(jb.items)
      setOutbox(ob.items)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load admin console')
    }
  }, [hasAccess])

  const liveConnected = useLivePortalEvents(loadData)

  useEffect(() => {
    void loadData()
  }, [token, loadData])

  const filteredJobs = useMemo(() => {
    if (jobStatusFilter === 'ALL') return jobs
    return jobs.filter((j) => j.job_status === jobStatusFilter)
  }, [jobs, jobStatusFilter])

  async function handleDrain() {
    setDraining(true)
    try {
      const res = await receiptFlowApi.drainWorkers()
      toast.success(
        `Workers drained (extracted=${String(res.extracted)}, outbox=${res.outbox_dispatched})`
      )
      await loadData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Drain failed')
    } finally {
      setDraining(false)
    }
  }

  async function handleRetryOutbox(outboxId: string) {
    try {
      await receiptFlowApi.retryOutboxEvent(outboxId)
      toast.success(`Requeued outbox event ${outboxId.slice(-8)} to PENDING`)
      await loadData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Retry failed')
    }
  }

  function handleExportDiagnostics() {
    const payload = JSON.stringify({ overview, dbaHealth, jobs, outbox }, null, 2)
    const blob = new Blob([payload], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'receiptflow_control_plane_snapshot.json'
    a.click()
    URL.revokeObjectURL(url)
  }

  const dlqCount = jobs.filter((j) => j.job_status === 'DEAD_LETTER').length

  return (
    <>
      <Header fixed>
        <Search />
        <div className='ms-auto flex items-center space-x-3'>
          <Badge variant={liveConnected ? 'secondary' : 'outline'} className='gap-1 text-xs'>
            <Radio className={`h-3 w-3 ${liveConnected ? 'text-emerald-600' : 'text-muted-foreground'}`} />
            {liveConnected ? 'Live SSE' : 'Polling'}
          </Badge>
          <PortalSessionSwitcher />
          <ThemeSwitch />
        </div>
      </Header>

      <Main>
        <div className='mb-4 flex flex-wrap items-center justify-between gap-2'>
          <div>
            <h1 className='text-2xl font-semibold tracking-tight'>
              System Control Plane, DBA &amp; SOC Center
            </h1>
            <p className='text-sm text-muted-foreground'>
              Production observability, AI circuit breakers, PostgreSQL 16 health, and OWASP 2025
              SIEM.
            </p>
          </div>
          <div className='flex items-center gap-2'>
            <Button
              variant='outline'
              size='sm'
              className='shadow-2xs'
              disabled={!hasAccess}
              onClick={handleExportDiagnostics}
            >
              <Download className='mr-1.5 h-3.5 w-3.5' />
              Export Audit JSON
            </Button>
            <Button
              size='sm'
              className='btn-ramp-primary'
              disabled={!hasAccess || draining}
              onClick={() => void handleDrain()}
            >
              <Play className='mr-1.5 h-3.5 w-3.5' />
              {draining ? 'Draining...' : 'Drain Workers Now'}
            </Button>
            <Button variant='ghost' size='icon' className='h-8 w-8' onClick={() => void loadData()} disabled={!hasAccess}>
              <RefreshCw className='h-4 w-4' />
            </Button>
          </div>
        </div>

        {!hasAccess ? (
          <Card>
            <CardHeader>
              <CardTitle>Admin Role Required (403)</CardTitle>
              <CardDescription>
                Switch session to Admin (All 3 Portals) to inspect System Control Plane, DBA Health,
                Master Data, and SOC Center.
              </CardDescription>
            </CardHeader>
          </Card>
        ) : (
          <div className='space-y-5'>
            <div className='flex flex-wrap items-center gap-6 border-b pb-2.5'>
              {(
                [
                  ['control', 'Control Plane & Queues', 'LIVE'],
                  ['master', 'Policy & Master Data', null],
                  ['dba', 'PostgreSQL 16 DBA & DE', dbaHealth?.backend ?? 'memory'],
                  ['soc', 'SOC & OWASP 2025', null],
                ] as const
              ).map(([id, label, badge]) => {
                const active = adminTab === id
                return (
                  <button
                    key={id}
                    type='button'
                    onClick={() => setAdminTab(id)}
                    className={`flex items-center gap-2 pb-1 text-xs font-medium transition-colors ${
                      active
                        ? 'border-b-2 border-foreground font-semibold text-foreground'
                        : 'text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    <span>{label}</span>
                    {badge && (
                      <Badge variant={active ? 'default' : 'secondary'} className='h-4 px-1.5 text-[10px]'>
                        {badge}
                      </Badge>
                    )}
                  </button>
                )
              })}
            </div>

            <KpiMetricStrip
              items={[
                {
                  label: 'SRE SLO Severity',
                  value: overview?.sre.severity ?? 'OK',
                  subtext: `Fault domain: ${overview?.sre.fault_domain ?? 'NONE'}`,
                  tone: overview?.sre.severity === 'PAGE' ? 'danger' : 'success',
                },
                {
                  label: 'Active AI Pipeline',
                  value: overview?.platform.active_pipeline ?? '—',
                  subtext: `Config SHA: ${overview?.platform.config_sha256 ?? '—'} · STP ${formatVnd(overview?.platform.auto_approve_limit_vnd)}`,
                },
                {
                  label: 'PostgreSQL 16 XID Age',
                  value: `${dbaHealth?.wraparound_pct ?? 0}%`,
                  subtext: `Backend: ${dbaHealth?.backend ?? 'memory'} · Storage: ${overview?.platform.storage_backend ?? 'local'}`,
                },
                {
                  label: 'Dead-Letter Queue (DLQ)',
                  value: `${dlqCount} Jobs`,
                  subtext: `${jobs.length} recent jobs · ${outbox.length} outbox events`,
                  tone: dlqCount > 0 ? 'danger' : 'default',
                },
              ]}
            />

            {adminTab === 'master' ? (
              <MasterDataPanel />
            ) : adminTab === 'soc' ? (
              <SocEventsPanel />
            ) : adminTab === 'dba' ? (
              <div className='space-y-5'>
                <Card>
                  <CardHeader className='flex flex-row items-center justify-between'>
                    <div>
                      <CardTitle className='flex items-center gap-1.5 text-base'>
                        <Database className='h-4 w-4' />
                        PostgreSQL 16 DBA Physical Health
                      </CardTitle>
                      <CardDescription>
                        Backed by v_dba_xid_wraparound_risk, v_dba_table_bloat_and_vacuum &amp;
                        v_dba_index_usage
                      </CardDescription>
                    </div>
                    <Badge variant='secondary'>{dbaHealth?.backend ?? 'memory'}</Badge>
                  </CardHeader>
                  <CardContent className='grid grid-cols-1 gap-3 md:grid-cols-3 text-sm tabular-nums'>
                    <div className='rounded-lg border bg-muted/30 p-3'>
                      <div className='text-xs text-muted-foreground'>XID Age</div>
                      <div className='mt-1 text-lg font-semibold'>
                        {(dbaHealth?.xid_age ?? 0).toLocaleString()}
                      </div>
                    </div>
                    <div className='rounded-lg border bg-muted/30 p-3'>
                      <div className='text-xs text-muted-foreground'>Monitored Tables</div>
                      <div className='mt-1 text-lg font-semibold'>{dbaHealth?.tables.length ?? 0}</div>
                    </div>
                    <div className='rounded-lg border bg-muted/30 p-3'>
                      <div className='text-xs text-muted-foreground'>Monitored Indexes</div>
                      <div className='mt-1 text-lg font-semibold'>{dbaHealth?.indexes.length ?? 0}</div>
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle className='text-base'>
                      Data Engineering Backbone (Zero-Overlap Ownership)
                    </CardTitle>
                    <CardDescription>
                      Debezium streams immutable domain + ledger WAL; Outbox Worker owns Google
                      Sheets/n8n sync
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <div className='grid grid-cols-1 gap-3 md:grid-cols-5'>
                      {DE_STAGES.map((stage) => (
                        <div key={stage.title} className='rounded-lg border bg-muted/40 p-3'>
                          <div className='text-xs font-semibold'>{stage.title}</div>
                          <div className='mt-1 text-[11px] text-muted-foreground'>{stage.sub}</div>
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              </div>
            ) : (
              <div className='space-y-5'>
                <Card>
                  <CardHeader className='flex flex-row items-center justify-between pb-3'>
                    <div>
                      <CardTitle className='text-base'>
                        AI Pipelines, Circuit Breakers &amp; Throughput
                      </CardTitle>
                      <CardDescription>
                        Deterministic GDT XML fast-path + Cloud AI circuit breaker health
                      </CardDescription>
                    </div>
                    <Badge variant='secondary'>
                      Prompts SHA: {overview?.platform.prompts_sha256 ?? '—'}
                    </Badge>
                  </CardHeader>
                  <CardContent className='space-y-3'>
                    <div className='grid grid-cols-2 gap-3 md:grid-cols-4'>
                      {[
                        ['GDT XML Fast-Path', 'ACTIVE', 'Deterministic 0ms'],
                        ['Cloud VLM / LLM', 'CLOSED', overview?.platform.active_pipeline ?? 'vlm'],
                        ['Storage Adapter', 'HEALTHY', overview?.platform.storage_backend ?? 'local'],
                        ['Rate Limiter', 'ENFORCED', 'PG UNLOGGED / Memory'],
                      ].map(([name, state, sub]) => (
                        <div key={name} className='rounded-lg border bg-muted/30 p-3'>
                          <div className='text-xs font-semibold'>{name}</div>
                          <Badge variant='secondary' className='mt-1 text-[10px]'>
                            {state}
                          </Badge>
                          <div className='mt-1 text-[11px] text-muted-foreground'>{sub}</div>
                        </div>
                      ))}
                    </div>
                    <div className='flex h-12 items-end gap-1 rounded-md bg-muted/40 px-2 py-1.5'>
                      {SPARK_BARS.map((h, i) => (
                        <div
                          key={i}
                          className={`flex-1 rounded-xs ${i === 10 ? 'bg-foreground' : 'bg-muted-foreground/35'}`}
                          style={{ height: `${h}%` }}
                        />
                      ))}
                    </div>
                  </CardContent>
                </Card>

                <div className='grid grid-cols-1 gap-5 lg:grid-cols-2'>
                  <Card>
                    <CardHeader className='flex flex-row flex-wrap items-center justify-between gap-2'>
                      <div>
                        <CardTitle className='text-base'>
                          Extraction Job Queue ({filteredJobs.length})
                        </CardTitle>
                        <CardDescription>Lease epoch fencing &amp; DLQ inspection</CardDescription>
                      </div>
                      <Tabs value={jobStatusFilter} onValueChange={setJobStatusFilter}>
                        <TabsList>
                          <TabsTrigger value='ALL'>All</TabsTrigger>
                          <TabsTrigger value='PENDING'>Pending</TabsTrigger>
                          <TabsTrigger value='SUCCEEDED'>Done</TabsTrigger>
                          <TabsTrigger value='DEAD_LETTER'>DLQ</TabsTrigger>
                        </TabsList>
                      </Tabs>
                    </CardHeader>
                    <CardContent>
                      <Table>
                        <TableHeader>
                          <TableRow>
                            <TableHead>Job ID</TableHead>
                            <TableHead>Status</TableHead>
                            <TableHead>Attempts</TableHead>
                            <TableHead>Epoch</TableHead>
                          </TableRow>
                        </TableHeader>
                        <TableBody>
                          {filteredJobs.length === 0 ? (
                            <TableRow>
                              <TableCell colSpan={4} className='text-center text-muted-foreground'>
                                No extraction jobs matching filter.
                              </TableCell>
                            </TableRow>
                          ) : (
                            filteredJobs.map((j) => (
                              <TableRow key={j.job_id}>
                                <TableCell className='tabular-nums'>{j.job_id.slice(-10)}</TableCell>
                                <TableCell>
                                  <Badge variant={j.job_status === 'DEAD_LETTER' ? 'destructive' : 'outline'}>
                                    {j.job_status}
                                  </Badge>
                                </TableCell>
                                <TableCell className='tabular-nums'>
                                  {j.attempt_count}/{j.max_attempts}
                                </TableCell>
                                <TableCell className='tabular-nums'>e{j.lease_epoch}</TableCell>
                              </TableRow>
                            ))
                          )}
                        </TableBody>
                      </Table>
                    </CardContent>
                  </Card>

                  <Card>
                    <CardHeader>
                      <CardTitle className='text-base'>
                        Transactional Outbox ({outbox.length})
                      </CardTitle>
                      <CardDescription>
                        Click any row to inspect payload; retry FAILED events in 1 click
                      </CardDescription>
                    </CardHeader>
                    <CardContent className='space-y-3'>
                      <Table>
                        <TableHeader>
                          <TableRow>
                            <TableHead>Event Type</TableHead>
                            <TableHead>Status</TableHead>
                            <TableHead>Attempts</TableHead>
                            <TableHead className='text-right'>Action</TableHead>
                          </TableRow>
                        </TableHeader>
                        <TableBody>
                          {outbox.length === 0 ? (
                            <TableRow>
                              <TableCell colSpan={4} className='text-center text-muted-foreground'>
                                No outbox events yet.
                              </TableCell>
                            </TableRow>
                          ) : (
                            outbox.map((e) => (
                              <TableRow
                                key={e.outbox_event_id}
                                className='cursor-pointer'
                                onClick={() => setSelectedOutbox(e)}
                              >
                                <TableCell className='text-xs font-medium'>{e.event_type}</TableCell>
                                <TableCell>
                                  <Badge variant={e.event_status === 'FAILED' ? 'destructive' : 'outline'}>
                                    {e.event_status}
                                  </Badge>
                                </TableCell>
                                <TableCell className='tabular-nums text-xs'>
                                  {e.attempt_count}/{e.max_attempts}
                                </TableCell>
                                <TableCell
                                  className='text-right'
                                  onClick={(ev) => ev.stopPropagation()}
                                >
                                  <Button
                                    size='sm'
                                    variant='outline'
                                    className='h-6 px-2 text-[11px]'
                                    onClick={() => void handleRetryOutbox(e.outbox_event_id)}
                                  >
                                    <RotateCcw className='mr-1 h-3 w-3' />
                                    Retry
                                  </Button>
                                </TableCell>
                              </TableRow>
                            ))
                          )}
                        </TableBody>
                      </Table>
                      {selectedOutbox && (
                        <div className='rounded-md border bg-muted/40 p-3 text-xs'>
                          <div className='font-semibold'>
                            Outbox Event: {selectedOutbox.outbox_event_id}
                          </div>
                          <pre className='mt-1 overflow-auto'>
                            {JSON.stringify(selectedOutbox, null, 2)}
                          </pre>
                        </div>
                      )}
                    </CardContent>
                  </Card>
                </div>
              </div>
            )}
          </div>
        )}
      </Main>
    </>
  )
}
