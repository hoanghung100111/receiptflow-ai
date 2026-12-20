import { useCallback, useEffect, useState } from 'react'
import { Building2, Plus, ShieldCheck, Users } from 'lucide-react'
import { toast } from 'sonner'
import {
  type ApprovalPolicyDto,
  type DepartmentDto,
  type DirectoryUserDto,
  type UserRole,
  formatVnd,
  receiptFlowApi,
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
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

export function MasterDataPanel() {
  const [departments, setDepartments] = useState<DepartmentDto[]>([])
  const [users, setUsers] = useState<DirectoryUserDto[]>([])
  const [policies, setPolicies] = useState<ApprovalPolicyDto[]>([])

  const [deptCode, setDeptCode] = useState('')
  const [deptName, setDeptName] = useState('')
  const [deptBudget, setDeptBudget] = useState('100000000')

  const [userEmail, setUserEmail] = useState('')
  const [userName, setUserName] = useState('')
  const [userRole, setUserRole] = useState<UserRole>('SUBMITTER')
  const [userLimit, setUserLimit] = useState('0')

  const [polCat, setPolCat] = useState('TRAVEL')
  const [polMax, setPolMax] = useState('5000000')
  const [polTier, setPolTier] = useState('1')
  const [polSla, setPolSla] = useState('24')

  const loadMasterData = useCallback(async () => {
    try {
      const [d, u, p] = await Promise.all([
        receiptFlowApi.listDepartments(),
        receiptFlowApi.listUsers(),
        receiptFlowApi.listPolicies(),
      ])
      setDepartments(d.items)
      setUsers(u.items)
      setPolicies(p.items)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load Master Data')
    }
  }, [])

  useEffect(() => {
    void loadMasterData()
  }, [loadMasterData])

  async function handleSaveDepartment(e: React.FormEvent) {
    e.preventDefault()
    if (!deptCode.trim() || !deptName.trim()) return
    try {
      await receiptFlowApi.upsertDepartment({
        department_code: deptCode.trim(),
        department_name: deptName.trim(),
        monthly_budget_vnd: deptBudget || '0',
      })
      toast.success(`Saved department ${deptCode.toUpperCase()}`)
      setDeptCode('')
      setDeptName('')
      await loadMasterData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Save department failed')
    }
  }

  async function handleSaveUser(e: React.FormEvent) {
    e.preventDefault()
    if (!userEmail.trim() || !userName.trim()) return
    try {
      await receiptFlowApi.upsertUser({
        email: userEmail.trim(),
        full_name: userName.trim(),
        role: userRole,
        approval_limit_vnd: userLimit || '0',
      })
      toast.success(`Saved user ${userEmail}`)
      setUserEmail('')
      setUserName('')
      await loadMasterData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Save user failed')
    }
  }

  async function handleSavePolicy(e: React.FormEvent) {
    e.preventDefault()
    if (!polCat.trim()) return
    try {
      await receiptFlowApi.upsertPolicy({
        category_code: polCat.trim(),
        min_amount_vnd: '0',
        max_amount_vnd: polMax.trim() || null,
        required_tier: Number(polTier) === 2 ? 2 : 1,
        auto_approve_allowed: Number(polTier) === 1,
        sla_hours: Number(polSla) || 24,
      })
      toast.success(`Saved policy for ${polCat.toUpperCase()}`)
      await loadMasterData()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Save policy failed')
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Enterprise Master Data CRUD</CardTitle>
        <CardDescription>
          Manage Departments &amp; Monthly Budgets, Directory RBAC Users, and Approval Policies
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue='departments'>
          <TabsList className='mb-4'>
            <TabsTrigger value='departments' className='gap-1.5'>
              <Building2 className='h-3.5 w-3.5' />
              Departments ({departments.length})
            </TabsTrigger>
            <TabsTrigger value='policies' className='gap-1.5'>
              <ShieldCheck className='h-3.5 w-3.5' />
              Approval Policies ({policies.length})
            </TabsTrigger>
            <TabsTrigger value='users' className='gap-1.5'>
              <Users className='h-3.5 w-3.5' />
              Directory Users ({users.length})
            </TabsTrigger>
          </TabsList>

          <TabsContent value='departments' className='space-y-4'>
            <form onSubmit={handleSaveDepartment} className='grid grid-cols-1 gap-2 md:grid-cols-4'>
              <Input
                placeholder='Code (e.g. MKT)'
                value={deptCode}
                onChange={(e) => setDeptCode(e.target.value)}
                required
              />
              <Input
                placeholder='Department Name'
                value={deptName}
                onChange={(e) => setDeptName(e.target.value)}
                required
              />
              <Input
                type='number'
                placeholder='Monthly Budget (VND)'
                value={deptBudget}
                onChange={(e) => setDeptBudget(e.target.value)}
                required
              />
              <Button type='submit' size='sm' className='btn-ramp-primary'>
                <Plus className='mr-1.5 h-4 w-4' />
                Upsert Department
              </Button>
            </form>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Code</TableHead>
                  <TableHead>Name</TableHead>
                  <TableHead>Monthly Budget</TableHead>
                  <TableHead>Status</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {departments.map((d) => (
                  <TableRow key={d.department_id}>
                    <TableCell className='font-medium'>{d.department_code}</TableCell>
                    <TableCell>{d.department_name}</TableCell>
                    <TableCell className='tabular-nums'>{formatVnd(d.monthly_budget_vnd)}</TableCell>
                    <TableCell>
                      <Badge variant={d.is_active ? 'secondary' : 'outline'}>
                        {d.is_active ? 'ACTIVE' : 'INACTIVE'}
                      </Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TabsContent>

          <TabsContent value='policies' className='space-y-4'>
            <form onSubmit={handleSavePolicy} className='grid grid-cols-1 gap-2 md:grid-cols-5'>
              <Input
                placeholder='Category (e.g. TRAVEL)'
                value={polCat}
                onChange={(e) => setPolCat(e.target.value)}
                required
              />
              <Input
                type='number'
                placeholder='Max Amount (VND)'
                value={polMax}
                onChange={(e) => setPolMax(e.target.value)}
              />
              <select
                className='rounded-md border bg-background px-3 py-2 text-sm'
                value={polTier}
                onChange={(e) => setPolTier(e.target.value)}
              >
                <option value='1'>Tier 1 (Manager)</option>
                <option value='2'>Tier 2 (CFO / Finance)</option>
              </select>
              <Input
                type='number'
                placeholder='SLA Hours'
                value={polSla}
                onChange={(e) => setPolSla(e.target.value)}
              />
              <Button type='submit' size='sm' className='btn-ramp-primary'>
                <Plus className='mr-1.5 h-4 w-4' />
                Add Policy
              </Button>
            </form>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Category</TableHead>
                  <TableHead>Range (VND)</TableHead>
                  <TableHead>Tier</TableHead>
                  <TableHead>STP</TableHead>
                  <TableHead>SLA</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {policies.map((p) => (
                  <TableRow key={p.policy_id}>
                    <TableCell className='font-medium'>{p.category_code}</TableCell>
                    <TableCell className='tabular-nums'>
                      {formatVnd(p.min_amount_vnd)} –{' '}
                      {p.max_amount_vnd ? formatVnd(p.max_amount_vnd) : 'Unlimited'}
                    </TableCell>
                    <TableCell>
                      <Badge variant='outline'>Tier {p.required_tier}</Badge>
                    </TableCell>
                    <TableCell>{p.auto_approve_allowed ? 'Allowed' : 'Manual'}</TableCell>
                    <TableCell className='tabular-nums'>{p.sla_hours}h</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TabsContent>

          <TabsContent value='users' className='space-y-4'>
            <form onSubmit={handleSaveUser} className='grid grid-cols-1 gap-2 md:grid-cols-5'>
              <Input
                type='email'
                placeholder='user@company.com'
                value={userEmail}
                onChange={(e) => setUserEmail(e.target.value)}
                required
              />
              <Input
                placeholder='Full Name'
                value={userName}
                onChange={(e) => setUserName(e.target.value)}
                required
              />
              <select
                className='rounded-md border bg-background px-3 py-2 text-sm'
                value={userRole}
                onChange={(e) => setUserRole(e.target.value as UserRole)}
              >
                <option value='SUBMITTER'>SUBMITTER</option>
                <option value='REVIEWER'>REVIEWER</option>
                <option value='ADMIN'>ADMIN</option>
              </select>
              <Input
                type='number'
                placeholder='Approval Limit (VND)'
                value={userLimit}
                onChange={(e) => setUserLimit(e.target.value)}
              />
              <Button type='submit' size='sm' className='btn-ramp-primary'>
                <Plus className='mr-1.5 h-4 w-4' />
                Upsert User
              </Button>
            </form>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Email</TableHead>
                  <TableHead>Full Name</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Approval Limit</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.map((u) => (
                  <TableRow key={u.user_id}>
                    <TableCell className='font-medium'>{u.email}</TableCell>
                    <TableCell>{u.full_name}</TableCell>
                    <TableCell>
                      <Badge variant='secondary'>{u.role}</Badge>
                    </TableCell>
                    <TableCell className='tabular-nums'>{formatVnd(u.approval_limit_vnd)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  )
}
