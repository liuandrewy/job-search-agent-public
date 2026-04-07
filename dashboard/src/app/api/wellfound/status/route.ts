import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

const STALE_TIMEOUT_MS = 10 * 60 * 1000 // 10 minutes

export async function GET() {
  try {
    const { data, error } = await supabase
      .from('source_parameters')
      .select('parameter_value')
      .eq('source', 'wellfound')
      .eq('parameter_key', 'run_progress')
      .single()

    if (error || !data) {
      return NextResponse.json({ status: 'idle' })
    }

    let progress = data.parameter_value
    if (typeof progress === 'string') {
      try {
        progress = JSON.parse(progress)
      } catch {
        return NextResponse.json({ status: 'idle' })
      }
    }

    // Detect stale in-progress runs left behind by interrupted scrapes
    const isInProgress =
      progress.status === 'scraping' ||
      progress.status === 'upserting' ||
      progress.status === 'enriching'

    if (isInProgress && progress.started_at) {
      const elapsed = Date.now() - new Date(progress.started_at).getTime()
      if (elapsed > STALE_TIMEOUT_MS) {
        return NextResponse.json({ status: 'idle' })
      }
    }

    return NextResponse.json(progress)
  } catch {
    return NextResponse.json({ status: 'idle' })
  }
}
