import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';

export const maxDuration = 300;

function getSupabase() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) throw new Error('Supabase credentials not configured');
  return createClient(url, key);
}

interface EnrichResult {
  jobId: string;
  source: string;
  status: 'enriched' | 'marked' | 'skipped' | 'error';
  message?: string;
}

// ---------------------------------------------------------------------------
// Greenhouse: per-job API call
// ---------------------------------------------------------------------------
async function enrichGreenhouseJob(job: any): Promise<Partial<any>> {
  try {
    const match = job.canonical_url?.match(/greenhouse\.io\/([^/]+)/);
    if (!match) return { _failReason: 'No greenhouse token in URL' };

    const token = match[1];
    const jobId = job.external_id || job.canonical_url?.match(/jobs\/([^/?]+)/)?.[1];
    if (!jobId) return { _failReason: 'No job ID in Greenhouse URL' };

    const res = await fetch(
      `https://boards-api.greenhouse.io/v1/boards/${token}/jobs/${jobId}`,
      { headers: { Accept: 'application/json' } }
    );
    if (!res.ok) return { _failReason: `Greenhouse API ${res.status}` };

    const data = await res.json();
    return {
      description_full: data.content || null,
      department: data.departments?.[0]?.name || null,
      employment_type: 'Full-time',
      location: data.location?.name || job.location,
    };
  } catch (e: any) {
    console.error('Greenhouse enrich error:', e);
    return { _failReason: `Greenhouse error: ${e.message}` };
  }
}

// ---------------------------------------------------------------------------
// Lever: per-job API call
// ---------------------------------------------------------------------------
async function enrichLeverJob(job: any): Promise<Partial<any>> {
  try {
    const match = job.canonical_url?.match(/lever\.co\/([^/]+)/);
    if (!match) return { _failReason: 'No lever token in URL' };

    const token = match[1];
    const cleanUrl = job.canonical_url?.split('?')[0];
    const jobId = job.external_id || cleanUrl?.split('/').pop();
    if (!jobId) return { _failReason: 'No job ID in Lever URL' };

    const res = await fetch(
      `https://api.lever.co/v0/postings/${token}/${jobId}`,
      { headers: { Accept: 'application/json' } }
    );
    if (!res.ok) return { _failReason: `Lever API ${res.status}` };

    const data = await res.json();
    return {
      description_full: data.descriptionPlain || data.description || null,
      department: data.categories?.team || null,
      employment_type: data.categories?.commitment || 'Full-time',
      location: data.categories?.location || job.location,
    };
  } catch (e: any) {
    console.error('Lever enrich error:', e);
    return { _failReason: `Lever error: ${e.message}` };
  }
}

// ---------------------------------------------------------------------------
// Ashby: per-job page fetch with JSON-LD extraction
//
// Ashby board listing APIs (posting API, __appData) never include descriptions.
// The only reliable source is the individual job page's JSON-LD JobPosting tag.
// ---------------------------------------------------------------------------
async function enrichAshbyJob(job: any): Promise<Partial<any>> {
  const url: string = job.canonical_url || '';
  if (!url) return { _failReason: 'No canonical URL' };

  try {
    const res = await fetch(url, {
      headers: { Accept: 'text/html' },
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) return { _failReason: `Ashby HTTP ${res.status}` };

    const html = await res.text();
    // Small pages (~6KB) are empty SPA shells for closed/delisted jobs
    if (html.length < 8000) return { _failReason: 'Job closed (empty shell page)' };

    const jsonLdMatch = html.match(
      /<script[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/i
    );
    if (jsonLdMatch) {
      try {
        const ld = JSON.parse(jsonLdMatch[1]);
        if (ld.description && ld.description.length > 100) {
          return { description_full: ld.description };
        }
      } catch {
        // JSON-LD parse failed
      }
    }

    return { _failReason: 'No description in page JSON-LD' };
  } catch (e: any) {
    return { _failReason: `Ashby error: ${e.message}` };
  }
}

// ---------------------------------------------------------------------------
// Workday: per-job detail API (matches pipeline logic)
// ---------------------------------------------------------------------------
async function enrichWorkdayJob(job: any): Promise<Partial<any>> {
  try {
    const url: string = job.canonical_url || '';

    // Parse tenant info: https://{company}.wd{N}.myworkdayjobs.com/{site}/job/{slug}/{externalPath}
    const tenantMatch = url.match(
      /https?:\/\/([^.]+)\.wd(\d+)\.myworkdayjobs\.com\/([^/]+)\//
    );
    if (!tenantMatch) return { _failReason: 'No Workday tenant in URL' };

    const [, company, wdNum, site] = tenantMatch;

    // Extract the job path portion after the site segment
    // URL format: .../{site}/job/{slug}/{externalPath} or .../{site}/job/{externalPath}
    const pathMatch = url.match(/\/job\/(.+?)(?:\?|$)/);
    if (!pathMatch) return { _failReason: 'No job path in Workday URL' };

    // The external_id often maps directly, or we reconstruct from URL path
    const externalPath = job.external_id
      ? `/job/${job.external_id}`
      : `/job/${pathMatch[1]}`;

    const detailUrl = `https://${company}.wd${wdNum}.myworkdayjobs.com/wday/cxs/${company}/${site}${externalPath}`;

    const res = await fetch(detailUrl, {
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) return { _failReason: `Workday API ${res.status}` };

    const data = await res.json();
    const description = data?.jobPostingInfo?.jobDescription;
    if (!description) return { _failReason: 'Workday response missing jobDescription' };

    return {
      description_full: description,
      location: data?.jobPostingInfo?.location || job.location,
    };
  } catch (e: any) {
    console.error('Workday enrich error:', e);
    return { _failReason: `Workday error: ${e.message}` };
  }
}

// ---------------------------------------------------------------------------
// BuiltIn: fetch job page, try JSON-LD then CSS selectors (matches pipeline)
// ---------------------------------------------------------------------------
async function enrichBuiltInJob(job: any): Promise<Partial<any>> {
  try {
    const url: string = job.canonical_url || '';
    if (!url) return { _failReason: 'No canonical URL' };

    const res = await fetch(url, {
      headers: {
        Accept: 'text/html',
        'User-Agent':
          'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0',
      },
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) return { _failReason: `BuiltIn HTTP ${res.status}` };

    const html = await res.text();

    // Try JSON-LD first (cleanest)
    const jsonLdMatch = html.match(
      /<script[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/i
    );
    if (jsonLdMatch) {
      try {
        const ld = JSON.parse(jsonLdMatch[1]);
        const desc = ld.description;
        if (desc && desc.length > 100) {
          return { description_full: desc };
        }
      } catch {
        // JSON-LD parse failed, fall through
      }
    }

    // Fallback: extract description from common selectors via regex
    const selectorPatterns = [
      /<div[^>]*class="[^"]*job-description[^"]*"[^>]*>([\s\S]*?)<\/div>/i,
      /<div[^>]*class="[^"]*description[^"]*"[^>]*>([\s\S]*?)<\/div>/i,
      /<article[^>]*>([\s\S]*?)<\/article>/i,
      /<main[^>]*>([\s\S]*?)<\/main>/i,
    ];

    for (const pattern of selectorPatterns) {
      const m = html.match(pattern);
      if (m && m[1]) {
        const text = m[1].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
        if (text.length > 200) {
          return { description_full: m[1] };
        }
      }
    }

    return { _failReason: 'No description found in HTML' };
  } catch (e: any) {
    console.error('BuiltIn enrich error:', e);
    return { _failReason: `BuiltIn error: ${e.message}` };
  }
}

// ---------------------------------------------------------------------------
// SmartRecruiters: per-job posting API (matches pipeline logic)
// ---------------------------------------------------------------------------
async function enrichSmartRecruitersJob(job: any): Promise<Partial<any>> {
  try {
    const url: string = job.canonical_url || '';

    // Parse: https://careers.smartrecruiters.com/{token}/{jobId}
    const match = url.match(/smartrecruiters\.com\/([^/]+)\/([^/?]+)/);
    if (!match) return { _failReason: 'No SmartRecruiters token in URL' };

    const [, token, jobId] = match;

    const res = await fetch(
      `https://api.smartrecruiters.com/v1/companies/${token}/postings/${jobId}`,
      {
        headers: { Accept: 'application/json' },
        signal: AbortSignal.timeout(10000),
      }
    );
    if (!res.ok) return { _failReason: `SmartRecruiters API ${res.status}` };

    const data = await res.json();

    // Build description from jobAd sections (same as pipeline)
    const sections = data?.jobAd?.sections || {};
    const descParts: string[] = [];
    for (const key of ['jobDescription', 'qualifications', 'additionalInformation']) {
      const sec = sections[key];
      if (sec?.text) descParts.push(sec.text);
    }
    const description = descParts.join('\n\n');
    if (!description) return { _failReason: 'SmartRecruiters response missing description' };

    const dept = data?.department;
    const deptName = typeof dept === 'object' ? dept?.label : dept;

    return {
      description_full: description,
      department: deptName || null,
    };
  } catch (e: any) {
    console.error('SmartRecruiters enrich error:', e);
    return { _failReason: `SmartRecruiters error: ${e.message}` };
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function stripHtml(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&#39;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/\s+/g, ' ')
    .trim();
}

// ---------------------------------------------------------------------------
// POST: Enrich jobs missing descriptions
// ---------------------------------------------------------------------------
export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const { jobIds, source } = body;

    let query = getSupabase()
      .from('jobs')
      .select('id, canonical_url, source, external_id, location, title, company_name')
      .eq('is_hidden', false);

    if (jobIds && jobIds.length > 0) {
      query = query.in('id', jobIds);
    } else if (source) {
      query = query.eq('source', source);
    }

    query = query
      .is('description_full', null)
      .is('duplicate_of', null)
      .is('enriched_at', null)
      .eq('passes_title_filter', true);

    const { data: jobs, error } = await query;

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    if (!jobs || jobs.length === 0) {
      return NextResponse.json({ message: 'No jobs to enrich', results: [] });
    }

    // Group jobs by source type for efficient processing
    const grouped: Record<string, any[]> = {};
    for (const job of jobs) {
      const key = job.source || 'unknown';
      (grouped[key] ??= []).push(job);
    }

    const results: EnrichResult[] = [];
    const db = getSupabase();

    // Process each source type in parallel
    const tasks: Promise<EnrichResult[]>[] = [];

    // --- Greenhouse (per-job) ---
    const ghJobs = [
      ...(grouped['greenhouse'] || []),
      ...(grouped['google_pse_greenhouse'] || []),
    ];
    if (ghJobs.length > 0) {
      tasks.push(enrichPerJob(ghJobs, enrichGreenhouseJob, db));
    }

    // --- Lever (per-job) ---
    const leverJobs = [
      ...(grouped['lever'] || []),
      ...(grouped['google_pse_lever'] || []),
    ];
    if (leverJobs.length > 0) {
      tasks.push(enrichPerJob(leverJobs, enrichLeverJob, db));
    }

    // --- Ashby (per-job page fetch) ---
    const ashbyJobs = [
      ...(grouped['ashby'] || []),
      ...(grouped['ashby_api'] || []),
      ...(grouped['google_pse_ashby'] || []),
    ];
    if (ashbyJobs.length > 0) {
      tasks.push(enrichPerJob(ashbyJobs, enrichAshbyJob, db));
    }

    // --- Workday (per-job) ---
    const workdayJobs = [
      ...(grouped['workday'] || []),
      ...(grouped['workday_api'] || []),
    ];
    if (workdayJobs.length > 0) {
      tasks.push(enrichPerJob(workdayJobs, enrichWorkdayJob, db));
    }

    // --- BuiltIn (per-job) ---
    const builtinJobs = grouped['builtin'] || [];
    if (builtinJobs.length > 0) {
      tasks.push(enrichPerJob(builtinJobs, enrichBuiltInJob, db));
    }

    // --- Indeed (mark only) ---
    const indeedJobs = grouped['indeed'] || [];
    if (indeedJobs.length > 0) {
      tasks.push(markIndeedJobs(indeedJobs, db));
    }

    // --- SmartRecruiters (per-job) ---
    const srJobs = [
      ...(grouped['smartrecruiters'] || []),
      ...(grouped['smartrecruiters_api'] || []),
    ];
    if (srJobs.length > 0) {
      tasks.push(enrichPerJob(srJobs, enrichSmartRecruitersJob, db));
    }

    // --- All other sources: route by URL pattern ---
    // Sources like wellfound, discovery_sprint, chiefofstaff_network,
    // yc_discovered etc. have canonical_urls pointing to ATS career pages.
    // Route them to the right enricher based on URL pattern, not source label.
    const sourceRoutedSources = new Set([
      'greenhouse', 'google_pse_greenhouse', 'lever', 'google_pse_lever',
      'ashby', 'ashby_api', 'google_pse_ashby', 'workday', 'workday_api',
      'builtin', 'indeed', 'smartrecruiters', 'smartrecruiters_api',
    ]);
    const urlRoutedJobs: any[] = [];
    for (const [src, srcJobs] of Object.entries(grouped)) {
      if (!sourceRoutedSources.has(src)) {
        urlRoutedJobs.push(...srcJobs);
      }
    }
    if (urlRoutedJobs.length > 0) {
      tasks.push(enrichByUrlPattern(urlRoutedJobs, db));
    }

    // Wait for all provider enrichments
    const taskResults = await Promise.allSettled(tasks);
    for (const r of taskResults) {
      if (r.status === 'fulfilled') {
        results.push(...r.value);
      }
    }

    const enriched = results.filter((r) => r.status === 'enriched').length;
    const marked = results.filter((r) => r.status === 'marked').length;
    const errors = results.filter((r) => r.status === 'error').length;
    const skipped = results.filter((r) => r.status === 'skipped').length;

    return NextResponse.json({
      message: `Enriched ${enriched}, ${marked} marked, ${skipped} skipped, ${errors} errors (${results.length} total)`,
      summary: { enriched, marked, skipped, errors, total: results.length },
      results,
    });
  } catch (error: any) {
    console.error('Enrich error:', error);
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}

// ---------------------------------------------------------------------------
// Per-job enrichment helper (Greenhouse, Lever, Workday, BuiltIn)
// ---------------------------------------------------------------------------
async function enrichPerJob(
  jobs: any[],
  enrichFn: (job: any) => Promise<Partial<any>>,
  db: ReturnType<typeof getSupabase>
): Promise<EnrichResult[]> {
  const results: EnrichResult[] = [];
  const FLUSH_SIZE = 25;

  // Buffer updates and flush in batches to reduce disk IO
  const pendingUpdates: { id: string; [key: string]: any }[] = [];

  async function flushUpdates() {
    if (pendingUpdates.length === 0) return;
    const batch = pendingUpdates.splice(0, pendingUpdates.length);
    // These are existing rows — use update, not upsert (upsert tries INSERT first
    // which fails NOT NULL constraints when only partial fields are provided)
    await Promise.all(
      batch.map(async ({ id, ...fields }) => {
        const { error } = await db.from('jobs').update(fields).eq('id', id);
        if (error) {
          console.error(`[enrich] update failed for job ${id}:`, error.message);
        }
      })
    );
  }

  for (const job of jobs) {
    let status: EnrichResult['status'] = 'skipped';
    let message = '';

    try {
      const enrichedData = await enrichFn(job);
      const { _failReason, ...fieldsToSave } = enrichedData;
      if (fieldsToSave.description_full) {
        pendingUpdates.push({
          id: job.id,
          ...fieldsToSave,
          enriched_at: new Date().toISOString(),
          enrichment_failure_reason: null,
        });
        status = 'enriched';
      } else {
        const reason = _failReason || 'No description returned';
        pendingUpdates.push({
          id: job.id,
          enriched_at: new Date().toISOString(),
          enrichment_failure_reason: reason,
        });
        message = reason;
      }
    } catch (e: any) {
      status = 'error';
      message = e.message;
      pendingUpdates.push({
        id: job.id,
        enriched_at: new Date().toISOString(),
        enrichment_failure_reason: `Error: ${e.message}`,
      });
    }

    results.push({ jobId: job.id, source: job.source, status, message });

    // Flush every FLUSH_SIZE jobs to save progress without per-job writes
    if (pendingUpdates.length >= FLUSH_SIZE) {
      await flushUpdates();
    }
  }

  // Flush remaining
  await flushUpdates();

  return results;
}

// ---------------------------------------------------------------------------
// URL-pattern routing: enrich wellfound/discovery_sprint/etc by canonical_url
// ---------------------------------------------------------------------------
async function enrichByUrlPattern(
  jobs: any[],
  db: ReturnType<typeof getSupabase>
): Promise<EnrichResult[]> {
  const results: EnrichResult[] = [];

  // Bucket jobs by URL pattern
  const ghJobs: any[] = [];
  const leverJobs: any[] = [];
  const ashbyJobs: any[] = [];
  const workdayJobs: any[] = [];
  const srJobs: any[] = [];
  const genericJobs: any[] = [];

  for (const job of jobs) {
    const url: string = job.canonical_url || '';
    if (url.includes('greenhouse.io')) ghJobs.push(job);
    else if (url.includes('lever.co')) leverJobs.push(job);
    else if (url.includes('ashbyhq.com')) ashbyJobs.push(job);
    else if (url.includes('myworkdayjobs.com')) workdayJobs.push(job);
    else if (url.includes('smartrecruiters.com')) srJobs.push(job);
    else genericJobs.push(job);
  }

  const tasks: Promise<EnrichResult[]>[] = [];
  if (ghJobs.length > 0) tasks.push(enrichPerJob(ghJobs, enrichGreenhouseJob, db));
  if (leverJobs.length > 0) tasks.push(enrichPerJob(leverJobs, enrichLeverJob, db));
  if (ashbyJobs.length > 0) tasks.push(enrichPerJob(ashbyJobs, enrichAshbyJob, db));
  if (workdayJobs.length > 0) tasks.push(enrichPerJob(workdayJobs, enrichWorkdayJob, db));
  if (srJobs.length > 0) tasks.push(enrichPerJob(srJobs, enrichSmartRecruitersJob, db));
  if (genericJobs.length > 0) tasks.push(enrichGenericJobs(genericJobs, db));

  const taskResults = await Promise.allSettled(tasks);
  for (const r of taskResults) {
    if (r.status === 'fulfilled') results.push(...r.value);
  }

  return results;
}

// ---------------------------------------------------------------------------
// Generic HTML enrichment — try JSON-LD/CSS, mark unenrichable with enriched_at
// ---------------------------------------------------------------------------
async function enrichGenericJobs(
  jobs: any[],
  db: ReturnType<typeof getSupabase>
): Promise<EnrichResult[]> {
  const results: EnrichResult[] = [];

  for (const job of jobs) {
    try {
      const enrichedData = await enrichBuiltInJob(job);
      const { _failReason, ...fieldsToSave } = enrichedData;
      if (fieldsToSave.description_full) {
        const { error: updateError } = await db
          .from('jobs')
          .update({
            ...fieldsToSave,
            enriched_at: new Date().toISOString(),
            enrichment_failure_reason: null,
          })
          .eq('id', job.id);

        results.push({
          jobId: job.id,
          source: job.source,
          status: updateError ? 'error' : 'enriched',
          message: updateError?.message,
        });
      } else {
        const reason = _failReason || `No description extracted from ${job.canonical_url}`;
        await db
          .from('jobs')
          .update({
            enriched_at: new Date().toISOString(),
            enrichment_failure_reason: reason,
          })
          .eq('id', job.id);

        results.push({
          jobId: job.id,
          source: job.source,
          status: 'skipped',
          message: reason,
        });
      }
    } catch (e: any) {
      await db
        .from('jobs')
        .update({
          enriched_at: new Date().toISOString(),
          enrichment_failure_reason: `Error: ${e.message}`,
        })
        .eq('id', job.id);

      results.push({
        jobId: job.id,
        source: job.source,
        status: 'error',
        message: e.message,
      });
    }
  }

  return results;
}

// ---------------------------------------------------------------------------
// Indeed: mark for browser-based enrichment script
// ---------------------------------------------------------------------------
async function markIndeedJobs(
  jobs: any[],
  _db: ReturnType<typeof getSupabase>
): Promise<EnrichResult[]> {
  return jobs.map((job) => ({
    jobId: job.id,
    source: job.source,
    status: 'skipped' as const,
    message: 'Use Indeed Enrich button',
  }));
}

// ---------------------------------------------------------------------------
// GET: Check enrichment status
// ---------------------------------------------------------------------------
export async function GET() {
  try {
    const { data: stats, error } = await getSupabase()
      .from('jobs')
      .select('source')
      .is('description_full', null)
      .is('enriched_at', null)
      .eq('is_hidden', false);

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    const bySource: Record<string, number> = {};
    for (const job of stats || []) {
      bySource[job.source] = (bySource[job.source] || 0) + 1;
    }

    return NextResponse.json({
      needsEnrichment: stats?.length || 0,
      bySource,
    });
  } catch (error: any) {
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}
