import { supabase } from '@/lib/supabase'
import { validateIndeedCookies } from '@/lib/indeed-scraper'
import { NextResponse } from 'next/server'

export async function POST() {
  try {
    // Read cookies from source_parameters table
    const { data, error } = await supabase
      .from('source_parameters')
      .select('parameter_value')
      .eq('source', 'indeed')
      .eq('parameter_key', 'cookies_json')
      .single()

    if (error || !data) {
      return NextResponse.json({ valid: false, reason: 'no_cookies' })
    }

    let cookies = data.parameter_value
    // Handle double-serialized JSON
    if (typeof cookies === 'string') {
      try {
        cookies = JSON.parse(cookies)
      } catch {
        return NextResponse.json({ valid: false, reason: 'invalid_json' })
      }
    }

    if (!cookies || typeof cookies !== 'object' || Object.keys(cookies).length === 0) {
      return NextResponse.json({ valid: false, reason: 'no_cookies' })
    }

    const result = await validateIndeedCookies(cookies as Record<string, string>)
    return NextResponse.json(result)
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    return NextResponse.json({ valid: false, reason: msg }, { status: 500 })
  }
}
