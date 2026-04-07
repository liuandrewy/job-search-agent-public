/**
 * Indeed scraper - TypeScript port of src/discovery/indeed_http.py
 *
 * Fetches job listings from Indeed search pages using authenticated cookies.
 * Parses HTML with node-html-parser to extract job cards.
 */

import { parse as parseHTML } from 'node-html-parser'

// Default search queries — aligned with discovery sprint target profile
// SYNC: Keep in sync with src/discovery/indeed_http.py DEFAULT_QUERIES
const SEARCH_QUERIES = [
  // Core S&O
  'strategy and operations',
  'chief of staff',
  'bizops',
  'strategic initiatives',
  'corporate strategy',
  'business operations manager',

  // Adjacent S&O
  'program manager operations',
  'general manager tech',
  'strategic finance manager',
  'corporate development',
  'business transformation manager',

  // Marketplace / Platform
  'marketplace operations',
  'pricing strategy manager',

  // VC/PE
  'operating partner',
  'portfolio operations',

  // AI / Agent PM
  'product manager AI',
  'AI operations manager',
  'automation manager',
]

const LOCATION = 'Austin, TX'
const PAGES_PER_QUERY = 2
const FROMAGE = 14 // last 14 days

const REQUEST_HEADERS: Record<string, string> = {
  'User-Agent':
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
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
}

const REQUEST_DELAY_MS = 7000
const REQUEST_TIMEOUT_MS = 30000

const BLOCK_MARKERS = ['unusual traffic', 'verify you are human', 'please verify', 'captcha']

export interface IndeedJob {
  source: string
  title: string
  company_name: string
  location: string
  canonical_url: string
  description_snippet: string
  description_html: string
  department: string
  posted_at: string | null
  salary_min: number | null
  salary_max: number | null
  salary_currency: string | null
  salary_text: string | null
  is_remote: boolean
}

export interface ScrapeProgress {
  paths_completed: number
  total_paths: number
  current_path: string
  current_page: number
  pages_fetched: number
  jobs_found: number
}

export interface ScrapeResult {
  jobs: IndeedJob[]
  pages_fetched: number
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

function buildSearchUrl(query: string, start: number): string {
  const params = new URLSearchParams({
    q: query,
    l: LOCATION,
    start: String(start),
    fromage: String(FROMAGE),
  })
  return `https://www.indeed.com/jobs?${params.toString()}`
}

// --- Salary parser (ported from src/discovery/salary_parser.py) ---

const INTERVAL_MULTIPLIERS: Record<string, number> = {
  yearly: 1, year: 1, annual: 1, annually: 1,
  monthly: 12, month: 12,
  weekly: 52, week: 52,
  hourly: 2080, hour: 2080, hr: 2080,
}

export function parseSalaryText(text: string): {
  salary_min: number | null
  salary_max: number | null
  salary_currency: string
  salary_text: string
} {
  const result = {
    salary_min: null as number | null,
    salary_max: null as number | null,
    salary_currency: 'USD',
    salary_text: text.trim(),
  }

  const textLower = text.toLowerCase()

  // Detect interval
  let interval = 'yearly'
  for (const key of Object.keys(INTERVAL_MULTIPLIERS)) {
    if (textLower.includes(key)) {
      interval = key
      break
    }
  }
  const multiplier = INTERVAL_MULTIPLIERS[interval] ?? 1

  // Extract numbers: $120,000 or $120k or 120000
  const pattern = /[\$€£]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*[kK]?/g
  const matches: string[] = []
  let m
  while ((m = pattern.exec(text)) !== null) {
    matches.push(m[1])
  }

  if (matches.length > 0) {
    const values: number[] = []
    for (const match of matches) {
      const numStr = match.replace(/,/g, '')
      let val = parseFloat(numStr)
      if (isNaN(val)) continue

      // Check for k suffix near this number
      const kRegex = new RegExp(`${match.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*[kK]`)
      if (kRegex.test(text)) {
        val *= 1000
      } else if (val < 500 && interval === 'yearly') {
        if (textLower.includes('/hr') || textLower.includes('per hour') || textLower.includes('hourly')) {
          // Override multiplier for hourly
          values.push(Math.round(val * 2080))
          continue
        }
      }
      values.push(Math.round(val * multiplier))
    }

    if (values.length >= 2) {
      result.salary_min = Math.min(values[0], values[1])
      result.salary_max = Math.max(values[0], values[1])
    } else if (values.length === 1) {
      result.salary_min = values[0]
      result.salary_max = values[0]
    }
  }

  return result
}

// --- Main scraper ---

export async function scrapeIndeed(
  cookies: Record<string, string>,
  onProgress?: (p: ScrapeProgress) => void | Promise<void>
): Promise<ScrapeResult> {
  const allJobs: IndeedJob[] = []
  const seenKeys = new Set<string>()
  const errors: string[] = []
  let pagesFetched = 0

  let blocked = false
  for (let qi = 0; qi < SEARCH_QUERIES.length && !blocked; qi++) {
    for (let page = 0; page < PAGES_PER_QUERY; page++) {
      if (pagesFetched > 0) {
        await sleep(REQUEST_DELAY_MS)
      }

      // Report progress
      if (onProgress) {
        await onProgress({
          paths_completed: qi,
          total_paths: SEARCH_QUERIES.length,
          current_path: SEARCH_QUERIES[qi],
          current_page: page + 1,
          pages_fetched: pagesFetched,
          jobs_found: allJobs.length,
        })
      }

      const start = page * 10
      const url = buildSearchUrl(SEARCH_QUERIES[qi], start)

      try {
        const jobs = await fetchSearchPage(url, cookies)
        pagesFetched++

        if (jobs.length === 0) break // no more results

        let newOnPage = 0
        for (const job of jobs) {
          // Dedup by job key extracted from canonical_url
          const key = job.canonical_url
          if (key && !seenKeys.has(key)) {
            seenKeys.add(key)
            allJobs.push(job)
            newOnPage++
          }
        }

        if (newOnPage === 0) break
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : String(e)
        errors.push(`${SEARCH_QUERIES[qi]} p${page + 1}: ${msg}`)

        if (msg.includes('403') || msg.includes('blocked')) {
          errors.push('Blocked by anti-bot protection, stopping.')
          blocked = true
        }
        break
      }
    }
  }

  return { jobs: allJobs, pages_fetched: pagesFetched, errors }
}

async function fetchSearchPage(
  url: string,
  cookies: Record<string, string>
): Promise<IndeedJob[]> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  try {
    const res = await fetch(url, {
      headers: {
        ...REQUEST_HEADERS,
        Cookie: buildCookieHeader(cookies),
      },
      signal: controller.signal,
    })

    if (res.status === 403) {
      throw new Error(`403 Forbidden: ${url}`)
    }
    if (res.status === 404) {
      return []
    }
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}: ${url}`)
    }

    const html = await res.text()
    const htmlLower = html.toLowerCase()

    // Check for bot detection
    for (const marker of BLOCK_MARKERS) {
      if (htmlLower.includes(marker)) {
        throw new Error(`blocked: '${marker}' found in response`)
      }
    }

    return extractJobsFromHtml(html)
  } finally {
    clearTimeout(timeout)
  }
}

function extractJobsFromHtml(html: string): IndeedJob[] {
  const root = parseHTML(html)
  const jobs: IndeedJob[] = []

  // Try multiple selectors for job cards (same as Python)
  let cards = root.querySelectorAll('div.job_seen_beacon')
  if (cards.length === 0) {
    cards = root.querySelectorAll('[data-jk]')
  }

  for (const card of cards) {
    const job = extractJobFromCard(card)
    if (job && job.title && job.canonical_url) {
      jobs.push(job)
    }
  }

  return jobs
}

/* eslint-disable @typescript-eslint/no-explicit-any */

function extractJobFromCard(card: any): IndeedJob | null {
  // Job key (ID)
  const jkElem = card.querySelector('[data-jk]')
  const jobKey = jkElem?.getAttribute('data-jk') || card.getAttribute('data-jk')

  // Title — multiple selector fallbacks (matches Python)
  let title: string | null = null
  const titleElem1 = card.querySelector('h2.jobTitle span[title]')
  if (titleElem1) {
    title = titleElem1.getAttribute('title')
  }
  if (!title) {
    const titleElem2 = card.querySelector('h2.jobTitle a, a.jcs-JobTitle, [data-testid="jobTitle"]')
    if (titleElem2) {
      title = titleElem2.text?.trim() || null
    }
  }
  if (!title) {
    const titleElem3 = card.querySelector('h2 a span, h2 span')
    if (titleElem3) {
      title = titleElem3.text?.trim() || null
    }
  }

  // Company name
  let company = 'Unknown'
  const companyElem = card.querySelector('[data-testid="company-name"], span.companyName')
  if (companyElem) {
    company = companyElem.text?.trim() || 'Unknown'
  } else {
    const companyElem2 = card.querySelector('.companyName, .company_location span')
    if (companyElem2) {
      company = companyElem2.text?.trim() || 'Unknown'
    }
  }

  // Location
  let location = ''
  const locationElem = card.querySelector('[data-testid="text-location"], div.companyLocation')
  if (locationElem) {
    location = locationElem.text?.trim() || ''
  }

  // Salary
  let salaryText: string | null = null
  const salaryElem = card.querySelector(
    '.salary-snippet-container, .salaryOnly, [data-testid="attribute_snippet_testid"], .metadata.salary-snippet-container'
  )
  if (salaryElem) {
    salaryText = salaryElem.text?.trim() || null
  }

  // Snippet
  let snippet = ''
  const snippetElem = card.querySelector('.job-snippet, .underShelfFooter ul')
  if (snippetElem) {
    snippet = snippetElem.text?.trim() || ''
  }

  // Build canonical URL
  const canonicalUrl = jobKey ? `https://www.indeed.com/viewjob?jk=${jobKey}` : ''

  if (!title || !canonicalUrl) return null

  // Parse salary
  const salaryData = salaryText ? parseSalaryText(salaryText) : null

  // Detect remote
  const locationLower = location.toLowerCase()
  const isRemote = locationLower.includes('remote') || locationLower.includes('work from home')

  return {
    source: 'indeed',
    title: title.trim(),
    company_name: company,
    location,
    canonical_url: canonicalUrl,
    description_snippet: snippet.slice(0, 500),
    description_html: '',
    department: '',
    posted_at: null,
    salary_min: salaryData?.salary_min ?? null,
    salary_max: salaryData?.salary_max ?? null,
    salary_currency: salaryData ? 'USD' : null,
    salary_text: salaryText,
    is_remote: isRemote,
  }
}

/* eslint-enable @typescript-eslint/no-explicit-any */

/**
 * Validate cookies by checking structure (not a live request).
 *
 * Cloudflare ties cf_clearance to the originating browser's IP/TLS fingerprint,
 * so a server-side validation request will always 403. Instead we just check
 * that the cookie object has the right shape and contains useful keys.
 * Real validation happens on the first scrape page — if cookies are bad the
 * scraper will fail fast and surface the error in the modal.
 */
export async function validateIndeedCookies(
  cookies: Record<string, string>
): Promise<{ valid: boolean; reason?: string }> {
  if (!cookies || typeof cookies !== 'object' || Object.keys(cookies).length === 0) {
    return { valid: false, reason: 'no cookies provided' }
  }

  // Must have at least 2 cookies to be plausible
  if (Object.keys(cookies).length < 2) {
    return { valid: false, reason: 'too few cookies — expected at least 2' }
  }

  return { valid: true }
}
