const WELLFOUND_HOSTS = ['wellfound.com', 'angel.co']

function normalizeAbsoluteUrl(url?: string | null): string | null {
  if (!url) return null
  const trimmed = url.trim()
  if (!trimmed) return null
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed
  }
  return `https://${trimmed}`
}

function getHostname(url?: string | null): string | null {
  const normalized = normalizeAbsoluteUrl(url)
  if (!normalized) return null

  try {
    return new URL(normalized).hostname.toLowerCase()
  } catch {
    return null
  }
}

export function isWellfoundLikeUrl(url?: string | null): boolean {
  const host = getHostname(url)
  if (!host) return false
  return WELLFOUND_HOSTS.some((base) => host === base || host.endsWith(`.${base}`))
}

export function buildGoogleJobSearchUrl(
  companyName?: string | null,
  roleTitle?: string | null,
): string | null {
  const company = companyName?.trim() || ''
  const title = roleTitle?.trim() || ''
  if (!company && !title) return null

  const queryParts: string[] = []
  if (company) queryParts.push(`"${company}"`)
  if (title) queryParts.push(`"${title}"`)
  queryParts.push('careers')

  return `https://www.google.com/search?q=${encodeURIComponent(queryParts.join(' '))}`
}

export interface JobLinkInput {
  source?: string | null
  outbound_url?: string | null
  canonical_url?: string | null
  company_name?: string | null
  title?: string | null
}

export function getJobOutboundUrl(job: JobLinkInput): string | null {
  const canonicalUrl = normalizeAbsoluteUrl(job.canonical_url)
  const source = (job.source || '').trim().toLowerCase()
  const outboundUrl = normalizeAbsoluteUrl(job.outbound_url)

  if (source === 'wellfound') {
    if (canonicalUrl && !isWellfoundLikeUrl(canonicalUrl)) {
      return canonicalUrl
    }
    return (
      buildGoogleJobSearchUrl(job.company_name, job.title) ||
      canonicalUrl
    )
  }

  if (canonicalUrl && isWellfoundLikeUrl(canonicalUrl)) {
    return (
      buildGoogleJobSearchUrl(job.company_name, job.title) ||
      canonicalUrl
    )
  }

  return outboundUrl || canonicalUrl
}
