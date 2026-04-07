#!/usr/bin/env python3
"""Analyze triage-failed jobs to find title keywords that should become hard filters.

Produces a report with:
1. High-fail-rate unigrams and bigrams not already in the exclude list
2. Include-list keywords with zero or low PASS counts (dead weight)
3. Sample titles for manual review

Usage:
    py scripts/analyze_triage_fails.py
    py scripts/analyze_triage_fails.py --min-count 3 --min-fail-rate 0.85
    py scripts/analyze_triage_fails.py --since 2026-03-14
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient
from src.processing.filters import (
    EXCLUDE_TITLE_SUBSTRINGS,
    INCLUDE_TITLE_SUBSTRINGS,
    compute_title_filter_pass,
    has_context_exclusion,
    has_excluded_substring,
    has_included_substring,
)


def fetch_scored_jobs(client: SupabaseClient, since: str = None):
    """Fetch all triage-scored, non-duplicate jobs."""
    all_jobs = []
    page_size = 1000
    offset = 0

    while True:
        query = (
            client.client.table('jobs')
            .select('id, title, company_name, resume_fit_score, triage_verdict, is_hidden, created_at')
            .not_.is_('resume_fit_score', 'null')
            .is_('duplicate_of', 'null')
        )
        if since:
            query = query.gte('created_at', since)

        result = query.range(offset, offset + page_size - 1).execute()
        batch = result.data
        all_jobs.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size

    return all_jobs


def tokenize_title(title: str):
    """Extract lowercase unigrams and bigrams from a title."""
    # Normalize
    title = title.lower().strip()
    # Remove punctuation except hyphens and ampersands
    title = re.sub(r'[^\w\s\-&/]', ' ', title)
    words = title.split()

    unigrams = set(words)
    bigrams = set()
    for i in range(len(words) - 1):
        bigrams.add(f"{words[i]} {words[i+1]}")

    return unigrams, bigrams


def is_already_excluded(token: str) -> bool:
    """Check if a token is already covered by the exclude list."""
    token_lower = token.lower()
    for exc in EXCLUDE_TITLE_SUBSTRINGS:
        exc_lower = exc.lower()
        if exc_lower in token_lower or token_lower in exc_lower:
            return True
    return False


def would_collide_with_include(token: str) -> bool:
    """Check if excluding this token would block an include keyword."""
    token_lower = token.lower()
    for inc in INCLUDE_TITLE_SUBSTRINGS:
        inc_lower = inc.lower()
        if token_lower in inc_lower:
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description="Analyze triage fails for filter candidates")
    parser.add_argument('--min-count', type=int, default=3, help="Min occurrences to consider (default: 3)")
    parser.add_argument('--min-fail-rate', type=float, default=0.85, help="Min fail rate to flag (default: 0.85)")
    parser.add_argument('--since', type=str, default=None, help="Only analyze jobs created after this date (YYYY-MM-DD)")
    parser.add_argument('--output', type=str, default='_triage_fail_analysis.json', help="Output file")
    args = parser.parse_args()

    client = SupabaseClient()

    # --- Step 1: Fetch data ---
    print(f"Fetching scored jobs{f' since {args.since}' if args.since else ''}...")
    jobs = fetch_scored_jobs(client, args.since)
    print(f"  Total scored jobs: {len(jobs)}")

    fails = [j for j in jobs if j['resume_fit_score'] == 1]
    passes = [j for j in jobs if j['resume_fit_score'] != 1]
    print(f"  FAILs: {len(fails)}, PASSes: {len(passes)}")

    # --- Step 2: Separate fails that pass vs fail the current title filter ---
    # We care about fails that PASS the current title filter (i.e., triage catches them but hard filter doesn't)
    fails_passing_filter = []
    fails_caught_by_filter = 0
    for j in fails:
        title = j.get('title', '')
        if compute_title_filter_pass(title):
            fails_passing_filter.append(j)
        else:
            fails_caught_by_filter += 1

    print(f"  FAILs already caught by title filter: {fails_caught_by_filter}")
    print(f"  FAILs passing title filter (analysis target): {len(fails_passing_filter)}")

    # --- Step 3: Tokenize and count ---
    fail_unigram_counts = Counter()
    fail_bigram_counts = Counter()
    pass_unigram_counts = Counter()
    pass_bigram_counts = Counter()

    # Token -> list of sample titles
    fail_token_examples = defaultdict(list)

    for j in fails_passing_filter:
        title = j.get('title', '')
        unigrams, bigrams = tokenize_title(title)
        for u in unigrams:
            fail_unigram_counts[u] += 1
            if len(fail_token_examples[u]) < 5:
                fail_token_examples[u].append(title)
        for b in bigrams:
            fail_bigram_counts[b] += 1
            if len(fail_token_examples[b]) < 5:
                fail_token_examples[b].append(title)

    for j in passes:
        title = j.get('title', '')
        unigrams, bigrams = tokenize_title(title)
        for u in unigrams:
            pass_unigram_counts[u] += 1
        for b in bigrams:
            pass_bigram_counts[b] += 1

    # --- Step 4: Calculate fail rates ---
    all_tokens = set(fail_unigram_counts.keys()) | set(fail_bigram_counts.keys())

    candidates = []
    for token in all_tokens:
        fail_count = fail_unigram_counts.get(token, 0) + fail_bigram_counts.get(token, 0)
        # Avoid double-counting: use max of unigram/bigram
        fail_count = max(fail_unigram_counts.get(token, 0), fail_bigram_counts.get(token, 0))
        pass_count = max(pass_unigram_counts.get(token, 0), pass_bigram_counts.get(token, 0))

        total = fail_count + pass_count
        if total < args.min_count:
            continue

        fail_rate = fail_count / total if total > 0 else 0

        # Skip stopwords and very short tokens
        if token in {'the', 'and', 'of', 'a', 'an', 'in', 'to', 'for', 'at', 'on', 'or',
                     'is', 'it', 'be', 'by', 'as', 'with', 'from', 'not', 'but', 'are',
                     'was', 'has', 'had', 'do', 'does', 'did', 'will', 'can', 'may',
                     'this', 'that', 'each', 'all', 'any', 'i', 'ii', 'iii', 'iv', 'v',
                     '-', '&', '/', 'us', 'we', 'our', 'you', 'your', 'who', 'what',
                     'new', 'one', 'two', 'per'}:
            continue
        if len(token) <= 2:
            continue

        already_excluded = is_already_excluded(token)
        collides_include = would_collide_with_include(token)

        candidates.append({
            'token': token,
            'fail_count': fail_count,
            'pass_count': pass_count,
            'total': total,
            'fail_rate': round(fail_rate, 3),
            'already_excluded': already_excluded,
            'collides_with_include': collides_include,
            'examples': fail_token_examples.get(token, [])[:5],
        })

    # Sort by fail rate desc, then count desc
    candidates.sort(key=lambda x: (-x['fail_rate'], -x['fail_count']))

    # --- Step 5: Filter to actionable candidates ---
    new_candidates = [c for c in candidates
                      if c['fail_rate'] >= args.min_fail_rate
                      and not c['already_excluded']
                      and not c['collides_with_include']]

    # --- Step 6: Check include list for dead weight ---
    include_stats = []
    for inc_kw in INCLUDE_TITLE_SUBSTRINGS:
        inc_lower = inc_kw.lower()
        pass_hits = sum(1 for j in passes if inc_lower in j.get('title', '').lower())
        fail_hits = sum(1 for j in fails_passing_filter if inc_lower in j.get('title', '').lower())
        total_hits = pass_hits + fail_hits
        fail_rate = fail_hits / total_hits if total_hits > 0 else 0.0

        include_stats.append({
            'keyword': inc_kw,
            'pass_count': pass_hits,
            'fail_count': fail_hits,
            'total': total_hits,
            'fail_rate': round(fail_rate, 3),
        })

    # Sort by fail rate desc
    include_stats.sort(key=lambda x: (-x['fail_rate'], -x['fail_count']))
    dead_weight = [s for s in include_stats if s['fail_rate'] >= 0.5 and s['total'] >= 2]

    # --- Step 7: Print report ---
    print("\n" + "=" * 80)
    print("TRIAGE FAIL ANALYSIS REPORT")
    print("=" * 80)

    print(f"\n--- NEW EXCLUDE CANDIDATES (fail rate >= {args.min_fail_rate}, count >= {args.min_count}) ---")
    print(f"{'Token':<30} {'Fail':>5} {'Pass':>5} {'Total':>6} {'Rate':>6}  Examples")
    print("-" * 100)
    for c in new_candidates[:50]:
        examples_str = " | ".join(c['examples'][:3])
        print(f"{c['token']:<30} {c['fail_count']:>5} {c['pass_count']:>5} {c['total']:>6} {c['fail_rate']:>5.0%}  {examples_str[:80]}")

    print(f"\n--- INCLUDE LIST DEAD WEIGHT (fail rate >= 50%, count >= 2) ---")
    print(f"{'Keyword':<30} {'Pass':>5} {'Fail':>5} {'Total':>6} {'FailRate':>8}")
    print("-" * 70)
    for s in dead_weight:
        print(f"{s['keyword']:<30} {s['pass_count']:>5} {s['fail_count']:>5} {s['total']:>6} {s['fail_rate']:>7.0%}")

    # Bonus: titles that pass filter but fail triage, grouped loosely
    print(f"\n--- ALL FAIL TITLES PASSING CURRENT FILTER ({len(fails_passing_filter)} total) ---")
    # Group by first meaningful word
    title_groups = defaultdict(list)
    for j in fails_passing_filter:
        title = j.get('title', '')
        title_groups[title.lower()].append(j.get('company_name', ''))

    # Show unique titles sorted by frequency
    unique_titles = sorted(title_groups.items(), key=lambda x: -len(x[1]))
    for title, companies in unique_titles[:80]:
        print(f"  [{len(companies)}x] {title}  ({', '.join(companies[:3])})")

    # --- Step 8: Save full results ---
    output = {
        'generated_at': datetime.now().isoformat(),
        'params': {'min_count': args.min_count, 'min_fail_rate': args.min_fail_rate, 'since': args.since},
        'summary': {
            'total_scored': len(jobs),
            'total_fails': len(fails),
            'total_passes': len(passes),
            'fails_caught_by_filter': fails_caught_by_filter,
            'fails_passing_filter': len(fails_passing_filter),
        },
        'new_exclude_candidates': new_candidates[:100],
        'include_dead_weight': dead_weight,
        'all_candidates': candidates[:200],
    }

    with open(args.output, 'w') as f:
        json.dump(output, f, indent=2)
    print(f"\nFull results saved to {args.output}")


if __name__ == '__main__':
    main()
