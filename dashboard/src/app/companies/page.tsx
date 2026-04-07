'use client'

import { useEffect, useState } from 'react'
import { supabase } from '@/lib/supabase'
import { Company } from '@/lib/types'
import { CompaniesTable } from '@/components/companies-table'
import { Loading } from '@/components/loading'

export default function CompaniesPage() {
  const [companies, setCompanies] = useState<Company[]>([])
  const [loading, setLoading] = useState(true)
  const [filters, setFilters] = useState({
    atsProvider: 'all',
    isActive: 'all'
  })

  useEffect(() => {
    fetchCompanies()
  }, [filters])

  async function fetchCompanies() {
    setLoading(true)

    let query = supabase
      .from('companies')
      .select('*')
      .order('name', { ascending: true })

    if (filters.atsProvider !== 'all') {
      query = query.eq('ats_provider', filters.atsProvider)
    }
    if (filters.isActive !== 'all') {
      query = query.eq('is_active', filters.isActive === 'active')
    }

    const { data, error } = await query

    if (error) {
      console.error('Error fetching companies:', error)
    } else {
      setCompanies(data || [])
    }
    setLoading(false)
  }

  async function toggleActive(companyId: string, isActive: boolean) {
    await supabase
      .from('companies')
      .update({ is_active: isActive })
      .eq('id', companyId)

    fetchCompanies()
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Companies</h1>

      <div className="mb-4 flex flex-wrap gap-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">ATS Provider</label>
          <select
            value={filters.atsProvider}
            onChange={(e) => setFilters({ ...filters, atsProvider: e.target.value })}
            className="border rounded-md px-3 py-2 bg-white text-sm"
          >
            <option value="all">All</option>
            <option value="greenhouse">Greenhouse</option>
            <option value="lever">Lever</option>
            <option value="ashby">Ashby</option>
          </select>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">Status</label>
          <select
            value={filters.isActive}
            onChange={(e) => setFilters({ ...filters, isActive: e.target.value })}
            className="border rounded-md px-3 py-2 bg-white text-sm"
          >
            <option value="all">All</option>
            <option value="active">Active Only</option>
            <option value="inactive">Inactive Only</option>
          </select>
        </div>
      </div>

      {loading ? <Loading /> : <CompaniesTable companies={companies} onToggleActive={toggleActive} />}
    </div>
  )
}
