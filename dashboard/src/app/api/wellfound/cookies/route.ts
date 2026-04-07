import { supabase } from '@/lib/supabase'
import { validateWellfoundCookies } from '@/lib/wellfound-scraper'
import { NextRequest, NextResponse } from 'next/server'

export async function POST(request: NextRequest) {
  try {
    const body = await request.json()
    const { cookies_json } = body

    if (!cookies_json || typeof cookies_json !== 'string') {
      return NextResponse.json(
        { saved: false, error: 'cookies_json must be a string' },
        { status: 400 }
      )
    }

    // Parse input — accept either JSON object or raw cookie header string
    let parsed: Record<string, string>
    const trimmed = cookies_json.trim()

    if (trimmed.startsWith('{')) {
      // JSON format: {"name": "value", ...}
      try {
        parsed = JSON.parse(trimmed)
      } catch {
        return NextResponse.json(
          { saved: false, error: 'Invalid JSON' },
          { status: 400 }
        )
      }
    } else {
      // Raw cookie header format: name=value; name2=value2; ...
      parsed = {}
      for (const pair of trimmed.split(/;\s*/)) {
        const eqIdx = pair.indexOf('=')
        if (eqIdx > 0) {
          const key = pair.slice(0, eqIdx).trim()
          const val = pair.slice(eqIdx + 1).trim()
          if (key) parsed[key] = val
        }
      }
    }

    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || Object.keys(parsed).length === 0) {
      return NextResponse.json(
        { saved: false, error: 'Could not parse any cookies from input' },
        { status: 400 }
      )
    }

    // Validate cookies against Wellfound
    const validation = await validateWellfoundCookies(parsed)
    if (!validation.valid) {
      return NextResponse.json({
        saved: false,
        error: `Cookie validation failed: ${validation.reason}`,
      })
    }

    // Upsert to source_parameters
    // First check if the row exists
    const { data: existing } = await supabase
      .from('source_parameters')
      .select('id')
      .eq('source', 'wellfound')
      .eq('parameter_key', 'cookies_json')
      .single()

    if (existing) {
      // Update existing row
      const { error } = await supabase
        .from('source_parameters')
        .update({
          parameter_value: parsed,
          updated_at: new Date().toISOString(),
          updated_by: 'dashboard',
        })
        .eq('id', existing.id)

      if (error) {
        return NextResponse.json(
          { saved: false, error: error.message },
          { status: 500 }
        )
      }
    } else {
      // Insert new row
      const { error } = await supabase
        .from('source_parameters')
        .insert({
          source: 'wellfound',
          parameter_key: 'cookies_json',
          parameter_value: parsed,
          description: 'Wellfound session cookies for authenticated scraping',
          updated_by: 'dashboard',
        })

      if (error) {
        return NextResponse.json(
          { saved: false, error: error.message },
          { status: 500 }
        )
      }
    }

    return NextResponse.json({ saved: true })
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    return NextResponse.json({ saved: false, error: msg }, { status: 500 })
  }
}
