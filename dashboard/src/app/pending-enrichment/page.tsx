'use client'

import { useEffect, useState } from 'react'
import { supabase } from '@/lib/supabase'
import { Job } from '@/lib/types'
import { Loading } from '@/components/loading'
import { TabPending } from '@/components/tab-pending'
import { Clock } from 'lucide-react'

const PENDING_COLUMNS = `
  id, company_name, title, location, location_normalized, canonical_url,
  source, first_seen_at, passes_title_filter, location_bucket,
  description_snippet, enriched_at, enrichment_failure_reason,
  search_track, resume_fit_score
`

export default function PendingEnrichmentPage() {
  const [jobs, setJobs] = useState<Job[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function fetch() {
      const { data, error } = await supabase
        .from('jobs')
        .select(PENDING_COLUMNS)
        .is('description_full', null)
        .eq('is_hidden', false)
        .is('duplicate_of', null)
        .order('first_seen_at', { ascending: false })
        .limit(200)

      if (error) {
        console.error('Error fetching pending enrichment jobs:', error.message || error.code)
      } else {
        setJobs((data || []) as Job[])
      }
      setLoading(false)
    }
    fetch()
  }, [])

  return (
    <div>
      <div className="flex items-center gap-3 mb-6">
        <Clock size={24} className="text-violet-600" />
        <h1 className="text-2xl font-bold">Pending Enrichment</h1>
        <span className="text-sm text-gray-500">({jobs.length} jobs)</span>
      </div>

      {loading ? <Loading /> : <TabPending jobs={jobs} />}
    </div>
  )
}
