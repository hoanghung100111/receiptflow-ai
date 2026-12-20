import { createFileRoute } from '@tanstack/react-router'
import { AdminPortal } from '@/features/admin-portal'

export const Route = createFileRoute('/_authenticated/admin/')({
  component: AdminPortal,
})
