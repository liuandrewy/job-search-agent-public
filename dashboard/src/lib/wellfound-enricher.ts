/**
 * Wellfound enricher - Fetches individual job pages to extract full descriptions.
 *
 * The search page __NEXT_DATA__ only contains snippets. This module fetches
 * each job's canonical URL with authenticated cookies, parses the full
 * description from __NEXT_DATA__, and updates the jobs table.
 */

import { supabase } from './supabase'

const REQUEST_HEADERS: Record<string, string> = {
  'User-Agent':
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
  Accept:
    'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
  'Accept-Language': 'en-US,en;q=0.9',
  'Accept-Encoding': 'gzip, deflate, br',
  Connection: 'keep-alive',
  'Upgrade-Insecure-Requests': '1',
  'Sec-Fetch-Dest': 'document',
  'Sec-Fetch-Mode': 'navigate',
  'Sec-Fetch-Site': 'none',
  'Sec-Fetch-User': '?1',
  'Cache-Control': 'max-age=0',
}

const REQUEST_DELAY_MS = 1500
const REQUEST_TIMEOUT_MS = 15000

export interface EnrichProgress {
  enriched: number
  failed: number
  total: number
}

export interface EnrichResult {
  enriched: number
  failed: number
  total: number
  errors: string[]
}

function buildCookieHeader(cookies: Record<string, string>): string {
  return Object.entries(cookies)
    .map(([k, v]) => `${k}=${v}`)
    .join('; ')
}

function stripHtml(html: string): string {
  if (!html) return ''
  return html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

/* eslint-disable @typescript-eslint/no-explicit-any */

/**
 * Extract full job description from a Wellfound job page's __NEXT_DATA__.
 * Returns { description, correctedUrl } or null if not found.
 */
function extractJobDescription(
  html: string
): { description: string; correctedUrl: string | null } | null {
  const match = html.match(
    /<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/
  )
  if (!match) return null

  try {
    const data = JSON.parse(match[1])

    // Check Apollo state for job listing objects
    const apolloState =
      data?.props?.pageProps?.apolloState?.data ??
      data?.props?.pageProps?.apolloState
    if (apolloState && typeof apolloState === 'object') {
      for (const value of Object.values(apolloState) as any[]) {
        if (!value || typeof value !== 'object') continue
        const typename = value.__typename || ''
        if (
          ['JobListing', 'JobListingSearchResult', 'JobListingResult'].includes(
            typename
          )
        ) {
          const desc = value.description || value.descriptionHtml || ''
          if (desc && typeof desc === 'string' && desc.length > 100) {
            // Check for a corrected URL
            let correctedUrl: string | null = null
            const slug = value.slug || ''
            const company = value.startup || value.company
            let companySlug = ''
            if (company && typeof company === 'object') {
              const ref = company.__ref || ''
              // Try to resolve company slug from Apollo state
              if (ref && apolloState[ref]) {
                companySlug = apolloState[ref].slug || ''
              } else {
                companySlug = company.slug || ''
              }
            }
            if (companySlug && slug) {
              correctedUrl = `https://wellfound.com/company/${companySlug}/jobs/${slug}`
            }
            return { description: desc, correctedUrl }
          }
        }
      }
    }

    // Try pageProps.jobListing directly
    const jobListing = data?.props?.pageProps?.jobListing
    if (jobListing) {
      const desc =
        jobListing.description || jobListing.descriptionHtml || ''
      if (desc && typeof desc === 'string' && desc.length > 100) {
        return { description: desc, correctedUrl: null }
      }
    }

    return null
  } catch {
    return null
  }
}

/* eslint-enable @typescript-eslint/no-explicit-any */

/**
 * Enrich Wellfound jobs by fetching their individual pages to extract
 * full descriptions. Updates jobs table with description_full and enriched_at.
 */
export async function enrichWellfoundJobs(
  jobIds: string[],
  cookies: Record<string, string>,
  onProgress?: (p: EnrichProgress) => void | Promise<void>
): Promise<EnrichResult> {
  const result: EnrichResult = {
    enriched: 0,
    failed: 0,
    total: jobIds.length,
    errors: [],
  }

  if (!jobIds.length) return result

  // Fetch job rows to get canonical URLs
  const jobRows: { id: string; canonical_url: string }[] = []
  for (let i = 0; i < jobIds.length; i += 100) {
    const batch = jobIds.slice(i, i + 100)
    const { data } = await supabase
      .from('jobs')
      .select('id, canonical_url')
      .in('id', batch)

    if (data) jobRows.push(...data)
  }

  const cookieHeader = buildCookieHeader(cookies)

  for (let i = 0; i < jobRows.length; i++) {
    const job = jobRows[i]

    // Delay between requests (skip first)
    if (i > 0) await sleep(REQUEST_DELAY_MS)

    // Report progress
    if (onProgress) {
      await onProgress({
        enriched: result.enriched,
        failed: result.failed,
        total: result.total,
      })
    }

    if (!job.canonical_url || !job.canonical_url.startsWith('http')) {
      result.failed++
      result.errors.push(`${job.id}: no valid URL`)
      continue
    }

    try {
      const controller = new AbortController()
      const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

      const res = await fetch(job.canonical_url, {
        headers: {
          ...REQUEST_HEADERS,
          Cookie: cookieHeader,
        },
        signal: controller.signal,
        redirect: 'follow',
      })

      clearTimeout(timeout)

      if (res.status === 403) {
        result.failed++
        result.errors.push('403 Forbidden — cookies may be expired, stopping enrichment')
        break // Stop early on anti-bot
      }

      if (res.status === 404) {
        result.failed++
        result.errors.push(`${job.id}: 404 Not Found`)
        continue
      }

      if (!res.ok) {
        result.failed++
        result.errors.push(`${job.id}: HTTP ${res.status}`)
        continue
      }

      const html = await res.text()
      const extracted = extractJobDescription(html)

      if (!extracted || !extracted.description) {
        result.failed++
        result.errors.push(`${job.id}: no description found in page`)
        continue
      }

      // Build update payload
      const descriptionFull = stripHtml(extracted.description)
      const updatePayload: Record<string, unknown> = {
        description_full: descriptionFull,
        description_html: extracted.description.includes('<')
          ? extracted.description
          : null,
        enriched_at: new Date().toISOString(),
      }

      // If the page reveals a corrected URL different from what we stored, update it
      if (
        extracted.correctedUrl &&
        extracted.correctedUrl !== job.canonical_url
      ) {
        updatePayload.canonical_url = extracted.correctedUrl
      }

      const { error } = await supabase
        .from('jobs')
        .update(updatePayload)
        .eq('id', job.id)

      if (error) {
        result.failed++
        result.errors.push(`${job.id}: DB update failed — ${error.message}`)
      } else {
        result.enriched++
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e)
      result.failed++
      result.errors.push(`${job.id}: ${msg}`)
    }
  }

  return result
}
