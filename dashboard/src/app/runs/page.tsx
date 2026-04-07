'use client'

import { useEffect, useState } from 'react'
import { supabase } from '@/lib/supabase'
import { PipelineRun } from '@/lib/types'
import { RunsTable } from '@/components/runs-table'
import { Loading } from '@/components/loading'

export default function RunsPage() {
  const [runs, setRuns] = useState<PipelineRun[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetchRuns()
  }, [])

  async function fetchRuns() {
    setLoading(true)

    const { data, error } = await supabase
      .from('pipeline_runs')
      .select('*')
      .order('started_at', { ascending: false })

    if (error) {
      console.error('Error fetching runs:', error)
    } else {
      setRuns(data || [])
    }
    setLoading(false)
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Pipeline Runs</h1>
      {loading ? <Loading /> : <RunsTable runs={runs} />}
    </div>
  )
}
