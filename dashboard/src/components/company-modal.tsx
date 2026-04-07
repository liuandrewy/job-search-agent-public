'use client'

import { useState, useEffect } from 'react'
import { supabase } from '@/lib/supabase'
import { X, Building2, Globe, Briefcase, Calendar, ExternalLink, Loader2 } from 'lucide-react'

interface CompanyModalProps {
  companyId: string | null
  companyName: string
  isOpen: boolean
  onClose: () => void
}

interface CompanyData {
  id: string
  name: string
  ats_provider: string
  ats_token: string
  careers_url: string | null
  is_active: boolean
  created_at: string
}

interface CompanyStats {
  totalJobs: number
  highFitJobs: number
  recentJobs: number
}

const ATS_LABELS: Record<string, string> = {
  greenhouse: 'Greenhouse',
  lever: 'Lever',
  ashby: 'Ashby',
  workday: 'Workday',
}

const ATS_COLORS: Record<string, string> = {
  greenhouse: 'bg-green-100 text-green-800',
  lever: 'bg-blue-100 text-blue-800',
  ashby: 'bg-purple-100 text-purple-800',
  workday: 'bg-orange-100 text-orange-800',
}

export function CompanyModal({ companyId, companyName, isOpen, onClose }: CompanyModalProps) {
  const [company, setCompany] = useState<CompanyData | null>(null)
  const [stats, setStats] = useState<CompanyStats | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!isOpen) return

    async function fetchCompanyData() {
      setLoading(true)

      try {
        // Fetch company details
        if (companyId) {
          const { data: companyData } = await supabase
            .from('companies')
            .select('*')
            .eq('id', companyId)
            .single()

          if (companyData) {
            setCompany(companyData)
          }
        }

        // Fetch job stats for this company
        const { count: totalJobs } = await supabase
          .from('jobs')
          .select('*', { count: 'exact', head: true })
          .eq('company_id', companyId)

        const { count: highFitJobs } = await supabase
          .from('jobs')
          .select('*', { count: 'exact', head: true })
          .eq('company_id', companyId)
          .eq('fit_category', 'high')

        // Jobs posted in last 7 days
        const weekAgo = new Date()
        weekAgo.setDate(weekAgo.getDate() - 7)
        const { count: recentJobs } = await supabase
          .from('jobs')
          .select('*', { count: 'exact', head: true })
          .eq('company_id', companyId)
          .gte('first_seen_at', weekAgo.toISOString())

        setStats({
          totalJobs: totalJobs || 0,
          highFitJobs: highFitJobs || 0,
          recentJobs: recentJobs || 0,
        })
      } catch (error) {
        console.error('Error fetching company data:', error)
      } finally {
        setLoading(false)
      }
    }

    fetchCompanyData()
  }, [isOpen, companyId])

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen) return null

  const getCareersUrl = () => {
    if (company?.careers_url) return company.careers_url

    // Generate careers URL based on ATS provider
    if (company?.ats_provider && company?.ats_token) {
      switch (company.ats_provider) {
        case 'greenhouse':
          return `https://boards.greenhouse.io/${company.ats_token}`
        case 'lever':
          return `https://jobs.lever.co/${company.ats_token}`
        case 'ashby':
          return `https://jobs.ashbyhq.com/${company.ats_token}`
        case 'workday':
          return `https://${company.ats_token}`
      }
    }
    return null
  }

  const careersUrl = getCareersUrl()

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto">
      {/* Backdrop with blur */}
      <div
        className="fixed inset-0 bg-black/40 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />

      {/* Modal */}
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative bg-white rounded-2xl shadow-2xl w-full max-w-lg transform transition-all">
          {/* Gradient header */}
          <div className="bg-gradient-to-r from-blue-600 to-indigo-600 rounded-t-2xl px-6 py-8 text-white relative overflow-hidden">
            {/* Decorative circles */}
            <div className="absolute -top-10 -right-10 w-40 h-40 bg-white/10 rounded-full" />
            <div className="absolute -bottom-8 -left-8 w-32 h-32 bg-white/10 rounded-full" />

            <button
              onClick={onClose}
              className="absolute top-4 right-4 text-white/80 hover:text-white transition-colors"
            >
              <X size={24} />
            </button>

            <div className="relative">
              <div className="w-16 h-16 bg-white rounded-xl flex items-center justify-center mb-4 shadow-lg">
                <Building2 className="text-blue-600" size={32} />
              </div>
              <h2 className="text-2xl font-bold">{companyName}</h2>
              {company && (
                <div className="flex items-center gap-2 mt-2">
                  <span className={`px-2.5 py-1 rounded-full text-xs font-medium ${ATS_COLORS[company.ats_provider] || 'bg-gray-100 text-gray-800'}`}>
                    {ATS_LABELS[company.ats_provider] || company.ats_provider}
                  </span>
                  {company.is_active && (
                    <span className="px-2.5 py-1 rounded-full text-xs font-medium bg-green-500/20 text-green-100">
                      Active
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Content */}
          <div className="px-6 py-6">
            {loading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="animate-spin text-blue-600" size={32} />
              </div>
            ) : (
              <div className="space-y-6">
                {/* Stats grid */}
                <div className="grid grid-cols-3 gap-4">
                  <div className="bg-gray-50 rounded-xl p-4 text-center">
                    <div className="text-2xl font-bold text-gray-900">{stats?.totalJobs || 0}</div>
                    <div className="text-xs text-gray-500 mt-1">Total Jobs</div>
                  </div>
                  <div className="bg-green-50 rounded-xl p-4 text-center">
                    <div className="text-2xl font-bold text-green-600">{stats?.highFitJobs || 0}</div>
                    <div className="text-xs text-gray-500 mt-1">High Fit</div>
                  </div>
                  <div className="bg-blue-50 rounded-xl p-4 text-center">
                    <div className="text-2xl font-bold text-blue-600">{stats?.recentJobs || 0}</div>
                    <div className="text-xs text-gray-500 mt-1">This Week</div>
                  </div>
                </div>

                {/* Details */}
                <div className="space-y-3">
                  {careersUrl && (
                    <a
                      href={careersUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-3 p-3 rounded-xl bg-gray-50 hover:bg-gray-100 transition-colors group"
                    >
                      <div className="w-10 h-10 rounded-lg bg-white shadow-sm flex items-center justify-center">
                        <Globe className="text-gray-600" size={20} />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="text-sm font-medium text-gray-900">Careers Page</div>
                        <div className="text-xs text-gray-500 truncate">{careersUrl}</div>
                      </div>
                      <ExternalLink className="text-gray-400 group-hover:text-blue-600 transition-colors" size={18} />
                    </a>
                  )}

                  {company && (
                    <div className="flex items-center gap-3 p-3 rounded-xl bg-gray-50">
                      <div className="w-10 h-10 rounded-lg bg-white shadow-sm flex items-center justify-center">
                        <Calendar className="text-gray-600" size={20} />
                      </div>
                      <div>
                        <div className="text-sm font-medium text-gray-900">Tracking Since</div>
                        <div className="text-xs text-gray-500">
                          {new Date(company.created_at).toLocaleDateString('en-US', {
                            month: 'long',
                            day: 'numeric',
                            year: 'numeric'
                          })}
                        </div>
                      </div>
                    </div>
                  )}

                  {company?.ats_token && (
                    <div className="flex items-center gap-3 p-3 rounded-xl bg-gray-50">
                      <div className="w-10 h-10 rounded-lg bg-white shadow-sm flex items-center justify-center">
                        <Briefcase className="text-gray-600" size={20} />
                      </div>
                      <div>
                        <div className="text-sm font-medium text-gray-900">ATS Token</div>
                        <div className="text-xs text-gray-500 font-mono">{company.ats_token}</div>
                      </div>
                    </div>
                  )}
                </div>

                {/* View jobs button */}
                {careersUrl && (
                  <a
                    href={careersUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="block w-full text-center py-3 px-4 bg-gradient-to-r from-blue-600 to-indigo-600 text-white rounded-xl font-medium hover:from-blue-700 hover:to-indigo-700 transition-all shadow-lg shadow-blue-500/25"
                  >
                    View All Jobs at {companyName}
                  </a>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
