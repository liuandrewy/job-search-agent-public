import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createClient } from '@supabase/supabase-js'
import { backfillWellfoundClassification } from '../src/lib/wellfound-classification.ts'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const DASHBOARD_ROOT = path.resolve(__dirname, '..')
const REPO_ROOT = path.resolve(DASHBOARD_ROOT, '..')
const DEFAULT_CANARY_ID = '578fcd56-06ef-46f8-aa7d-abec1252c5fc'

function loadEnvFile(filePath) {
  if (!fs.existsSync(filePath)) return

  for (const line of fs.readFileSync(filePath, 'utf8').split(/\r?\n/)) {
    if (!line || line.trim().startsWith('#')) continue
    const idx = line.indexOf('=')
    if (idx === -1) continue
    const key = line.slice(0, idx).trim()
    const value = line.slice(idx + 1)
    if (!(key in process.env)) process.env[key] = value
  }
}

function getClient() {
  loadEnvFile(path.join(DASHBOARD_ROOT, '.env.local'))
  loadEnvFile(path.join(REPO_ROOT, '.env'))

  const url = process.env.SUPABASE_URL
  const key = process.env.SUPABASE_SERVICE_KEY
  if (!url || !key) {
    throw new Error('Missing SUPABASE_URL or SUPABASE_SERVICE_KEY')
  }

  return createClient(url, key)
}

function summarize(row) {
  return {
    id: row.id,
    role_tier: row.role_tier,
    passes_title_filter: row.passes_title_filter,
    location_bucket: row.location_bucket,
    search_track: row.search_track,
  }
}

async function readCanary(supabase, canaryId) {
  const { data, error } = await supabase
    .from('jobs')
    .select('id, role_tier, passes_title_filter, location_bucket, search_track')
    .eq('id', canaryId)
    .single()

  if (error || !data) {
    throw new Error(`Failed to read canary row ${canaryId}: ${error?.message || 'not found'}`)
  }

  return data
}

async function updateCanary(supabase, canaryId, payload) {
  const { error } = await supabase
    .from('jobs')
    .update(payload)
    .eq('id', canaryId)

  if (error) {
    throw new Error(`Failed to update canary row ${canaryId}: ${error.message}`)
  }
}

function matchesExpected(current, expected) {
  return (
    current.role_tier === expected.role_tier &&
    current.passes_title_filter === expected.passes_title_filter &&
    current.location_bucket === expected.location_bucket &&
    current.search_track === expected.search_track
  )
}

async function main() {
  const canaryId = process.argv[2] || DEFAULT_CANARY_ID
  const supabase = getClient()
  const original = await readCanary(supabase, canaryId)
  let success = false

  try {
    console.log('canary_before', JSON.stringify(summarize(original)))

    await updateCanary(supabase, canaryId, {
      role_tier: null,
      passes_title_filter: null,
      location_bucket: null,
      search_track: null,
    })

    const nulled = await readCanary(supabase, canaryId)
    console.log('canary_nulled', JSON.stringify(summarize(nulled)))

    const result = await backfillWellfoundClassification(supabase, {
      onlyJobIds: [canaryId],
    })
    console.log('backfill_result', JSON.stringify(result))

    const restored = await readCanary(supabase, canaryId)
    console.log('canary_after', JSON.stringify(summarize(restored)))

    if (!matchesExpected(restored, original)) {
      throw new Error('Canary row did not restore to the original classification fields')
    }

    success = true
    console.log(JSON.stringify({ success: true, canaryId }))
  } finally {
    if (!success) {
      const current = await readCanary(supabase, canaryId)
      if (!matchesExpected(current, original)) {
        await updateCanary(supabase, canaryId, {
          role_tier: original.role_tier,
          passes_title_filter: original.passes_title_filter,
          location_bucket: original.location_bucket,
          search_track: original.search_track,
        })
        const restored = await readCanary(supabase, canaryId)
        console.log('canary_restored_after_failure', JSON.stringify(summarize(restored)))
      }
    }
  }
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error))
  process.exit(1)
})
