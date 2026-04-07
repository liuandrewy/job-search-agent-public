/**
 * Wellfound scraper - TypeScript port of src/discovery/wellfound.py
 *
 * Fetches job listings from Wellfound search pages using authenticated cookies.
 * Parses __NEXT_DATA__ Apollo state to extract job and company data.
 */

// Search paths to scrape
// S&O roles + Agent PM roles across Austin, Remote, SF, and NY
const SEARCH_PATHS = [
  // S&O roles — Austin
  '/role/l/strategy-operations/austin',
  '/role/l/operations/austin',
  '/role/l/business-operations/austin',
  '/role/l/chief-of-staff/austin',
  // S&O roles — Remote (US-wide)
  '/role/l/strategy-operations/united-states',
  '/role/l/chief-of-staff/united-states',
  '/role/l/business-operations/united-states',
  // S&O roles — San Francisco
  '/role/l/strategy-operations/san-francisco',
  '/role/l/operations/san-francisco',
  '/role/l/business-operations/san-francisco',
  '/role/l/chief-of-staff/san-francisco',
  // S&O roles — New York
  '/role/l/strategy-operations/new-york',
  '/role/l/operations/new-york',
  '/role/l/business-operations/new-york',
  '/role/l/chief-of-staff/new-york',
  // Agent PM roles — Austin
  '/role/l/product-manager/austin',
  // Agent PM roles — Remote (US-wide)
  '/role/l/product-manager/united-states',
  // Agent PM roles — San Francisco
  '/role/l/product-manager/san-francisco',
  // Agent PM roles — New York
  '/role/l/product-manager/new-york',
]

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

const REQUEST_DELAY_MS = 3000
const REQUEST_TIMEOUT_MS = 15000

export interface WellfoundJob {
  source: string
  title: string
  company_name: string
  location: string
  canonical_url: string
  description_snippet: string
  description_full: string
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
  jobs: WellfoundJob[]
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

function toISOTimestamp(value: unknown): string | null {
  if (!value) return null
  if (typeof value === 'string' && value.includes('T')) return value // already ISO
  const num = Number(value)
  if (!isFinite(num)) return null
  // Epoch seconds → ms. Values > 1e12 are already ms.
  const ms = num > 1e12 ? num : num * 1000
  return new Date(ms).toISOString()
}

/**
 * Main scraper function. Fetches all search pages with delays.
 */
export async function scrapeWellfound(
  cookies: Record<string, string>,
  onProgress?: (p: ScrapeProgress) => void | Promise<void>
): Promise<ScrapeResult> {
  const allJobs: WellfoundJob[] = []
  const seenUrls = new Set<string>()
  const errors: string[] = []
  let pagesFetched = 0

  let blocked = false
  for (let i = 0; i < SEARCH_PATHS.length && !blocked; i++) {
    for (let page = 1; ; page++) {
      if (pagesFetched > 0) {
        await sleep(REQUEST_DELAY_MS)
      }

      // Report progress before each fetch
      if (onProgress) {
        await onProgress({
          paths_completed: i,
          total_paths: SEARCH_PATHS.length,
          current_path: SEARCH_PATHS[i],
          current_page: page,
          pages_fetched: pagesFetched,
          jobs_found: allJobs.length,
        })
      }

      const url =
        page === 1
          ? `https://wellfound.com${SEARCH_PATHS[i]}`
          : `https://wellfound.com${SEARCH_PATHS[i]}?page=${page}`

      try {
        const jobs = await fetchSearchPage(url, cookies)
        pagesFetched++

        if (jobs.length === 0) break // no more results for this path

        // Count genuinely new jobs on this page
        let newOnPage = 0
        for (const job of jobs) {
          if (job.canonical_url && !seenUrls.has(job.canonical_url)) {
            seenUrls.add(job.canonical_url)
            allJobs.push(job)
            newOnPage++
          }
        }

        // If every job on this page was a duplicate, we've hit the end
        if (newOnPage === 0) break
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : String(e)
        errors.push(`${SEARCH_PATHS[i]} p${page}: ${msg}`)

        // Stop on 403 (blocked)
        if (msg.includes('403')) {
          errors.push('Blocked by anti-bot protection, stopping.')
          blocked = true
        }
        break // move to next search path on any error
      }
    }
  }

  return { jobs: allJobs, pages_fetched: pagesFetched, errors }
}

async function fetchSearchPage(
  url: string,
  cookies: Record<string, string>
): Promise<WellfoundJob[]> {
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
    return extractFromNextData(html)
  } finally {
    clearTimeout(timeout)
  }
}

function extractFromNextData(html: string): WellfoundJob[] {
  // Use regex instead of a DOM parser (we're in Node, no need for BeautifulSoup equivalent)
  const match = html.match(
    /<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/
  )
  if (!match) return []

  try {
    const data = JSON.parse(match[1])

    // Try Apollo state path
    const apolloState =
      data?.props?.pageProps?.apolloState?.data ??
      data?.props?.pageProps?.apolloState
    if (apolloState && typeof apolloState === 'object') {
      return parseApolloState(apolloState)
    }

    // Try direct job listings path
    const jobListings = data?.props?.pageProps?.jobListings
    if (Array.isArray(jobListings)) {
      return jobListings
        .map((j: Record<string, unknown>) => transformDirectJob(j))
        .filter((j): j is WellfoundJob => j !== null)
    }

    // Try seoLandingPage path
    const seoJobs = data?.props?.pageProps?.seoLandingPage?.jobListings
    if (Array.isArray(seoJobs)) {
      return seoJobs
        .map((j: Record<string, unknown>) => transformDirectJob(j))
        .filter((j): j is WellfoundJob => j !== null)
    }

    return []
  } catch {
    return []
  }
}

/* eslint-disable @typescript-eslint/no-explicit-any */

function parseApolloState(state: Record<string, any>): WellfoundJob[] {
  const jobEntries: Record<string, any> = {}
  const companyEntries: Record<string, any> = {}

  for (const [key, value] of Object.entries(state)) {
    if (!value || typeof value !== 'object') continue
    const typename = value.__typename || ''

    if (['JobListing', 'JobListingSearchResult', 'JobListingResult'].includes(typename)) {
      jobEntries[key] = value
    } else if (['Startup', 'StartupResult', 'Company'].includes(typename)) {
      companyEntries[key] = value
    }
  }

  // Build reverse map: job cache key → company data
  // The Apollo state is startup-centric: StartupResult.highlightedJobListings
  // contains __ref pointers to JobListingSearchResult entries, but jobs have
  // NO back-reference to their parent company.
  const jobKeyToCompany: Record<string, any> = {}
  for (const [, company] of Object.entries(companyEntries)) {
    const listings = company.highlightedJobListings || company.jobListings || []
    if (Array.isArray(listings)) {
      for (const ref of listings) {
        const refKey = ref?.__ref
        if (refKey) {
          jobKeyToCompany[refKey] = company
        }
      }
    }
  }

  const jobs: WellfoundJob[] = []
  for (const [key, jobData] of Object.entries(jobEntries)) {
    try {
      // Pass the resolved company directly from the reverse map
      const company = jobKeyToCompany[key] || null
      const job = transformApolloJob(jobData, company)
      if (job && job.title) jobs.push(job)
    } catch {
      // skip malformed entries
    }
  }

  return jobs
}

function transformApolloJob(
  jobData: Record<string, any>,
  resolvedCompany: Record<string, any> | null
): WellfoundJob | null {
  const title = jobData.title || jobData.jobTitle || ''
  if (!title) return null

  // Company comes from the reverse map (startup→job refs)
  const companyName = resolvedCompany?.name || ''
  const companySlug = resolvedCompany?.slug || ''

  // Location
  let location = jobData.locationNames || jobData.location || ''
  if (Array.isArray(location)) {
    location = location.join(', ')
  } else if (typeof location === 'object' && location !== null) {
    location = location.name || ''
  }
  const remote = jobData.remote || false
  if (remote && location && !String(location).toLowerCase().includes('remote')) {
    location = location ? `${location} (Remote)` : 'Remote'
  }

  // URL — prefer direct URL fields, then company/slug construction
  const slug = jobData.slug || ''
  const jobId = jobData.id || ''
  let canonicalUrl = ''
  const directUrl = jobData.url || jobData.jobUrl || jobData.listingUrl || jobData.jobListingUrl || ''
  if (directUrl && typeof directUrl === 'string' && directUrl.startsWith('http')) {
    canonicalUrl = directUrl
  } else if (companySlug && slug) {
    canonicalUrl = `https://wellfound.com/company/${companySlug}/jobs/${slug}`
  } else if (companySlug && jobId) {
    canonicalUrl = `https://wellfound.com/company/${companySlug}/jobs/${jobId}`
  }

  // Skip jobs without a valid canonical URL — /jobs/{slug} doesn't exist on Wellfound
  if (!canonicalUrl) return null

  // Description — store full text, snippet is just for display
  const rawDesc = jobData.description || jobData.descriptionSnippet || ''
  const fullText = stripHtml(String(rawDesc))
  const descriptionSnippet = fullText.slice(0, 500)
  const descriptionHtml =
    typeof rawDesc === 'string' && rawDesc.includes('<') ? rawDesc : ''

  // Compensation
  let salaryMin: number | null = null
  let salaryMax: number | null = null
  let salaryText: string | null = null
  const compensation = jobData.compensation || jobData.salary
  if (typeof compensation === 'string') {
    salaryText = compensation
  } else if (compensation && typeof compensation === 'object') {
    salaryMin = compensation.min || compensation.minAmount || null
    salaryMax = compensation.max || compensation.maxAmount || null
    salaryText = compensation.formattedString || compensation.text || null
    if (salaryMin) salaryMin = Number(salaryMin)
    if (salaryMax) salaryMax = Number(salaryMax)
  }

  return {
    source: 'wellfound',
    title,
    company_name: companyName,
    location: String(location || ''),
    canonical_url: canonicalUrl,
    description_snippet: descriptionSnippet,
    description_full: fullText,
    description_html: descriptionHtml,
    department: '',
    posted_at: toISOTimestamp(jobData.liveStartAt || jobData.postedAt),
    salary_min: salaryMin,
    salary_max: salaryMax,
    salary_currency: salaryMin || salaryMax ? 'USD' : null,
    salary_text: salaryText,
    is_remote: Boolean(remote) || String(location).toLowerCase().includes('remote'),
  }
}

function transformDirectJob(
  jobData: Record<string, any>
): WellfoundJob | null {
  const title = jobData.title || jobData.jobTitle || ''
  if (!title) return null

  const company = jobData.startup || jobData.company || {}
  const companyName = typeof company === 'object' ? company.name || '' : String(company || '')
  const companySlug = typeof company === 'object' ? company.slug || '' : ''

  let location = jobData.locationNames || jobData.location || ''
  if (Array.isArray(location)) location = location.join(', ')
  const remote = jobData.remote || false
  if (remote && !String(location).toLowerCase().includes('remote')) {
    location = location ? `${location} (Remote)` : 'Remote'
  }

  const slug = jobData.slug || ''
  const jobId = jobData.id || ''
  let canonicalUrl = ''
  const directUrl = jobData.url || jobData.jobUrl || jobData.listingUrl || jobData.jobListingUrl || ''
  if (directUrl && typeof directUrl === 'string' && directUrl.startsWith('http')) {
    canonicalUrl = directUrl
  } else if (companySlug && slug) {
    canonicalUrl = `https://wellfound.com/company/${companySlug}/jobs/${slug}`
  } else if (companySlug && jobId) {
    canonicalUrl = `https://wellfound.com/company/${companySlug}/jobs/${jobId}`
  }

  // Skip jobs without a valid canonical URL
  if (!canonicalUrl) return null

  const rawDesc = jobData.description || jobData.descriptionSnippet || ''
  const fullText = stripHtml(String(rawDesc))
  const descriptionSnippet = fullText.slice(0, 500)

  let salaryMin: number | null = null
  let salaryMax: number | null = null
  let salaryText: string | null = null
  const compensation = jobData.compensation || jobData.salary
  if (typeof compensation === 'string') {
    salaryText = compensation
  } else if (compensation && typeof compensation === 'object') {
    salaryMin = compensation.min || compensation.minAmount || null
    salaryMax = compensation.max || compensation.maxAmount || null
    salaryText = compensation.formattedString || null
    if (salaryMin) salaryMin = Number(salaryMin)
    if (salaryMax) salaryMax = Number(salaryMax)
  }

  return {
    source: 'wellfound',
    title,
    company_name: companyName,
    location: String(location || ''),
    canonical_url: canonicalUrl,
    description_snippet: descriptionSnippet,
    description_full: fullText,
    description_html: '',
    department: '',
    posted_at: toISOTimestamp(jobData.liveStartAt || jobData.postedAt),
    salary_min: salaryMin,
    salary_max: salaryMax,
    salary_currency: salaryMin || salaryMax ? 'USD' : null,
    salary_text: salaryText,
    is_remote: Boolean(remote) || String(location).toLowerCase().includes('remote'),
  }
}

/* eslint-enable @typescript-eslint/no-explicit-any */

/**
 * Validate cookies by making a test request. Returns true if cookies work.
 */
export async function validateWellfoundCookies(
  cookies: Record<string, string>
): Promise<{ valid: boolean; reason?: string }> {
  try {
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

    const res = await fetch(
      'https://wellfound.com/role/l/strategy-operations/austin',
      {
        headers: {
          ...REQUEST_HEADERS,
          Cookie: buildCookieHeader(cookies),
        },
        signal: controller.signal,
      }
    )

    clearTimeout(timeout)

    if (res.status !== 200) {
      return { valid: false, reason: `HTTP ${res.status}` }
    }

    const html = await res.text()
    if (!html.includes('__NEXT_DATA__')) {
      return { valid: false, reason: 'expired' }
    }

    return { valid: true }
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : String(e)
    return { valid: false, reason: msg }
  }
}
