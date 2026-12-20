import { createFileRoute } from '@tanstack/react-router'
import { EmployeePortal } from '@/features/employee-portal'

export const Route = createFileRoute('/_authenticated/')({
  component: EmployeePortal,
})
