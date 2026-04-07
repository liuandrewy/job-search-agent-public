import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

export async function GET() {
  try {
    const { data, error } = await supabase
      .from('pipeline_runs')
      .select('id, source_stats, started_at')
      .eq('status', 'completed')
      .order('started_at', { ascending: false })
      .limit(1)
      .single()

    if (error) {
      return NextResponse.json({ stats: null, run_id: null, started_at: null })
    }

    return NextResponse.json({
      stats: data.source_stats,
      run_id: data.id,
      started_at: data.started_at,
    })
  } catch {
    return NextResponse.json({ stats: null, run_id: null, started_at: null })
  }
}
