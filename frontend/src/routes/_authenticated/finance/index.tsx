import { createFileRoute } from '@tanstack/react-router'
import { FinancePortal } from '@/features/finance-portal'

export const Route = createFileRoute('/_authenticated/finance/')({
  component: FinancePortal,
})
