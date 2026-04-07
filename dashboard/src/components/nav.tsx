'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { Briefcase, Play, Building, Kanban, Sliders, FolderKanban, GitBranch, Clock, ListChecks, LogOut, Network, DollarSign, CalendarDays } from 'lucide-react'

const navItems = [
  { href: '/', label: 'Jobs', icon: Briefcase },
  { href: '/jd-match', label: 'Match', icon: ListChecks },
  { href: '/pipeline', label: 'CRM', icon: Kanban },
  { href: '/compensation', label: 'Comp', icon: DollarSign },
  { href: '/runs', label: 'Runs', icon: Play },
  { href: '/companies', label: 'Companies', icon: Building },
  { href: '/apply-activity', label: 'App Activity', icon: CalendarDays },
  { href: '/sankey', label: 'Sankey', icon: Network },
  { href: '/pipeline-map', label: 'Pipeline Map', icon: GitBranch },
  { href: '/sources', label: 'Sources', icon: Sliders },
  { href: '/pending-enrichment', label: 'Pending Enrich', icon: Clock },
  { href: '/projects', label: 'Projects', icon: FolderKanban },
]

export function Nav() {
  const pathname = usePathname()

  async function handleLogout() {
    await fetch('/api/auth/logout', { method: 'POST' })
    window.location.href = '/login'
  }

  return (
    <>
      {/* Desktop sidebar */}
      <nav className="hidden md:flex flex-col w-64 bg-white border-r p-4 min-h-screen flex-shrink-0">
        <div className="text-xl font-bold mb-8">Job Search Bot</div>
        <ul className="space-y-2 flex-1">
          {navItems.map(item => (
            <li key={item.href}>
              <Link
                href={item.href}
                className={`flex items-center gap-2 px-4 py-2 rounded-lg ${
                  pathname === item.href
                    ? 'bg-blue-100 text-blue-700'
                    : 'hover:bg-gray-100'
                }`}
              >
                <item.icon size={20} />
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
        <button
          onClick={handleLogout}
          className="flex items-center gap-2 px-4 py-2 rounded-lg hover:bg-gray-100 text-gray-500 mt-4"
        >
          <LogOut size={20} />
          Sign out
        </button>
      </nav>

      {/* Mobile bottom navigation */}
      <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-white border-t z-50">
        <ul className="flex justify-around">
          {navItems.map(item => (
            <li key={item.href} className="flex-1">
              <Link
                href={item.href}
                className={`flex flex-col items-center py-3 ${
                  pathname === item.href
                    ? 'text-blue-700'
                    : 'text-gray-600'
                }`}
              >
                <item.icon size={20} />
                <span className="text-xs mt-1">{item.label}</span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
    </>
  )
}
