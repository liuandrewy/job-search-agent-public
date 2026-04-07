import { supabase } from '@/lib/supabase'
import { NextResponse } from 'next/server'

export async function GET() {
  try {
    const { data, error, count } = await supabase
      .from('jobs')
      .select('canonical_url, title, company_name', { count: 'exact' })
      .eq('source', 'indeed')
      .is('description_full', null)
      .not('role_tier', 'is', null)
      .eq('is_hidden', false)
      .order('first_seen_at', { ascending: false })
      .limit(100)

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    const candidates = (data || []).map(row => {
      const url = new URL(row.canonical_url)
      const jk = url.searchParams.get('jk') || ''
      return { jk, title: row.title, company_name: row.company_name }
    }).filter(c => c.jk)

    return NextResponse.json({ candidates, total: count ?? candidates.length })
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    return NextResponse.json({ error: msg }, { status: 500 })
  }
}
