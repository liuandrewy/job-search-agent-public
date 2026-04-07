import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import OpenAI from 'openai'
import { createClient } from '@supabase/supabase-js'

function loadDotEnvFile(filePath) {
  if (!fs.existsSync(filePath)) return
  const raw = fs.readFileSync(filePath, 'utf-8')
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed || trimmed.startsWith('#')) continue
    const m = trimmed.match(/^([A-Z0-9_]+)=(.*)$/)
    if (!m) continue
    const key = m[1]
    let val = m[2] ?? ''
    if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
      val = val.slice(1, -1)
    }
    if (process.env[key] == null) process.env[key] = val
  }
}

function mustEnv(name) {
  const val = process.env[name]
  if (!val) throw new Error(`Missing env var: ${name}`)
  return val
}

function nowStamp() {
  const d = new Date()
  const yyyy = d.getUTCFullYear()
  const mm = String(d.getUTCMonth() + 1).padStart(2, '0')
  const dd = String(d.getUTCDate()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd}`
}

function parseOptionalInt(val) {
  if (val == null || val === '') return null
  const n = Number.parseInt(String(val), 10)
  return Number.isFinite(n) ? n : null
}

function approxTokensFromChars(s) {
  // Very rough heuristic for English text; good enough for relative size comparisons.
  return Math.ceil((s || '').length / 4)
}

function cleanExcerpt(text, maxChars) {
  const s = (text || '').replace(/\s+/g, ' ').trim()
  if (s.length <= maxChars) return s
  return s.slice(0, maxChars).trimEnd() + '…'
}

function normReasonCode(s) {
  const raw = String(s || '').trim().toLowerCase()
  if (!raw) return null
  const cleaned = raw.replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')
  if (!cleaned) return null
  if (cleaned === 'need_description') return 'needs_description'
  if (cleaned === 'wrong_location_') return 'wrong_location'
  return cleaned
}

function hasInScopeLocationText(locText) {
  const t = String(locText || '')
  if (!t) return false
  // Conservative: if any in-scope keyword exists, treat as in-scope.
  if (/\b(remote|us-remote|remote\s*us|united states\s*-\s*remote)\b/i.test(t)) return true
  if (/\b(austin)\b/i.test(t)) return true
  if (/\b(san francisco|sf\b|bay area)\b/i.test(t)) return true
  if (/\b(new york|nyc|\bny\b)\b/i.test(t)) return true
  return false
}

function inferLocationOk(job) {
  if (job.location_bucket === 'austin_remote' || job.location_bucket === 'sf_ny') return true
  const loc = job.location || ''
  const norm = job.location_normalized || ''
  // If location text explicitly contains any in-scope signal, allow.
  if (hasInScopeLocationText(loc) || hasInScopeLocationText(norm)) return true
  // If we have some location text but no in-scope signal, treat as out-of-scope.
  // This will drop clear cases like "Chicago" / "Seattle" while allowing SF/NY/Remote multi-locs.
  const anyLocText = String(loc).trim() || String(norm).trim()
  if (anyLocText) return false
  // Unknown (missing bucket and missing text) -> do not hard-drop.
  return null
}

function normalizeSalaryMaxUsd(job) {
  let max = job.salary_max
  if (max == null) return null
  if (typeof max === 'string') max = Number(max)
  if (!Number.isFinite(max)) return null
  // Some rows store salary in thousands (e.g., 200 -> 200k)
  if (max < 1000) max = max * 1000
  return Math.round(max)
}

function deterministicTriage(job) {
  const reasons = []
  const salaryMaxUsd = normalizeSalaryMaxUsd(job)
  const compBelow150 = salaryMaxUsd != null ? salaryMaxUsd < 150000 : false
  const locationOk = inferLocationOk(job) // true | false | null

  if (job.passes_title_filter === false) reasons.push('fails_title_filter')
  if (compBelow150) reasons.push('comp_below_150')
  if (locationOk === false) reasons.push('wrong_location')

  // If any hard reason triggers, drop deterministically.
  if (reasons.length > 0) {
    return { decision: 'drop', reasons, confidence: 1.0, salaryMaxUsd, compBelow150, locationOk }
  }

  // Not a hard drop; mark if we need more text.
  if (!job.description_full && !job.description_snippet) {
    return { decision: 'defer', reasons: ['needs_description'], confidence: 0.9, salaryMaxUsd, compBelow150, locationOk }
  }

  return { decision: 'keep', reasons: [], confidence: 0.9, salaryMaxUsd, compBelow150, locationOk }
}

function buildPass1Payload(jobs) {
  return jobs.map(j => ({
    id: j.id,
    title: j.title,
    company_name: j.company_name,
    location: j.location,
    location_bucket: j.location_bucket,
    location_ok: inferLocationOk(j),
    location_normalized: j.location_normalized,
    salary_text: j.salary_text,
    salary_min: j.salary_min,
    salary_max: j.salary_max,
    salary_max_usd: normalizeSalaryMaxUsd(j),
    comp_below_150: (() => {
      const maxUsd = normalizeSalaryMaxUsd(j)
      return maxUsd != null ? maxUsd < 150000 : false
    })(),
    is_remote: j.is_remote,
    department: j.department,
    search_track: j.search_track,
    source: j.source,
    passes_title_filter: j.passes_title_filter,
  }))
}

function buildPass2Payload(jobs) {
  return jobs.map(j => ({
    id: j.id,
    title: j.title,
    company_name: j.company_name,
    location: j.location,
    location_bucket: j.location_bucket,
    location_ok: inferLocationOk(j),
    location_normalized: j.location_normalized,
    salary_text: j.salary_text,
    salary_min: j.salary_min,
    salary_max: j.salary_max,
    salary_max_usd: normalizeSalaryMaxUsd(j),
    comp_below_150: (() => {
      const maxUsd = normalizeSalaryMaxUsd(j)
      return maxUsd != null ? maxUsd < 150000 : false
    })(),
    excerpt: cleanExcerpt(j.description_full || j.description_snippet || '', 900),
  }))
}

async function callTriageTsv(openai, { model, system, user, maxTokens, jobIds }) {
  // gpt-5-nano has been returning "{}" with response_format; use a strict line protocol instead.
  const formatInstr = [
    'OUTPUT FORMAT (no prose):',
    'One line per job:',
    '<id>|<decision>|<reasons_csv>|<confidence>',
    'Where:',
    '- decision is one of: keep, drop, defer',
    "- reasons_csv is comma-separated short codes (e.g., comp_below_150, wrong_location, junior_title, wrong_function, needs_description, travel_heavy)",
    '- confidence is a number 0.0 to 1.0',
    'Return exactly these lines and nothing else.',
    '',
    `Job IDs (${jobIds.length}): ${jobIds.join(',')}`,
  ].join('\n')

  const resp = await openai.responses.create({
    model,
    instructions: `${system}\n\n${formatInstr}`,
    input: user,
    max_output_tokens: maxTokens,
    reasoning: { effort: 'minimal' },
    text: { verbosity: 'low' },
  })

  const content = String(resp.output_text || '').trim()

  const map = new Map()
  if (content && content.startsWith('{')) {
    // If the model ignores the TSV protocol and returns JSON, handle it.
    try {
      const parsed = JSON.parse(content)
      const results = Array.isArray(parsed?.results) ? parsed.results : []
      for (const r of results) {
        if (!r?.id) continue
        map.set(r.id, {
          id: r.id,
          decision: normalizeDecision(r.decision),
          reasons: Array.isArray(r.reasons) ? r.reasons.map(normReasonCode).filter(Boolean) : [],
          confidence: typeof r.confidence === 'number' ? r.confidence : null,
        })
      }
    } catch {
      // fall through to TSV parsing / defaults
    }
  } else if (content) {
    for (const line of content.split(/\r?\n/)) {
      const trimmed = line.trim()
      if (!trimmed) continue
      const parts = trimmed.split('|').map(p => p.trim())
      if (parts.length < 4) continue
      const [id, decisionRaw, reasonsRaw, confRaw] = parts
      if (!id) continue
      const decision = normalizeDecision(decisionRaw)
      const reasons = reasonsRaw
        ? reasonsRaw.split(',').map(normReasonCode).filter(Boolean)
        : []
      const confidence = Number(confRaw)
      map.set(id, { id, decision, reasons, confidence: Number.isFinite(confidence) ? confidence : null })
    }
  }

  // Default any missing IDs to defer (conservative).
  for (const id of jobIds) {
    if (!map.has(id)) map.set(id, { id, decision: 'defer', reasons: ['llm_no_parse'], confidence: null })
  }

  return { map, usage: resp.usage || null, raw: content }
}

function normalizeDecision(dec) {
  const d = String(dec || '').toLowerCase()
  if (d === 'keep' || d === 'drop' || d === 'defer') return d
  return 'defer'
}

function indexResults(results) {
  const map = new Map()
  for (const r of results || []) {
    if (!r || !r.id) continue
    map.set(r.id, {
      id: r.id,
      decision: normalizeDecision(r.decision),
      reasons: Array.isArray(r.reasons) ? r.reasons.map(String) : [],
      confidence: typeof r.confidence === 'number' ? r.confidence : null,
    })
  }
  return map
}

function summarizeComparison(rows) {
  const summary = {
    total: rows.length,
    keep: 0,
    drop: 0,
    defer: 0,
    dropped_score_ge_7: 0,
    dropped_score_ge_8: 0,
    kept_score_le_4: 0,
  }
  for (const r of rows) {
    summary[r.final_decision]++
    if (r.final_decision === 'drop' && r.resume_fit_score >= 7) summary.dropped_score_ge_7++
    if (r.final_decision === 'drop' && r.resume_fit_score >= 8) summary.dropped_score_ge_8++
    if (r.final_decision === 'keep' && r.resume_fit_score <= 4) summary.kept_score_le_4++
  }
  return summary
}

async function main() {
  // Resolve from this script's directory to avoid dependence on caller CWD.
  const scriptDir = path.dirname(fileURLToPath(import.meta.url))
  const repoRoot = path.resolve(scriptDir, '..', '..')
  const dashboardDir = path.resolve(scriptDir, '..')

  loadDotEnvFile(path.join(repoRoot, '.env'))
  loadDotEnvFile(path.join(dashboardDir, '.env.local'))

  const supabaseUrl = mustEnv('SUPABASE_URL')
  const supabaseKey = mustEnv('SUPABASE_SERVICE_KEY')
  const openaiKey = mustEnv('OPENAI_API_KEY')

  const model = process.env.TRIAGE_MODEL || 'gpt-5-nano'
  const targetScore = parseOptionalInt(process.env.TRIAGE_TARGET_SCORE)

  const supabase = createClient(supabaseUrl, supabaseKey)
  const openai = new OpenAI({ apiKey: openaiKey })

  let query = supabase
    .from('jobs')
    .select('id,title,company_name,location,location_bucket,location_normalized,salary_text,salary_min,salary_max,is_remote,department,search_track,source,passes_title_filter,description_full,description_snippet,resume_fit_score,resume_likelihood_score,resume_scored_at,resume_scored_by')
    .eq('is_hidden', false)
    .is('duplicate_of', null)
    .not('resume_fit_score', 'is', null)
    .limit(20)

  if (targetScore != null) {
    query = query.eq('resume_fit_score', targetScore)
  } else {
    query = query
      .order('resume_fit_score', { ascending: false })
      .order('resume_likelihood_score', { ascending: false })
  }

  const { data: jobs, error } = await query

  if (error) throw new Error(`Supabase error fetching jobs: ${error.message}`)
  if (!jobs || jobs.length === 0) throw new Error('No jobs returned')

  const triagePromptPath = path.join(repoRoot, 'prompts', 'resume_triage_option_c.md')
  const triagePrompt = fs.readFileSync(triagePromptPath, 'utf-8')

  // Deterministic triage first to avoid LLM hallucinating comp/location.
  const detMap = new Map()
  for (const j of jobs) {
    detMap.set(j.id, deterministicTriage(j))
  }
  const jobsForLlm = jobs.filter(j => detMap.get(j.id)?.decision !== 'drop')

  const pass1System = `You are a job disqualification filter.\n\n${triagePrompt}\n\nPass 1: TITLE-ONLY. Use only the structured fields and title.`
  const pass1User = JSON.stringify({ jobs: buildPass1Payload(jobsForLlm) })
  const pass1JobIds = jobsForLlm.map(j => j.id)
  const pass1 = await callTriageTsv(openai, { model, system: pass1System, user: pass1User, maxTokens: 900, jobIds: pass1JobIds })
  const pass1Map = pass1.map

  const toPass2 = []
  for (const j of jobsForLlm) {
    const r = pass1Map.get(j.id)
    const d = r?.decision || 'defer'
    if (d !== 'drop') toPass2.push(j)
  }

  const pass2System = `You are a job disqualification filter.\n\n${triagePrompt}\n\nPass 2: EXCERPT. For jobs not dropped in Pass 1, you may use the excerpt to find explicit disqualifiers.`
  const pass2User = JSON.stringify({ jobs: buildPass2Payload(toPass2) })
  const pass2JobIds = toPass2.map(j => j.id)
  const pass2 = await callTriageTsv(openai, { model, system: pass2System, user: pass2User, maxTokens: 1200, jobIds: pass2JobIds })
  const pass2Map = pass2.map

  const rows = jobs.map(j => {
    const det = detMap.get(j.id)
    if (det?.decision === 'drop') {
      return {
        id: j.id,
        title: j.title,
        company_name: j.company_name,
        location_bucket: j.location_bucket,
        salary_max: j.salary_max,
        resume_fit_score: Number(j.resume_fit_score),
        resume_likelihood_score: j.resume_likelihood_score == null ? null : Number(j.resume_likelihood_score),
        pass1_decision: 'n/a',
        pass1_reasons: [],
        pass2_decision: null,
        pass2_reasons: [],
        final_decision: 'drop',
        final_reasons: det.reasons,
      }
    }

    const r1 = pass1Map.get(j.id) || { decision: 'defer', reasons: [], confidence: null }
    const r2 = pass2Map.get(j.id) || null
    const final = r1.decision === 'drop' ? r1 : (r2 || r1)

    // Enforce deterministic comp/location: strip contradictory reason codes.
    const locOk = det?.locationOk
    const compBelow = det?.compBelow150
    const filteredReasons = (final.reasons || [])
      .map(normReasonCode)
      .filter(Boolean)
      .filter(code => {
        if (code === 'wrong_location' && locOk === true) return false
        if (code === 'comp_below_150' && compBelow === false) return false
        return true
      })

    let finalDecision = final.decision
    if (finalDecision === 'drop') {
      const onlyContradictory =
        filteredReasons.length === 0 ||
        filteredReasons.every(c => c === 'wrong_location' || c === 'comp_below_150')
      if (onlyContradictory) {
        finalDecision = 'defer'
        filteredReasons.push('llm_reason_conflict')
      }
    }

    return {
      id: j.id,
      title: j.title,
      company_name: j.company_name,
      location_bucket: j.location_bucket,
      salary_max: j.salary_max,
      resume_fit_score: Number(j.resume_fit_score),
      resume_likelihood_score: j.resume_likelihood_score == null ? null : Number(j.resume_likelihood_score),
      pass1_decision: r1.decision,
      pass1_reasons: r1.reasons,
      pass2_decision: r2?.decision || null,
      pass2_reasons: r2?.reasons || [],
      final_decision: finalDecision,
      final_reasons: filteredReasons,
    }
  })

  const summary = summarizeComparison(rows)

  const report = []
  report.push(`# Resume Triage Option C vs Resume Fit (Top 20)`)
  report.push('')
  report.push(`- Date (UTC): ${nowStamp()}`)
  report.push(`- Triage model: \`${model}\``)
  report.push(`- Jobs: ${jobs.length}${targetScore != null ? ` (resume_fit_score = ${targetScore})` : ' (sorted by resume_fit_score desc)'}`)
  report.push(`- Pass1 usage: ${pass1.usage ? JSON.stringify(pass1.usage) : 'null'}`)
  report.push(`- Pass2 usage: ${pass2.usage ? JSON.stringify(pass2.usage) : 'null'}`)
  report.push('')
  report.push('## Summary')
  report.push('')
  report.push(`- keep: ${summary.keep}, drop: ${summary.drop}, defer: ${summary.defer}`)
  report.push(`- dropped with resume_fit_score >= 8: ${summary.dropped_score_ge_8}`)
  report.push(`- dropped with resume_fit_score >= 7: ${summary.dropped_score_ge_7}`)
  report.push(`- kept with resume_fit_score <= 4: ${summary.kept_score_le_4}`)
  report.push('')
  report.push('## Results')
  report.push('')
  report.push(`| Fit | Likelihood | Triage | Pass1 | Pass2 | Title @ Company | Bucket | salary_max | Reasons |`)
  report.push(`| --- | ---------- | ----- | ----- | ----- | --------------- | ------ | --------- | ------- |`)
  for (const r of rows) {
    const reasons = [...new Set([...(r.final_reasons || [])])].join(', ')
    const title = `${String(r.title).replace(/\|/g, '\\|')} @ ${String(r.company_name).replace(/\|/g, '\\|')}`
    report.push(`| ${r.resume_fit_score} | ${r.resume_likelihood_score ?? ''} | ${r.final_decision} | ${r.pass1_decision} | ${r.pass2_decision ?? ''} | ${title} | ${r.location_bucket ?? ''} | ${r.salary_max ?? ''} | ${reasons} |`)
  }
  report.push('')
  report.push('## Notes')
  report.push('')
  report.push(`- Pass1 is title/metadata-only; Pass2 uses a <=900 char excerpt.`)
  report.push(`- Excerpt size (approx tokens): avg ${Math.round(rows.reduce((a, r) => a + approxTokensFromChars((jobs.find(j => j.id === r.id)?.description_full || jobs.find(j => j.id === r.id)?.description_snippet || '')), 0) / rows.length)} (rough heuristic).`)

  const outDir = path.join(repoRoot, 'reports')
  if (!fs.existsSync(outDir)) fs.mkdirSync(outDir, { recursive: true })

  const stamp = nowStamp()
  const scoreTag = targetScore != null ? `score${targetScore}_` : ''
  const outJson = path.join(outDir, `triage_option_c_${scoreTag}top20_${stamp}_${model.replace(/[^a-z0-9-]+/gi,'_')}.json`)
  const outMd = path.join(outDir, `triage_option_c_${scoreTag}top20_${stamp}_${model.replace(/[^a-z0-9-]+/gi,'_')}.md`)

  fs.writeFileSync(outJson, JSON.stringify({ summary, rows, usage: { pass1: pass1.usage, pass2: pass2.usage }, raw: { pass1: pass1.raw, pass2: pass2.raw } }, null, 2))
  fs.writeFileSync(outMd, report.join('\n'))

  console.log(`Wrote: ${outMd}`)
  console.log(`Wrote: ${outJson}`)
  console.log(`Summary: keep=${summary.keep} drop=${summary.drop} defer=${summary.defer}`)
}

main().catch(err => {
  console.error(err)
  process.exit(1)
})
