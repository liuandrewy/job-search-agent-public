import { supabase } from '@/lib/supabase'
import { NextRequest, NextResponse } from 'next/server'

interface SourceParameter {
  id: string
  source: string
  parameter_key: string
  parameter_value: unknown
  description: string | null
  updated_at: string
  updated_by: string
}

export async function GET() {
  try {
    const { data, error } = await supabase
      .from('source_parameters')
      .select('*')

    if (error) {
      console.error('Error fetching source_parameters:', error)
      return NextResponse.json({ sources: {} })
    }

    const sources: Record<string, SourceParameter[]> = {}
    for (const row of (data || [])) {
      if (!sources[row.source]) {
        sources[row.source] = []
      }
      sources[row.source].push(row)
    }

    return NextResponse.json({ sources })
  } catch {
    return NextResponse.json({ sources: {} })
  }
}

export async function PUT(request: NextRequest) {
  try {
    const body = await request.json()
    const { id, parameter_value } = body

    if (!id) {
      return NextResponse.json({ error: 'Missing id' }, { status: 400 })
    }

    const { error } = await supabase
      .from('source_parameters')
      .update({
        parameter_value,
        updated_at: new Date().toISOString(),
        updated_by: 'dashboard',
      })
      .eq('id', id)

    if (error) {
      console.error('Error updating source_parameters:', error)
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({ success: true })
  } catch {
    return NextResponse.json({ error: 'Invalid request' }, { status: 400 })
  }
}
