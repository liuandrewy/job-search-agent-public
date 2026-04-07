import { supabase } from '@/lib/supabase'
import { NextRequest, NextResponse } from 'next/server'

/* eslint-disable @typescript-eslint/no-explicit-any */

async function updateEnrichProgress(progress: Record<string, any>) {
  await supabase.from('source_parameters').upsert(
    {
      source: 'indeed',
      parameter_key: 'enrich_progress',
      parameter_value: progress,
    },
    { onConflict: 'source,parameter_key' }
  )
}

interface Enrichment {
  jk: string
  description: string
  employment_type?: string
  salary?: string
}

export async function POST(request: NextRequest) {
  try {
    const body = await request.json()
    const { enrichments, stats } = body as {
      enrichments: Enrichment[]
      stats: { success: number; fail: number; total: number }
    }

    if (!enrichments || !Array.isArray(enrichments) || enrichments.length === 0) {
      return NextResponse.json({ error: 'No enrichments provided' }, { status: 400 })
    }

    await updateEnrichProgress({
      status: 'ingesting',
      started_at: new Date().toISOString(),
      total: stats?.total ?? enrichments.length,
      success: stats?.success ?? enrichments.length,
      fail: stats?.fail ?? 0,
      updated: 0,
      failed: 0,
    })

    let updated = 0
    let failed = 0
    const errors: string[] = []

    for (const item of enrichments) {
      if (!item.jk || !item.description) {
        failed++
        continue
      }

      const canonicalUrl = `https://www.indeed.com/viewjob?jk=${item.jk}`

      const updateFields: Record<string, any> = {
        description_full: item.description,
        enriched_at: new Date().toISOString(),
      }

      if (item.employment_type) {
        updateFields.employment_type = item.employment_type
      }

      if (item.salary) {
        updateFields.salary_text = item.salary
      }

      const { error } = await supabase
        .from('jobs')
        .update(updateFields)
        .eq('canonical_url', canonicalUrl)

      if (error) {
        failed++
        errors.push(`${item.jk}: ${error.message}`)
      } else {
        updated++
      }
    }

    await updateEnrichProgress({
      status: 'done',
      started_at: new Date().toISOString(),
      completed_at: new Date().toISOString(),
      total: stats?.total ?? enrichments.length,
      success: stats?.success ?? enrichments.length,
      fail: stats?.fail ?? 0,
      updated,
      failed,
      errors: errors.slice(0, 10),
    })

    return NextResponse.json({ success: true, updated, failed })
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    console.error('Indeed enrich-ingest error:', msg)

    await updateEnrichProgress({
      status: 'error',
      error: msg,
      completed_at: new Date().toISOString(),
    }).catch(() => {})

    return NextResponse.json({ error: msg }, { status: 500 })
  }
}
