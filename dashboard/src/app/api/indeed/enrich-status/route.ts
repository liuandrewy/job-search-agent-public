import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

export async function POST() {
  await supabase.from('source_parameters').upsert(
    {
      source: 'indeed',
      parameter_key: 'enrich_progress',
      parameter_value: { status: 'idle' },
    },
    { onConflict: 'source,parameter_key' }
  )
  return NextResponse.json({ ok: true })
}

export async function GET() {
  try {
    const { data, error } = await supabase
      .from('source_parameters')
      .select('parameter_value')
      .eq('source', 'indeed')
      .eq('parameter_key', 'enrich_progress')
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

    return NextResponse.json(progress)
  } catch {
    return NextResponse.json({ status: 'idle' })
  }
}
