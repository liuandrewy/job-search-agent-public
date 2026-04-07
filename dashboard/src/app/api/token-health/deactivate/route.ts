import { supabase } from '@/lib/supabase'
import { NextRequest, NextResponse } from 'next/server'

/**
 * POST /api/token-health/deactivate
 * Deactivates a company (stops scraping on next pipeline run).
 * Body: { company_id: string }
 */
export async function POST(request: NextRequest) {
  try {
    const body = await request.json()
    const { company_id } = body

    if (!company_id) {
      return NextResponse.json({ error: 'company_id is required' }, { status: 400 })
    }

    const { error } = await supabase
      .from('companies')
      .update({ is_active: false })
      .eq('id', company_id)

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({ success: true, company_id })
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    return NextResponse.json({ error: message }, { status: 500 })
  }
}
