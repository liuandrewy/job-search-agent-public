/**
 * Job title filtering and classification for Indeed ingestion.
 *
 * SYNC: These filter lists are ported from src/processing/filters.py.
 * When updating one, update the other in the same commit.
 */

// ============================================================================
// PASS 1: Title substrings to EXCLUDE (case-insensitive substring match)
// ============================================================================
const EXCLUDE_TITLE_SUBSTRINGS = [
  // Engineering / Technical
  'engineer', 'developer', 'architect', 'designer', 'devops', 'sre', 'qa', 'test',
  'frontend', 'backend', 'full stack', 'fullstack', 'ios', 'android',
  'data scientist', 'data analyst', 'machine learning', 'ml engineer', 'ai engineer',
  'security analyst', 'security engineer', 'cybersecurity',
  'network engineer', 'systems administrator', 'sysadmin', 'dba', 'database administrator',
  'product designer', 'ui/ux', 'ux researcher', 'graphic design', 'visual design',
  'scrum master', 'agile coach',

  // Recruiting / HR / People Ops
  'recruiter', 'recruiting', 'talent acquisition', 'sourcing',
  'people ops', 'people operations', 'hr ops',

  // Sales / BD
  'sales', 'account executive', 'account manager', 'business development', 'bdr', 'sdr',

  // Marketing
  'marketing', 'content', 'seo', 'sem', 'social media', 'copywriter', 'brand',

  // Support / Customer
  'support', 'customer service', 'customer success', 'help desk',
  'community manager', 'community specialist',

  // Legal / Compliance
  'compliance', 'legal', 'counsel', 'paralegal', 'attorney',

  // Finance / Accounting
  'accounting', 'accountant', 'bookkeeper', 'payroll', 'tax',

  // Healthcare
  'nurse', 'physician', 'therapist', 'clinician', 'pharmacist', 'dental',

  // Trades / Manual
  'mechanic', 'technician', 'electrician', 'plumber', 'hvac', 'welder',
  'driver', 'warehouse', 'forklift', 'shipping', 'receiving',

  // Junior / Entry-level / Internship
  'intern', 'internship', 'entry level', 'junior',

  // Seniority / Function mismatch (data-verified 88-100% fail rate)
  'associate', 'coordinator', 'specialist', 'supervisor',
  'analyst', 'executive assistant', 'instructor',
  'construction', 'inventory', 'category manager',

  // Research / Science
  'research', 'researcher', 'scientist',

  // Training / Education
  'training', 'trainer', 'education', 'fluency',

  // Healthcare / Clinical
  'clinical', 'medical',

  // Media / Creative
  'communications', 'creative', 'editor', 'video',

  // Industry-specific
  'manufacturing', 'production', 'real estate', 'insurance', 'loan',
  'supply chain', 'procurement', 'regulatory', 'reliability',

  // Misc function mismatch
  'representative', 'assistant', 'expert', 'demand', 'advanced',
]

// ============================================================================
// Inclusion keywords — used to RESCUE excluded titles, not as a gate
// ============================================================================
const INCLUDE_TITLE_SUBSTRINGS = [
  'strategy', 'operations', 'bizops', 'biz ops', 's&o', 'chief of staff',
  'strategic', 'general manager', 'program manager',
  'business operations', 'corporate development', 'corp dev',
  'planning', 'transformation', 'initiatives', 'special projects',
  'head of', 'director of ops', 'vp operations',

  // VC/PE operating roles
  'operating partner', 'portfolio operations', 'portfolio strategy',
  'entrepreneur in residence', 'venture operations', 'value creation',

  // Internal consulting
  'internal consulting', 'strategic programs',

  // Marketplace/Platform
  'pricing strategy',

  // Transformation
  'digital transformation', 'business transformation',

  // Innovation & New Ventures
  'new ventures', 'business incubation', 'strategic ventures',

  // M&A adjacent
  'post-merger integration',

  // AI/Agent PM roles
  'ai agent', 'agent builder', 'agent platform', 'agent ops',
  'llm product', 'ml product',
  'ai operations',
  'automation manager', 'automation lead', 'head of automation',

  // Product roles
  'product manager', 'product ops', 'product operations',

  // Growth roles
  'growth ops', 'growth operations', 'head of growth',

  // Consulting-adjacent
  'strategy consultant', 'engagement manager',
]

// ============================================================================
// Context-specific exclusions: if title contains key AND any qualifier, exclude
// even if rescued by inclusion keyword. Synced with seed_source_parameters.py.
// ============================================================================
const TITLE_CONTEXT_EXCLUDES: Record<string, string[]> = {
  operations: [
    'retail', 'warehouse', 'store', 'forklift', 'shipping', 'receiving',
    'logistics', 'manufacturing', 'plant',
    'culinary', 'hotel', 'restaurant', 'food', 'hospitality',
    'brewery', 'brewhouse', 'coffee', 'catering', 'kitchen',
    'pickup', 'copack', 'production', 'transportation', 'delivery',
    'facility', 'building', 'janitorial', 'community program', 'school',
    'people', 'it', 'security', 'marketing',
    // Role-level context excludes (rescued titles that consistently fail triage)
    'associate', 'analyst', 'engineer', 'specialist', 'intern',
    'supervisor', 'data', 'technician', 'coordinator',
  ],
  'program manager': [
    'recruiting', 'university', 'campus', 'talent acquisition', 'training', 'learning',
    'customer support', 'customer success', 'customer service', 'customer experience',
    'compliance', 'marketing',
  ],
  'general manager': [
    'store', 'retail', 'restaurant', 'hotel', 'property', 'branch',
    'logistics', 'transportation', 'distribution', 'food', 'beverage', 'construction',
  ],
  'head of': [
    'people', 'hr', 'talent', 'finance', 'accounting',
    'legal', 'compliance', 'security', 'facilities', 'chaos',
    'engineering', 'design', 'ai', 'sales', 'content', 'marketing',
    'internal audit', 'machine learning', 'construction', 'recruiting',
    'communications', 'customer success', 'support', 'brand',
    'public relations', 'implementation', 'tax',
  ],
  strategic: ['account', 'retail partner', 'sourcing', 'buyer',
    'sales', 'customer', 'success', 'marketing', 'finance', 'regional'],
  planning: ['engineer', 'software', 'motion'],
}

// ============================================================================
// LOCATION BUCKET PATTERNS
// ============================================================================
const LOCAL_PATTERNS = ['austin', 'texas']

const SF_NY_PATTERNS = [
  'san francisco', 'bay area', 'palo alto', 'mountain view', 'menlo park',
  'san mateo', 'south san francisco', 'sunnyvale', 'redwood city', 'san jose', 'oakland', 'berkeley',
  'santa clara', 'san bruno', 'foster city', 'san carlos', 'alameda', 'los gatos',
  'new york', 'nyc', 'brooklyn', 'manhattan',
]

const SF_NY_REGEX = /\bsf\b/

const SEATTLE_PATTERNS = [
  'seattle', 'bellevue', 'redmond', 'kirkland', 'tacoma', 'renton',
  'bothell', 'woodinville', 'issaquah', 'everett',
]

const EXCLUDED_CITIES = [
  'chicago', 'denver', 'boston', 'los angeles', 'miami', 'atlanta',
  'portland', 'dallas', 'houston', 'san antonio', 'philadelphia', 'washington dc',
  'detroit', 'minneapolis', 'charlotte', 'nashville', 'phoenix', 'san diego',
  'raleigh', 'pittsburgh', 'columbus', 'indianapolis', 'salt lake city',
]

const NON_AUSTIN_TX_CITIES = ['dallas', 'houston', 'san antonio', 'fort worth', 'el paso']

const REMOTE_PATTERNS = ['remote', 'anywhere']

const NON_US_INDICATORS = [
  'canada', 'uk', 'united kingdom', 'germany', 'europe', 'india',
  'apac', 'emea', 'latam', 'brazil', 'mexico', 'australia', 'japan',
  'singapore', 'ireland', 'netherlands', 'france', 'spain', 'italy',
  'poland', 'portugal', 'sweden', 'denmark', 'norway', 'finland',
  'austria', 'switzerland', 'belgium', 'czech', 'romania', 'israel',
  'china', 'korea', 'philippines', 'vietnam', 'thailand', 'malaysia',
  'indonesia', 'new zealand', 'south africa', 'argentina', 'chile',
  'colombia', 'peru', 'costa rica',
]

// ============================================================================
// SEARCH TRACK KEYWORDS
// ============================================================================
const SO_TRACK_KEYWORDS = [
  'strategy', 'strategic', 'strat &', 'strat and',
  'bizops', 'biz ops', 'business operations',
  'chief of staff',
  'general manager',
  'special projects', 'business planning',
]

const SO_TRACK_REGEX = [/\bcos\s/, /\bgm\b/]

const OPS_DISQUALIFIERS = [
  'sales', 'customer', 'revenue', 'marketing', 'dev', 'ml',
  'platform', 'it', 'hr', 'people', 'ai',
]

const PM_AGENT_TRACK_KEYWORDS = [
  'product manager', 'product lead', 'product management',
  'ai agent', 'agent builder', 'agent platform', 'agent ops',
  'ai product', 'llm product', 'ml product',
  'ai operations', 'prompt engineering manager', 'ai program manager',
]

const PM_AGENT_TRACK_REGEX = [/\bpm\b/]

const AUTOMATION_QUALIFIERS = ['manager', 'lead', 'head']

// ============================================================================
// Filter functions
// ============================================================================

// Patterns that override context exclusion (e.g., "Associate Director" is legitimate)
const CONTEXT_EXCLUSION_OVERRIDES = [
  'associate director',
  'associate vice president',
  'associate vp',
  'head of strategy',
  'head of operations',
]

// Strong S&O signals that override operations context exclusion.
// E.g., "Senior Strategy and Operations Manager, YouTube Marketing" has operations+marketing
// but "strategy" proves it's a real S&O role.
const OPERATIONS_STRONG_SIGNALS = [
  'strategy', 'strategic', 'bizops', 'biz ops', 'chief of staff',
  'business operations', 's&o',
]

function wordBoundaryMatch(word: string, text: string): boolean {
  if (word.length <= 6) {
    return new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`).test(text)
  }
  return text.includes(word)
}

export function hasContextExclusion(title: string): boolean {
  if (!title) return false
  const lower = title.toLowerCase()

  // Check overrides first — these patterns are always allowed
  if (CONTEXT_EXCLUSION_OVERRIDES.some((o) => lower.includes(o))) return false

  for (const [keyword, disqualifiers] of Object.entries(TITLE_CONTEXT_EXCLUDES)) {
    if (lower.includes(keyword) && disqualifiers.some((dq) => wordBoundaryMatch(dq, lower))) {
      // For 'operations', skip exclusion if a strong S&O signal is present
      // AND the role level is manager+ (not associate/analyst)
      if (keyword === 'operations' && OPERATIONS_STRONG_SIGNALS.some((s) => lower.includes(s))
          && /\b(manager|director|lead|head|vp|vice president|principal|senior manager)\b/.test(lower)) {
        continue
      }
      return true
    }
  }
  return false
}

export function hasExcludedSubstring(title: string): boolean {
  if (!title) return false
  const lower = title.toLowerCase()
  return EXCLUDE_TITLE_SUBSTRINGS.some((s) => wordBoundaryMatch(s, lower))
}

export function hasIncludedSubstring(title: string): boolean {
  if (!title) return false
  const lower = title.toLowerCase()
  return INCLUDE_TITLE_SUBSTRINGS.some((s) => lower.includes(s))
}

export function getRoleTier(title: string): 'primary' | null {
  if (!title) return null
  const lower = title.toLowerCase()

  if (INCLUDE_TITLE_SUBSTRINGS.some((s) => lower.includes(s))) return 'primary'

  return null
}

/**
 * Canonical precedence contract: austin > sf_ny > seattle > remote > null.
 * Unknown or unqualified locations must return null.
 */
export function assignLocationBucket(location: string): 'austin' | 'sf_ny' | 'seattle' | 'remote' | null {
  if (!location) return null
  const lower = location.toLowerCase()

  // --- Check SF/NY first (specific cities take priority over "Remote") ---
  let sfNyMatch = SF_NY_PATTERNS.some((p) => lower.includes(p))
  if (!sfNyMatch) sfNyMatch = SF_NY_REGEX.test(lower)
  if (!sfNyMatch && (lower.includes(', ca') || lower.includes('california'))) {
    const bayAreaCities = [
      'san francisco', 'palo alto', 'mountain view', 'menlo park',
      'sunnyvale', 'redwood city', 'san jose', 'oakland', 'berkeley',
      'santa clara', 'san bruno', 'foster city', 'san carlos', 'alameda', 'los gatos',
    ]
    sfNyMatch = bayAreaCities.some((c) => lower.includes(c))
  }

  // --- Check Seattle ---
  const seattleMatch = SEATTLE_PATTERNS.some((p) => lower.includes(p))

  // --- Check Austin ---
  let austinMatch = LOCAL_PATTERNS.some((p) => lower.includes(p))
  if (!austinMatch && /\btx\b/.test(lower)) austinMatch = true
  if (austinMatch && !lower.includes('austin')) {
    if (NON_AUSTIN_TX_CITIES.some((c) => lower.includes(c))) austinMatch = false
  }

  let remoteMatch = false
  if (REMOTE_PATTERNS.some((p) => lower.includes(p))) {
    const hasNonUs = NON_US_INDICATORS.some((ind) => lower.includes(ind))
    const hasExcludedCity = EXCLUDED_CITIES.some((c) => lower.includes(c))
    if (!hasNonUs && !hasExcludedCity) remoteMatch = true
  }

  // --- Priority resolution ---
  if (austinMatch) return 'austin'
  if (sfNyMatch) return 'sf_ny'
  if (seattleMatch) return 'seattle'
  if (remoteMatch) return 'remote'

  const hasExcluded = EXCLUDED_CITIES.some((c) => lower.includes(c))
  const hasNonUs = NON_US_INDICATORS.some((ind) => lower.includes(ind))
  if (hasExcluded || hasNonUs) return null

  // Unknown location - filter out to avoid false positives
  return null
}

export function assignSearchTrack(title: string): 'strategy_ops' | 'pm_agent_builder' {
  const lower = (title || '').toLowerCase()

  let pmMatch = PM_AGENT_TRACK_KEYWORDS.some((k) => lower.includes(k))
  if (!pmMatch) pmMatch = PM_AGENT_TRACK_REGEX.some((r) => r.test(lower))
  if (!pmMatch && lower.includes('automation')) {
    pmMatch = AUTOMATION_QUALIFIERS.some((q) => lower.includes(q))
  }

  let soMatch = SO_TRACK_KEYWORDS.some((k) => lower.includes(k))
  if (!soMatch) soMatch = SO_TRACK_REGEX.some((r) => r.test(lower))
  if (!soMatch && lower.includes('operations')) {
    soMatch = !OPS_DISQUALIFIERS.some(
      (dq) => lower.includes(dq + ' operations') || lower.includes(dq + ' ops')
    )
  }

  if (soMatch && pmMatch) return 'strategy_ops'
  if (pmMatch) return 'pm_agent_builder'
  return 'strategy_ops'
}

export interface JobStorageClassification {
  passes_title_filter: boolean
  role_tier: 'primary' | null
  location_bucket: 'austin' | 'sf_ny' | 'seattle' | 'remote' | null
  search_track: 'strategy_ops' | 'pm_agent_builder' | null
}

export function classifyJobForStorage(
  title: string,
  location?: string
): JobStorageClassification {
  const locationBucket = assignLocationBucket(location || '')
  const { passed } = filterAndClassifyJobs([{ title, location }])

  if (passed.length === 0) {
    return {
      passes_title_filter: false,
      role_tier: null,
      location_bucket: locationBucket,
      search_track: null,
    }
  }

  const match = passed[0]
  return {
    passes_title_filter: true,
    role_tier: match.role_tier,
    location_bucket: match.location_bucket ?? locationBucket,
    search_track: match.search_track,
  }
}

// ============================================================================
// Batch entry point
// ============================================================================

export interface FilterStats {
  total_input: number
  passed_exclusion: number
  rescued_by_inclusion: number
  passed_inclusion: number
  primary_roles: number
  filtered_out: number
}

export interface ClassifiedJob {
  role_tier: 'primary'
  location_bucket: 'austin' | 'sf_ny' | 'seattle' | 'remote' | null
  search_track: 'strategy_ops' | 'pm_agent_builder'
}

/**
 * Permissive-first title filter + classification.
 * Everything not excluded passes. Excluded titles rescued by inclusion keyword.
 * Does NOT reject on location - just classifies.
 *
 * @param jobs - array of objects with at least `title` and `location` fields
 * @returns passed jobs (with classification fields added) + stats
 */
export function filterAndClassifyJobs<T extends { title: string; location?: string }>(
  jobs: T[]
): { passed: (T & ClassifiedJob)[]; stats: FilterStats } {
  const stats: FilterStats = {
    total_input: jobs.length,
    passed_exclusion: 0,
    rescued_by_inclusion: 0,
    passed_inclusion: 0,
    primary_roles: 0,
    filtered_out: 0,
  }

  const passed: (T & ClassifiedJob)[] = []

  for (const job of jobs) {
    if (!job.title) continue

    // Context exclusion overrides rescue — always exclude
    if (hasContextExclusion(job.title)) {
      stats.filtered_out++
      continue
    }

    if (hasExcludedSubstring(job.title)) {
      if (hasIncludedSubstring(job.title)) {
        // Rescued by inclusion keyword
        stats.rescued_by_inclusion++
      } else {
        // Genuinely excluded, no rescue
        continue
      }
    }

    const classified = job as T & ClassifiedJob
    classified.role_tier = 'primary'
    classified.location_bucket = assignLocationBucket(job.location || '')
    classified.search_track = assignSearchTrack(job.title)
    passed.push(classified)
    stats.primary_roles++
  }

  stats.passed_exclusion = passed.length
  stats.passed_inclusion = passed.length
  stats.filtered_out = stats.total_input - passed.length

  return { passed, stats }
}
