import {
  Activity,
  Command,
  FileCheck2,
  ReceiptText,
  Settings,
  ShieldCheck,
  UserCog,
  Users,
  Wrench,
} from 'lucide-react'
import { type SidebarData } from '../types'

export const sidebarData: SidebarData = {
  user: {
    name: 'ReceiptFlow Ops',
    email: 'ops@receiptflow.internal',
    avatar: '/avatars/shadcn.jpg',
  },
  teams: [
    {
      name: 'ReceiptFlow AI',
      logo: Command,
      plan: 'Enterprise Ops v3.0',
    },
    {
      name: 'Brex + Ramp Model',
      logo: ShieldCheck,
      plan: '3-Portal Architecture',
    },
  ],
  navGroups: [
    {
      title: 'Enterprise Portals',
      items: [
        {
          title: '1. Employee Portal',
          url: '/',
          icon: ReceiptText,
        },
        {
          title: '2. Finance & Approval',
          url: '/finance',
          icon: FileCheck2,
        },
        {
          title: '3. System & Automation',
          url: '/admin',
          icon: Activity,
        },
      ],
    },
    {
      title: 'Governance & Directory',
      items: [
        {
          title: 'Users & Roles',
          url: '/users',
          icon: Users,
        },
        {
          title: 'Settings',
          icon: Settings,
          items: [
            {
              title: 'Profile',
              url: '/settings',
              icon: UserCog,
            },
            {
              title: 'Account',
              url: '/settings/account',
              icon: Wrench,
            },
          ],
        },
      ],
    },
  ],
}
