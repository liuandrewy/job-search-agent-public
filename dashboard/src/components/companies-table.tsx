'use client'

import { Company } from '@/lib/types'
import { formatDistanceToNow } from 'date-fns'
import { ToggleLeft, ToggleRight, ExternalLink } from 'lucide-react'

interface CompaniesTableProps {
  companies: Company[]
  onToggleActive: (companyId: string, isActive: boolean) => void
}

export function CompaniesTable({ companies, onToggleActive }: CompaniesTableProps) {
  if (companies.length === 0) {
    return (
      <div className="bg-white rounded-lg p-8 text-center text-gray-500">
        No companies found.
      </div>
    )
  }

  return (
    <div className="bg-white rounded-lg shadow overflow-hidden">
      <table className="min-w-full divide-y divide-gray-200">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Name
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              ATS Provider
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Token
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Added
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Active
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Actions
            </th>
          </tr>
        </thead>
        <tbody className="bg-white divide-y divide-gray-200">
          {companies.map((company) => (
            <tr key={company.id} className={`hover:bg-gray-50 ${!company.is_active ? 'opacity-50' : ''}`}>
              <td className="px-4 py-4">
                <div className="text-sm font-medium text-gray-900">{company.name}</div>
              </td>
              <td className="px-4 py-4">
                <span className="px-2 py-1 rounded text-xs bg-blue-100 text-blue-800">
                  {company.ats_provider}
                </span>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-500 font-mono">{company.ats_token}</div>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-500">
                  {formatDistanceToNow(new Date(company.created_at), { addSuffix: true })}
                </div>
              </td>
              <td className="px-4 py-4">
                <button
                  onClick={() => onToggleActive(company.id, !company.is_active)}
                  className={company.is_active ? 'text-green-600' : 'text-gray-400'}
                >
                  {company.is_active ? <ToggleRight size={24} /> : <ToggleLeft size={24} />}
                </button>
              </td>
              <td className="px-4 py-4">
                {company.careers_url && (
                  <a
                    href={company.careers_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-blue-600 hover:text-blue-800"
                    title="Careers Page"
                  >
                    <ExternalLink size={18} />
                  </a>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
