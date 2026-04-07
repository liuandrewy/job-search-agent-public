import type { SupabaseClient } from '@supabase/supabase-js'
import { classifyJobForStorage } from './job-filters.runtime.js'

type LocationBucket = 'austin' | 'sf_ny' | 'seattle' | 'remote' | null
type SearchTrack = 'strategy_ops' | 'pm_agent_builder' | null
type RoleTier = 'primary' | null

export interface WellfoundClassificationRow {
  id: string
  title: string | null
  location: string | null
  location_bucket: LocationBucket
  passes_title_filter: boolean | null
  search_track: SearchTrack
  role_tier: RoleTier
}

export interface WellfoundBackfillOptions {
  onlyJobIds?: string[]
  pageSize?: number
  source?: string
}

export interface WellfoundBackfillResult {
  scanned: number
  updated: number
  locationBucketFilled: number
  passesTitleFilterFilled: number
  searchTrackFilled: number
  roleTierFilled: number
}

export function buildWellfoundClassificationPatch(
  row: WellfoundClassificationRow
): Partial<WellfoundClassificationRow> | null {
  const classification = classifyJobForStorage(row.title || '', row.location || '')
  const patch: Partial<WellfoundClassificationRow> = {}

  if (row.location_bucket == null && classification.location_bucket != null) {
    patch.location_bucket = classification.location_bucket
  }
  if (row.passes_title_filter == null) {
    patch.passes_title_filter = classification.passes_title_filter
  }
  if (classification.passes_title_filter) {
    if (row.role_tier == null && classification.role_tier != null) {
      patch.role_tier = classification.role_tier
    }
    if (row.search_track == null && classification.search_track != null) {
      patch.search_track = classification.search_track
    }
  }

  return Object.keys(patch).length > 0 ? patch : null
}

async function updateRows(
  supabase: SupabaseClient,
  updates: Array<{ id: string; patch: Partial<WellfoundClassificationRow> }>
): Promise<Pick<WellfoundBackfillResult, 'updated' | 'locationBucketFilled' | 'passesTitleFilterFilled' | 'searchTrackFilled' | 'roleTierFilled'>> {
  const result = {
    updated: 0,
    locationBucketFilled: 0,
    passesTitleFilterFilled: 0,
    searchTrackFilled: 0,
    roleTierFilled: 0,
  }

  for (let i = 0; i < updates.length; i += 25) {
    const chunk = updates.slice(i, i + 25)
    await Promise.all(chunk.map(async ({ id, patch }) => {
      const { error } = await supabase
        .from('jobs')
        .update(patch)
        .eq('id', id)

      if (error) {
        throw new Error(`Wellfound classification backfill update failed for ${id}: ${error.message}`)
      }

      result.updated += 1
      if (patch.location_bucket != null) result.locationBucketFilled += 1
      if (patch.passes_title_filter != null) result.passesTitleFilterFilled += 1
      if (patch.search_track != null) result.searchTrackFilled += 1
      if (patch.role_tier != null) result.roleTierFilled += 1
    }))
  }

  return result
}

async function fetchRowsPage(
  supabase: SupabaseClient,
  source: string,
  from: number,
  pageSize: number
): Promise<WellfoundClassificationRow[]> {
  const { data, error } = await supabase
    .from('jobs')
    .select('id, title, location, location_bucket, passes_title_filter, search_track, role_tier')
    .eq('source', source)
    .range(from, from + pageSize - 1)

  if (error) {
    throw new Error(`Wellfound classification backfill fetch failed: ${error.message}`)
  }

  return (data || []) as WellfoundClassificationRow[]
}

async function fetchRowsByIds(
  supabase: SupabaseClient,
  source: string,
  ids: string[]
): Promise<WellfoundClassificationRow[]> {
  const rows: WellfoundClassificationRow[] = []

  for (let i = 0; i < ids.length; i += 100) {
    const batch = ids.slice(i, i + 100)
    const { data, error } = await supabase
      .from('jobs')
      .select('id, title, location, location_bucket, passes_title_filter, search_track, role_tier')
      .eq('source', source)
      .in('id', batch)

    if (error) {
      throw new Error(`Wellfound classification backfill fetch-by-id failed: ${error.message}`)
    }

    rows.push(...((data || []) as WellfoundClassificationRow[]))
  }

  return rows
}

export async function backfillWellfoundClassification(
  supabase: SupabaseClient,
  options: WellfoundBackfillOptions = {}
): Promise<WellfoundBackfillResult> {
  const source = options.source || 'wellfound'
  const pageSize = options.pageSize || 500
  const rows = options.onlyJobIds?.length
    ? await fetchRowsByIds(supabase, source, options.onlyJobIds)
    : await (async () => {
        const allRows: WellfoundClassificationRow[] = []
        for (let from = 0; ; from += pageSize) {
          const page = await fetchRowsPage(supabase, source, from, pageSize)
          if (page.length === 0) break
          allRows.push(...page)
        }
        return allRows
      })()

  const updates = rows
    .map((row) => {
      const patch = buildWellfoundClassificationPatch(row)
      return patch ? { id: row.id, patch } : null
    })
    .filter((row): row is { id: string; patch: Partial<WellfoundClassificationRow> } => row !== null)

  const updateResult = await updateRows(supabase, updates)

  return {
    scanned: rows.length,
    ...updateResult,
  }
}
