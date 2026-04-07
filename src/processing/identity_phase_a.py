"""Phase A identity dedupe instrumentation.

This module builds identity signals and logs dedupe decisions for analysis.
It does not alter canonical dedupe behavior yet.
"""

from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

from src.utils.logging_config import get_logger
from src.utils.token_extractor import extract_token
from src.utils.url_normalizer import normalize_url

logger = get_logger(__name__)

_DECISION_PRIORITY = {
    'NO_MATCH': 0,
    'REVIEW_REQUIRED': 1,
    'MERGE_MEDIUM': 2,
    'MERGE_STRONG': 3,
}

_SOURCE_PROVIDER_MAP = {
    'greenhouse_api': 'greenhouse',
    'lever_api': 'lever',
    'ashby_api': 'ashby',
    'workday_api': 'workday',
    'smartrecruiters_api': 'smartrecruiters',
    'workable_api': 'workable',
    'gem_api': 'gem',
    'recruitee_api': 'recruitee',
    'pinpoint_api': 'pinpoint',
}

_COMPANY_ALIAS_MAP = {
    'gomotive': 'motive',
    'doordashusa': 'doordash',
}


def _chunked(items: List[str], size: int) -> Iterable[List[str]]:
    for idx in range(0, len(items), size):
        yield items[idx: idx + size]


def normalize_company_name(company_name: str) -> str:
    """Normalize company names for fuzzy identity matching."""
    if not company_name:
        return ''

    text = company_name.lower()
    text = text.replace('&', ' and ')
    text = re.sub(r'\b(inc|inc\.|llc|ltd|ltd\.|corp|corporation|co|company)\b', ' ', text)
    text = re.sub(r'[^a-z0-9]+', '', text)

    if text in _COMPANY_ALIAS_MAP:
        return _COMPANY_ALIAS_MAP[text]
    return text


def normalize_title(title: str) -> str:
    """Normalize title text for semantic comparisons."""
    if not title:
        return ''

    text = title.lower()
    replacements = {
        '&': ' and ',
        '/': ' ',
        '-': ' ',
        ',': ' ',
        '.': ' ',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    text = re.sub(r'\bsr\b', 'senior', text)
    text = re.sub(r'\bmgr\b', 'manager', text)
    text = re.sub(r'\bops\b', 'operations', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def extract_requisition_id(url: str, provider: str = '') -> str:
    """Extract an ATS-specific requisition or posting identifier from URL."""
    if not url:
        return ''

    path = urlparse(url).path

    if provider == 'greenhouse':
        match = re.search(r'/jobs/(\d+)', path)
        if match:
            return match.group(1)

    if provider == 'workday':
        match = re.search(r'(?:req|r)[-_ ]?(\d{3,})', url.lower())
        if match:
            return match.group(1)

    segments = [seg for seg in path.split('/') if seg]
    if not segments:
        return ''

    last = segments[-1]
    if re.fullmatch(r'\d{5,}', last):
        return last

    if provider == 'lever' and re.fullmatch(r'[a-z0-9-]{8,}', last, flags=re.IGNORECASE):
        return last.lower()

    if provider == 'ashby' and re.fullmatch(r'[a-z0-9-]{8,}', last, flags=re.IGNORECASE):
        return last.lower()

    return ''


def canonicalize_url_key(url: str) -> str:
    """Build a stronger canonical URL key for identity matching."""
    if not url:
        return ''

    normalized = normalize_url(url)
    if not normalized:
        return ''

    parsed = urlparse(normalized)
    host = parsed.netloc.lower().removeprefix('www.')
    path = parsed.path.rstrip('/') or '/'

    if host == 'job-boards.greenhouse.io':
        host = 'boards.greenhouse.io'

    token_info = extract_token(normalized)
    if token_info and token_info.get('provider') == 'greenhouse':
        job_id = extract_requisition_id(normalized, provider='greenhouse')
        if job_id:
            host = 'boards.greenhouse.io'
            path = f"/{token_info['token']}/jobs/{job_id}"

    return urlunparse(('https', host, path, '', parsed.query, ''))


def _detect_provider_and_token(job: Dict[str, Any], canonical_url_key: str) -> Tuple[str, str]:
    token_info = extract_token(canonical_url_key or '')
    if token_info:
        return token_info.get('provider', ''), token_info.get('token', '')

    source = (job.get('source') or '').lower()
    provider = _SOURCE_PROVIDER_MAP.get(source, '')

    token = job.get('company_token') or ''
    if provider == 'workday' and not token:
        source_identifier = str(job.get('source_identifier') or '')
        token = source_identifier.split('/')[0] if '/' in source_identifier else source_identifier

    if provider in {'greenhouse', 'lever', 'ashby', 'smartrecruiters',
                    'workable', 'gem', 'recruitee', 'pinpoint'} and not token:
        source_identifier = str(job.get('source_identifier') or '')
        token = source_identifier

    return provider, str(token or '').lower()


def build_identity_signals(job: Dict[str, Any]) -> Dict[str, Any]:
    """Build identity signals from an incoming or existing job row."""
    raw_url = job.get('canonical_url') or job.get('apply_url') or ''
    canonical_url_key = canonicalize_url_key(raw_url)

    provider, provider_token = _detect_provider_and_token(job, canonical_url_key)
    requisition_id = extract_requisition_id(canonical_url_key, provider=provider)

    external_id = str(job.get('external_id') or '').strip()
    if not external_id and requisition_id:
        external_id = requisition_id

    company_name = job.get('company_name') or ''
    title = job.get('title') or ''
    company_normalized = normalize_company_name(company_name)
    title_normalized = normalize_title(title)

    semantic_basis = f'{company_normalized}|{title_normalized}'
    semantic_fingerprint = hashlib.sha1(semantic_basis.encode('utf-8')).hexdigest() if semantic_basis else ''

    ats_identity_key = ''
    if provider and provider_token and external_id:
        ats_identity_key = f'{provider}|{provider_token}|{external_id.lower()}'

    identity_key = ats_identity_key or canonical_url_key or semantic_fingerprint

    return {
        'raw_url': raw_url,
        'canonical_url_key': canonical_url_key,
        'provider': provider,
        'provider_company_token': provider_token,
        'requisition_id': requisition_id,
        'external_id': external_id,
        'ats_identity_key': ats_identity_key,
        'identity_key': identity_key,
        'company_name': company_name,
        'title': title,
        'company_normalized': company_normalized,
        'title_normalized': title_normalized,
        'semantic_fingerprint': semantic_fingerprint,
    }


def score_identity_match(incoming: Dict[str, Any], candidate: Dict[str, Any]) -> Dict[str, Any]:
    """Score identity similarity between incoming and candidate job signals."""
    if incoming.get('ats_identity_key') and incoming['ats_identity_key'] == candidate.get('ats_identity_key'):
        return {
            'decision': 'MERGE_STRONG',
            'match_signal': 'ats_key',
            'confidence': 1.0,
            'reason': 'Exact ATS identity key match',
        }

    if incoming.get('canonical_url_key') and incoming['canonical_url_key'] == candidate.get('canonical_url_key'):
        return {
            'decision': 'MERGE_STRONG',
            'match_signal': 'url_key',
            'confidence': 0.98,
            'reason': 'Exact canonical URL key match',
        }

    incoming_company = incoming.get('company_normalized', '')
    candidate_company = candidate.get('company_normalized', '')
    same_company = bool(incoming_company and incoming_company == candidate_company)

    title_sim = 0.0
    if incoming.get('title_normalized') and candidate.get('title_normalized'):
        title_sim = SequenceMatcher(
            None,
            incoming['title_normalized'],
            candidate['title_normalized'],
        ).ratio()

    req_match = bool(
        incoming.get('requisition_id')
        and candidate.get('requisition_id')
        and incoming['requisition_id'] == candidate['requisition_id']
    )

    if same_company and title_sim >= 0.92:
        if req_match:
            return {
                'decision': 'MERGE_MEDIUM',
                'match_signal': 'semantic',
                'confidence': 0.95,
                'reason': 'High title similarity and same requisition id',
            }
        return {
            'decision': 'MERGE_MEDIUM',
            'match_signal': 'semantic',
            'confidence': round(title_sim, 3),
            'reason': 'High title similarity under same company',
        }

    if same_company and (title_sim >= 0.84 or req_match):
        return {
            'decision': 'REVIEW_REQUIRED',
            'match_signal': 'semantic',
            'confidence': round(max(title_sim, 0.84 if req_match else title_sim), 3),
            'reason': 'Potential semantic duplicate; requires review',
        }

    return {
        'decision': 'NO_MATCH',
        'match_signal': 'none',
        'confidence': 0.0,
        'reason': 'No strong identity overlap',
    }


def _fetch_candidates_by_url(db, canonical_urls: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    if not canonical_urls:
        return {}

    out: Dict[str, List[Dict[str, Any]]] = {}
    unique_urls = sorted({u for u in canonical_urls if u})

    for batch in _chunked(unique_urls, 200):
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,canonical_url,external_id,source')
            .in_('canonical_url', batch)
            .execute()
        )
        for row in result.data or []:
            key = canonicalize_url_key(row.get('canonical_url') or '')
            if key:
                out.setdefault(key, []).append(row)

    return out


def _fetch_candidates_by_external_id(db, external_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    if not external_ids:
        return {}

    out: Dict[str, List[Dict[str, Any]]] = {}
    unique_ids = sorted({e for e in external_ids if e})

    for batch in _chunked(unique_ids, 200):
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,canonical_url,external_id,source')
            .in_('external_id', batch)
            .execute()
        )
        for row in result.data or []:
            key = str(row.get('external_id') or '').strip()
            if key:
                out.setdefault(key, []).append(row)

    return out


def _fetch_candidates_by_exact_title_company(
    db,
    pairs: List[Tuple[str, str]],
    max_pairs: int,
) -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
    if not pairs:
        return {}

    out: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    unique_pairs = list(dict.fromkeys(pairs))[:max_pairs]

    for title_lower, company_lower in unique_pairs:
        result = (
            db.client.table('jobs')
            .select('id,title,company_name,canonical_url,external_id,source')
            .ilike('title', title_lower)
            .ilike('company_name', company_lower)
            .limit(30)
            .execute()
        )
        rows = [
            row for row in (result.data or [])
            if (row.get('title') or '').strip().lower() == title_lower
            and (row.get('company_name') or '').strip().lower() == company_lower
        ]
        out[(title_lower, company_lower)] = rows

    return out


def run_identity_phase_a_instrumentation(
    db,
    jobs: List[Dict[str, Any]],
    run_id: str,
    max_jobs: int = 500,
    max_pair_queries: int = 150,
) -> Dict[str, int]:
    """Log read-only dedupe decisions for analysis (Phase A)."""
    if not jobs:
        return {
            'dedupe_phase_a_jobs_scanned': 0,
            'dedupe_phase_a_decisions_logged': 0,
            'dedupe_phase_a_merge_strong': 0,
            'dedupe_phase_a_merge_medium': 0,
            'dedupe_phase_a_review_required': 0,
            'dedupe_phase_a_no_match': 0,
        }

    subset = jobs[:max_jobs]
    incoming = []
    pairs = []
    for job in subset:
        signals = build_identity_signals(job)
        incoming.append(signals)
        if signals['title'] and signals['company_name']:
            pairs.append((signals['title'].strip().lower(), signals['company_name'].strip().lower()))

    candidates_by_url = _fetch_candidates_by_url(
        db,
        [s['canonical_url_key'] for s in incoming if s.get('canonical_url_key')],
    )
    candidates_by_external_id = _fetch_candidates_by_external_id(
        db,
        [s['external_id'] for s in incoming if s.get('external_id')],
    )
    candidates_by_pair = _fetch_candidates_by_exact_title_company(
        db,
        pairs,
        max_pairs=max_pair_queries,
    )

    decisions: List[Dict[str, Any]] = []
    counters = {
        'MERGE_STRONG': 0,
        'MERGE_MEDIUM': 0,
        'REVIEW_REQUIRED': 0,
        'NO_MATCH': 0,
    }

    for signals in incoming:
        title_lower = signals.get('title', '').strip().lower()
        company_lower = signals.get('company_name', '').strip().lower()
        pair_key = (title_lower, company_lower)

        candidate_rows = []
        candidate_rows.extend(candidates_by_url.get(signals.get('canonical_url_key', ''), []))
        candidate_rows.extend(candidates_by_external_id.get(signals.get('external_id', ''), []))
        candidate_rows.extend(candidates_by_pair.get(pair_key, []))

        deduped_candidates: Dict[str, Dict[str, Any]] = {}
        for row in candidate_rows:
            row_id = row.get('id')
            if row_id:
                deduped_candidates[row_id] = row

        best: Optional[Dict[str, Any]] = None
        best_score: Optional[Dict[str, Any]] = None

        for row in deduped_candidates.values():
            candidate_signals = build_identity_signals(row)
            score = score_identity_match(signals, candidate_signals)
            if (
                best_score is None
                or _DECISION_PRIORITY[score['decision']] > _DECISION_PRIORITY[best_score['decision']]
                or (
                    _DECISION_PRIORITY[score['decision']] == _DECISION_PRIORITY[best_score['decision']]
                    and score['confidence'] > best_score['confidence']
                )
            ):
                best = row
                best_score = score

        if best_score is None:
            best_score = {
                'decision': 'NO_MATCH',
                'match_signal': 'none',
                'confidence': 0.0,
                'reason': 'No candidate rows found in current jobs table',
            }

        counters[best_score['decision']] += 1
        decisions.append({
            'run_id': run_id,
            'incoming_job_key': signals.get('identity_key'),
            'incoming_canonical_url': signals.get('canonical_url_key') or signals.get('raw_url'),
            'incoming_company_name': signals.get('company_name'),
            'incoming_title': signals.get('title'),
            'matched_job_id': best.get('id') if best else None,
            'decision': best_score['decision'],
            'match_signal': best_score['match_signal'],
            'confidence': best_score['confidence'],
            'reason_json': {
                'reason': best_score['reason'],
                'incoming': {
                    'ats_identity_key': signals.get('ats_identity_key'),
                    'canonical_url_key': signals.get('canonical_url_key'),
                    'requisition_id': signals.get('requisition_id'),
                    'semantic_fingerprint': signals.get('semantic_fingerprint'),
                },
                'candidate_id': best.get('id') if best else None,
            },
        })

    inserted = db.insert_dedupe_decisions(decisions)
    logger.info(
        'Phase A dedupe instrumentation: scanned=%s logged=%s strong=%s medium=%s review=%s no_match=%s',
        len(subset),
        inserted,
        counters['MERGE_STRONG'],
        counters['MERGE_MEDIUM'],
        counters['REVIEW_REQUIRED'],
        counters['NO_MATCH'],
    )

    return {
        'dedupe_phase_a_jobs_scanned': len(subset),
        'dedupe_phase_a_decisions_logged': inserted,
        'dedupe_phase_a_merge_strong': counters['MERGE_STRONG'],
        'dedupe_phase_a_merge_medium': counters['MERGE_MEDIUM'],
        'dedupe_phase_a_review_required': counters['REVIEW_REQUIRED'],
        'dedupe_phase_a_no_match': counters['NO_MATCH'],
    }