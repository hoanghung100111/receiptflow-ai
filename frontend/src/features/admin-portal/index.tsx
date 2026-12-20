import { useCallback, useEffect, useMemo, useState } from 'react'
import { Database, Play, Radio, RefreshCw } from 'lucide-react'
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

export function AdminPortal() {
  const token = useReceiptFlowSession((s) => s.token)
  const actor = useReceiptFlowSession((s) => s.actor)
  const [overview, setOverview] = useState<AdminOverviewDto | null>(null)
  const [dbaHealth, setDbaHealth] = useState<DbaHealthDto | null>(null)
  const [jobs, setJobs] = useState<AdminJobDto[]>([])
  const [outbox, setOutbox] = useState<AdminOutboxDto[]>([])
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
              System &amp; Automation Console
            </h1>
            <p className='text-sm text-muted-foreground'>
              Control Plane, PostgreSQL 16 DBA Health, SRE Diagnostics, Extraction Queue, Outbox,
              and DE Backbone.
            </p>
          </div>
          <div className='flex items-center gap-2'>
            <Button
              size='sm'
              className='btn-ramp-primary'
              disabled={!hasAccess || draining}
              onClick={() => void handleDrain()}
            >
              <Play className='mr-1.5 h-4 w-4' />
              {draining ? 'Draining...' : 'Drain Workers Now'}
            </Button>
            <Button variant='outline' size='sm' onClick={() => void loadData()} disabled={!hasAccess}>
              <RefreshCw className='mr-1.5 h-4 w-4' />
              Refresh
            </Button>
          </div>
        </div>

        {!hasAccess ? (
          <Card>
            <CardHeader>
              <CardTitle>Admin Role Required (403)</CardTitle>
              <CardDescription>
                Switch session to Admin (All 3 Portals) to inspect System Control Plane, DBA Health,
                and DE Topology.
              </CardDescription>
            </CardHeader>
          </Card>
        ) : (
          <div className='space-y-6'>
            <div className='grid grid-cols-1 gap-6 lg:grid-cols-3'>
              <Card>
                <CardHeader>
                  <CardTitle>Platform Policy &amp; Provenance</CardTitle>
                  <CardDescription>Immutable startup configuration &amp; SHA-256</CardDescription>
                </CardHeader>
                <CardContent className='space-y-1.5 text-sm tabular-nums'>
                  <div>
                    <span className='font-medium'>Active Pipeline:</span>{' '}
                    {overview?.platform.active_pipeline}
                  </div>
                  <div>
                    <span className='font-medium'>DB / Storage:</span>{' '}
                    {overview?.platform.database_backend} / {overview?.platform.storage_backend}
                  </div>
                  <div>
                    <span className='font-medium'>Config / Prompts:</span>{' '}
                    {overview?.platform.config_sha256} · {overview?.platform.prompts_sha256}
                  </div>
                  <div>
                    <span className='font-medium'>STP Limit:</span>{' '}
                    {formatVnd(overview?.platform.auto_approve_limit_vnd)} (
                    {overview?.platform.auto_approve_enabled ? 'ON' : 'OFF'})
                  </div>
                  <div>
                    <span className='font-medium'>Tier-1 Limit:</span>{' '}
                    {formatVnd(overview?.platform.tier1_approval_limit_vnd)}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className='flex flex-row items-center justify-between'>
                  <div>
                    <CardTitle>SRE SLO Diagnostics</CardTitle>
                    <CardDescription>Multi-burn-rate fault localization</CardDescription>
                  </div>
                  <Badge variant={overview?.sre.severity === 'PAGE' ? 'destructive' : 'default'}>
                    {overview?.sre.severity ?? 'OK'}
                  </Badge>
                </CardHeader>
                <CardContent className='space-y-1.5 text-sm tabular-nums'>
                  <div>
                    <span className='font-medium'>Fault Domain:</span>{' '}
                    {overview?.sre.fault_domain ?? 'NONE'}
                  </div>
                  <div>
                    <span className='font-medium'>Summary:</span> {overview?.sre.summary}
                  </div>
                  <div>
                    <span className='font-medium'>Jobs:</span>{' '}
                    {JSON.stringify(overview?.queues.jobs ?? {})}
                  </div>
                  <div>
                    <span className='font-medium'>Outbox:</span>{' '}
                    {JSON.stringify(overview?.queues.outbox ?? {})}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className='flex flex-row items-center justify-between'>
                  <div>
                    <CardTitle className='flex items-center gap-1.5'>
                      <Database className='h-4 w-4' />
                      PostgreSQL 16 DBA Health
                    </CardTitle>
                    <CardDescription>XID wraparound, bloat &amp; HOT updates</CardDescription>
                  </div>
                  <Badge variant='secondary'>{dbaHealth?.backend ?? 'memory'}</Badge>
                </CardHeader>
                <CardContent className='space-y-1.5 text-sm tabular-nums'>
                  <div>
                    <span className='font-medium'>XID Age:</span>{' '}
                    {(dbaHealth?.xid_age ?? 0).toLocaleString()} (
                    {dbaHealth?.wraparound_pct ?? 0}%)
                  </div>
                  <div>
                    <span className='font-medium'>Monitored Tables:</span>{' '}
                    {dbaHealth?.tables.length ?? 0}
                  </div>
                  <div>
                    <span className='font-medium'>Monitored Indexes:</span>{' '}
                    {dbaHealth?.indexes.length ?? 0}
                  </div>
                  <div className='text-xs text-muted-foreground'>
                    Backed by v_dba_xid_wraparound_risk &amp; v_dba_table_bloat_and_vacuum
                  </div>
                </CardContent>
              </Card>
            </div>

            <Card>
              <CardHeader className='flex flex-row items-center justify-between'>
                <div>
                  <CardTitle>Data Engineering Backbone (Zero-Overlap Ownership)</CardTitle>
                  <CardDescription>
                    Debezium streams immutable domain + ledger WAL; Outbox Worker owns Google
                    Sheets/n8n sync
                  </CardDescription>
                </div>
                <Badge variant='secondary'>50k+ Req Ready</Badge>
              </CardHeader>
              <CardContent>
                <div className='grid grid-cols-1 gap-3 md:grid-cols-5'>
                  {DE_STAGES.map((stage) => (
                    <div key={stage.title} className='rounded-md border bg-muted/40 p-3'>
                      <div className='text-sm font-semibold'>{stage.title}</div>
                      <div className='mt-1 text-xs text-muted-foreground'>{stage.sub}</div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>

            <MasterDataPanel />

            <SocEventsPanel />

            <div className='grid grid-cols-1 gap-6 lg:grid-cols-2'>
              <Card>
                <CardHeader className='flex flex-row flex-wrap items-center justify-between gap-2'>
                  <div>
                    <CardTitle>Extraction Job Queue ({filteredJobs.length})</CardTitle>
                    <CardDescription>Lease epoch fencing &amp; dead-letter inspection</CardDescription>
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
                              <Badge
                                variant={j.job_status === 'DEAD_LETTER' ? 'destructive' : 'outline'}
                              >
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
                  <CardTitle>Transactional Outbox ({outbox.length})</CardTitle>
                  <CardDescription>Click any event to inspect idempotency &amp; error</CardDescription>
                </CardHeader>
                <CardContent className='space-y-3'>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Event Type</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Attempts</TableHead>
                        <TableHead>Idempotency Key</TableHead>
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
                            <TableCell>{e.event_type}</TableCell>
                            <TableCell>
                              <Badge variant={e.event_status === 'FAILED' ? 'destructive' : 'outline'}>
                                {e.event_status}
                              </Badge>
                            </TableCell>
                            <TableCell className='tabular-nums'>
                              {e.attempt_count}/{e.max_attempts}
                            </TableCell>
                            <TableCell className='tabular-nums text-muted-foreground'>
                              {e.idempotency_key.slice(0, 16)}
                            </TableCell>
                          </TableRow>
                        ))
                      )}
                    </TableBody>
                  </Table>
                  {selectedOutbox && (
                    <div className='rounded-md border bg-muted/40 p-3 text-xs'>
                      <div className='font-semibold'>
                        Outbox Event Detail: {selectedOutbox.outbox_event_id}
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
      </Main>
    </>
  )
}
