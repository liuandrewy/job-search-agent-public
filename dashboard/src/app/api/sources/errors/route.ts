import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

interface ErrorRow {
  source: string
  message: string
  error_type: string
  identifier: string | null
  created_at: string
}

export async function GET() {
  try {
    const { data, error } = await supabase
      .from('pipeline_errors')
      .select('source, message, error_type, identifier, created_at')
      .order('created_at', { ascending: false })
      .limit(100)

    if (error) {
      console.error('Error fetching pipeline_errors:', error)
      return NextResponse.json({ errors: {} })
    }

    const errors: Record<string, Array<{ message: string; error_type: string; created_at: string }>> = {}
    for (const row of (data || []) as ErrorRow[]) {
      const source = row.source || 'unknown'
      if (!errors[source]) {
        errors[source] = []
      }
      errors[source].push({
        message: row.message,
        error_type: row.error_type,
        created_at: row.created_at,
      })
    }

    return NextResponse.json({ errors })
  } catch {
    return NextResponse.json({ errors: {} })
  }
}
