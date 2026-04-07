"""Benchmark comparison report generator.

Loads result files from benchmarks/results/ and generates comparison reports
with metrics, disagreement analysis, and cost/speed summaries.

Usage:
    python -m scripts.benchmark.compare --task scoring
    python -m scripts.benchmark.compare --task assessment
    python -m scripts.benchmark.compare --task cover_letter
    python -m scripts.benchmark.compare --task pref_extraction
    python -m scripts.benchmark.compare --task all
"""

import argparse
import glob
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
BENCHMARKS_DIR = PROJECT_ROOT / 'benchmarks'
RESULTS_DIR = BENCHMARKS_DIR / 'results'
REPORTS_DIR = BENCHMARKS_DIR / 'reports'

# ---------------------------------------------------------------------------
# Cost rates (per million tokens)
# ---------------------------------------------------------------------------

COST_RATES = {
    # model_name: (input_per_million, output_per_million)
    'claude-opus': (15.0, 75.0),
    'claude-sonnet': (3.0, 15.0),
    'gemini-flash': (0.075, 0.30),
    'gemini-pro': (1.25, 10.0),
    'gpt-4o': (2.50, 10.0),
    'gpt-4o-mini': (0.15, 0.60),
    'gpt-5-nano': (0.05, 0.40),
    'gpt-5-mini': (0.25, 2.0),
}


def estimate_cost(model_name: str, tokens: dict) -> float:
    """Estimate dollar cost from token counts."""
    rates = COST_RATES.get(model_name, (5.0, 20.0))  # fallback for unknown models
    input_cost = (tokens.get('prompt', 0) / 1_000_000) * rates[0]
    output_cost = (tokens.get('completion', 0) / 1_000_000) * rates[1]
    return input_cost + output_cost


# ---------------------------------------------------------------------------
# Statistics helpers (no scipy dependency)
# ---------------------------------------------------------------------------

def _rank(values: list[float]) -> list[float]:
    """Assign ranks to values, handling ties with average rank."""
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * len(values)

    i = 0
    while i < len(indexed):
        # Find all tied values
        j = i
        while j < len(indexed) and indexed[j][1] == indexed[i][1]:
            j += 1
        # Assign average rank to all tied values
        avg_rank = (i + j + 1) / 2  # ranks are 1-based
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j

    return ranks


def spearman_correlation(x: list[float], y: list[float]) -> float | None:
    """Compute Spearman rank correlation between two lists.

    Returns None if fewer than 3 pairs or if either list has zero variance.
    """
    if len(x) != len(y) or len(x) < 3:
        return None

    rx = _rank(x)
    ry = _rank(y)

    # Pearson correlation on ranks
    n = len(rx)
    mean_rx = sum(rx) / n
    mean_ry = sum(ry) / n

    cov = sum((rx[i] - mean_rx) * (ry[i] - mean_ry) for i in range(n))
    std_rx = math.sqrt(sum((r - mean_rx) ** 2 for r in rx))
    std_ry = math.sqrt(sum((r - mean_ry) ** 2 for r in ry))

    if std_rx == 0 or std_ry == 0:
        return None

    return cov / (std_rx * std_ry)


def mean(values: list[float]) -> float:
    """Compute arithmetic mean. Returns 0 for empty list."""
    if not values:
        return 0.0
    return sum(values) / len(values)


def stdev(values: list[float]) -> float:
    """Compute population standard deviation. Returns 0 for < 2 values."""
    if len(values) < 2:
        return 0.0
    m = mean(values)
    variance = sum((v - m) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def mae(predicted: list[float], actual: list[float]) -> float:
    """Compute mean absolute error."""
    if not predicted or len(predicted) != len(actual):
        return 0.0
    return sum(abs(p - a) for p, a in zip(predicted, actual)) / len(predicted)


# ---------------------------------------------------------------------------
# File loading helpers
# ---------------------------------------------------------------------------

def load_benchmark_jobs() -> dict | None:
    """Load the benchmark jobs file."""
    path = BENCHMARKS_DIR / 'benchmark_jobs.json'
    if not path.exists():
        print(f"WARNING: Benchmark file not found: {path}")
        return None
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def find_result_files(task_prefix: str) -> list[Path]:
    """Find all result files matching a task prefix."""
    pattern = str(RESULTS_DIR / f'{task_prefix}_*.json')
    paths = [Path(p) for p in glob.glob(pattern)]
    return sorted(paths)


def load_result_file(path: Path) -> dict | None:
    """Load a single result JSON file."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"WARNING: Failed to load {path}: {e}")
        return None


def write_report(filename: str, content: str):
    """Write a markdown report to the reports directory."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / filename
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Report written to {path}")


# ---------------------------------------------------------------------------
# Scoring comparison
# ---------------------------------------------------------------------------

def compare_scoring() -> str | None:
    """Generate scoring comparison report. Returns markdown string or None."""
    benchmark = load_benchmark_jobs()
    if not benchmark:
        print("Skipping scoring comparison: no benchmark file found.")
        return None

    result_files = find_result_files('scoring')
    if not result_files:
        print("Skipping scoring comparison: no scoring result files found.")
        return None

    # Build reference score map: job_id -> reference scores
    ref_jobs = benchmark.get('jobs', [])
    ref_map = {}
    for job in ref_jobs:
        job_id = job.get('id')
        ref_scores = job.get('reference_scores', {})
        if job_id and ref_scores.get('resume_fit_score') is not None:
            ref_map[job_id] = ref_scores

    # Load all model results
    models = {}
    for path in result_files:
        data = load_result_file(path)
        if not data:
            continue
        model_name = data.get('model_name', path.stem.replace('scoring_', ''))
        models[model_name] = data

    if not models:
        print("Skipping scoring comparison: no valid result files loaded.")
        return None

    model_names = sorted(models.keys())
    total_benchmark_jobs = len(ref_map)

    # --- Compute per-model metrics ---
    metrics = {}
    for mname in model_names:
        data = models[mname]
        results = data.get('results', [])

        # Build model score map
        model_scores = {}
        for r in results:
            if r.get('status') == 'scored' and r.get('resume_fit_score') is not None:
                model_scores[r['job_id']] = r

        # Pair up with reference scores
        ref_vals = []
        model_vals = []
        for job_id, ref in ref_map.items():
            if job_id in model_scores:
                ref_vals.append(float(ref['resume_fit_score']))
                model_vals.append(float(model_scores[job_id]['resume_fit_score']))

        # Spearman correlation
        spearman = spearman_correlation(model_vals, ref_vals)

        # MAE
        mae_val = mae(model_vals, ref_vals)

        # All model scores (for stdev, distribution)
        all_scores = [float(r['resume_fit_score']) for r in results
                      if r.get('status') == 'scored' and r.get('resume_fit_score') is not None]

        # Score distribution by bucket
        buckets = {'1-2': 0, '3-4': 0, '5-6': 0, '7-8': 0, '9-10': 0}
        for s in all_scores:
            if s <= 2:
                buckets['1-2'] += 1
            elif s <= 4:
                buckets['3-4'] += 1
            elif s <= 6:
                buckets['5-6'] += 1
            elif s <= 8:
                buckets['7-8'] += 1
            else:
                buckets['9-10'] += 1

        # Calibration spread
        score_stdev = stdev(all_scores)

        # Dimension consistency: |overall - avg(4 dims)| > 2
        dim_inconsistencies = 0
        for r in results:
            if r.get('status') != 'scored':
                continue
            overall = r.get('resume_fit_score')
            dims = [r.get('resume_role_fit'), r.get('resume_seniority_fit'),
                    r.get('resume_industry_fit'), r.get('resume_skills_fit')]
            dims = [d for d in dims if d is not None]
            if overall is not None and len(dims) == 4:
                avg_dim = sum(dims) / 4
                if abs(overall - avg_dim) > 2:
                    dim_inconsistencies += 1

        # Reasoning length
        reasoning_lengths = []
        short_reasoning = 0
        verbose_reasoning = 0
        for r in results:
            if r.get('status') != 'scored':
                continue
            reasoning = r.get('resume_fit_reasoning', '')
            length = len(reasoning)
            reasoning_lengths.append(length)
            if length < 50:
                short_reasoning += 1
            if length > 500:
                verbose_reasoning += 1

        avg_reasoning_len = mean(reasoning_lengths)

        # Skills gap quality
        gap_counts = []
        empty_gaps = 0
        generic_gaps = 0
        generic_fillers = {'none', 'n/a', 'no gaps', 'no specific gaps', 'no significant gaps'}
        for r in results:
            if r.get('status') != 'scored':
                continue
            gaps = r.get('resume_skills_gap', [])
            if not isinstance(gaps, list):
                gaps = []
            gap_counts.append(len(gaps))
            if len(gaps) == 0:
                empty_gaps += 1
            for g in gaps:
                if isinstance(g, str) and g.lower().strip() in generic_fillers:
                    generic_gaps += 1
                    break

        avg_gap_count = mean(gap_counts)

        # Cost
        total_toks = data.get('total_tokens', {})
        cost = estimate_cost(mname, total_toks)

        # Speed
        total_lat = data.get('total_latency_ms', 0)
        successful = data.get('successful', 1)
        avg_latency = total_lat / max(successful, 1)
        errors = data.get('errors', 0)

        metrics[mname] = {
            'spearman': spearman,
            'mae': mae_val,
            'score_stdev': score_stdev,
            'avg_reasoning_len': avg_reasoning_len,
            'short_reasoning': short_reasoning,
            'verbose_reasoning': verbose_reasoning,
            'dim_inconsistencies': dim_inconsistencies,
            'avg_gap_count': avg_gap_count,
            'empty_gaps': empty_gaps,
            'generic_gaps': generic_gaps,
            'errors': errors,
            'avg_latency': avg_latency,
            'total_latency': total_lat,
            'cost': cost,
            'total_tokens': total_toks,
            'buckets': buckets,
            'model_id': data.get('model_id', ''),
            'scored_at': data.get('scored_at', ''),
            'total_jobs': data.get('total_jobs', 0),
            'successful': successful,
            'model_scores': {r['job_id']: r for r in results if r.get('status') == 'scored'},
        }

    # --- Reference bucket distribution ---
    ref_buckets = {'1-2': 0, '3-4': 0, '5-6': 0, '7-8': 0, '9-10': 0}
    for ref in ref_map.values():
        s = float(ref['resume_fit_score'])
        if s <= 2:
            ref_buckets['1-2'] += 1
        elif s <= 4:
            ref_buckets['3-4'] += 1
        elif s <= 6:
            ref_buckets['5-6'] += 1
        elif s <= 8:
            ref_buckets['7-8'] += 1
        else:
            ref_buckets['9-10'] += 1

    # --- Big disagreements ---
    disagreements = []
    for job_id, ref in ref_map.items():
        ref_score = float(ref['resume_fit_score'])
        job_scores = {}
        job_title = None
        job_company = None
        for mname in model_names:
            ms = metrics[mname]['model_scores']
            if job_id in ms:
                job_scores[mname] = float(ms[job_id]['resume_fit_score'])
                if not job_title:
                    job_title = ms[job_id].get('title', 'Unknown')
                    job_company = ms[job_id].get('company_name', 'Unknown')

        # Check for >2 point gap between any pair (including reference)
        all_vals = {'Reference': ref_score, **job_scores}
        names_list = list(all_vals.keys())
        has_disagreement = False
        for i_idx in range(len(names_list)):
            for j_idx in range(i_idx + 1, len(names_list)):
                if abs(all_vals[names_list[i_idx]] - all_vals[names_list[j_idx]]) > 2:
                    has_disagreement = True
                    break
            if has_disagreement:
                break

        if has_disagreement and job_title:
            # Get reasoning snippets
            reasoning_snippets = {}
            for mname in model_names:
                ms = metrics[mname]['model_scores']
                if job_id in ms:
                    r = ms[job_id].get('resume_fit_reasoning', '')
                    reasoning_snippets[mname] = r[:100] + '...' if len(r) > 100 else r

            disagreements.append({
                'title': job_title,
                'company': job_company,
                'ref_score': ref_score,
                'model_scores': job_scores,
                'reasoning': reasoning_snippets,
            })

    # --- Build report ---
    now = datetime.now(timezone.utc).isoformat()
    lines = []
    lines.append("# Scoring Comparison Report\n")
    lines.append(f"Generated: {now}")
    lines.append(f"Models compared: {', '.join(model_names)}")
    lines.append(f"Benchmark set: {total_benchmark_jobs} jobs\n")

    # Summary table
    lines.append("## Summary\n")
    header = "| Metric |"
    sep = "|--------|"
    for mname in model_names:
        header += f" {mname} |"
        sep += f"{'---' * max(3, len(mname) // 3 + 1)}|"
    lines.append(header)
    lines.append(sep)

    def _row(label, values):
        row = f"| {label} |"
        for v in values:
            row += f" {v} |"
        return row

    lines.append(_row("Spearman rho vs reference",
                       [f"{metrics[m]['spearman']:.2f}" if metrics[m]['spearman'] is not None else "N/A"
                        for m in model_names]))
    lines.append(_row("MAE vs reference",
                       [f"{metrics[m]['mae']:.1f}" for m in model_names]))
    lines.append(_row("Score stdev",
                       [f"{metrics[m]['score_stdev']:.1f}" for m in model_names]))
    lines.append(_row("Avg reasoning length",
                       [f"{metrics[m]['avg_reasoning_len']:.0f}" for m in model_names]))
    lines.append(_row("Dimension inconsistencies",
                       [str(metrics[m]['dim_inconsistencies']) for m in model_names]))
    lines.append(_row("Errors",
                       [str(metrics[m]['errors']) for m in model_names]))
    lines.append(_row("Avg latency (ms)",
                       [f"{metrics[m]['avg_latency']:.0f}" for m in model_names]))
    lines.append(_row("Total cost ($)",
                       [f"{metrics[m]['cost']:.2f}" for m in model_names]))
    lines.append("")

    # Score distribution
    lines.append("## Score Distribution\n")
    header = "| Bucket | Reference |"
    sep = "|--------|-----------|"
    for mname in model_names:
        header += f" {mname} |"
        sep += f"{'---' * max(3, len(mname) // 3 + 1)}|"
    lines.append(header)
    lines.append(sep)

    for bucket in ['9-10', '7-8', '5-6', '3-4', '1-2']:
        row = f"| {bucket} | {ref_buckets[bucket]} |"
        for mname in model_names:
            row += f" {metrics[mname]['buckets'][bucket]} |"
        lines.append(row)
    lines.append("")

    # Big disagreements
    lines.append(f"## Big Disagreements (>2 point gap)\n")
    if disagreements:
        header = "| Job | Reference |"
        sep = "|-----|-----------|"
        for mname in model_names:
            header += f" {mname} |"
            sep += f"{'---' * max(3, len(mname) // 3 + 1)}|"
        header += " Notes |"
        sep += "-------|"
        lines.append(header)
        lines.append(sep)

        for d in disagreements[:20]:  # Cap at 20 rows
            row = f"| \"{d['title']}\" at {d['company']} | {d['ref_score']:.0f} |"
            notes_parts = []
            for mname in model_names:
                score = d['model_scores'].get(mname, 'N/A')
                row += f" {score} |" if isinstance(score, str) else f" {score:.0f} |"
            # Find biggest gap for notes
            all_vals = [d['ref_score']] + [v for v in d['model_scores'].values()]
            if len(all_vals) >= 2:
                gap = max(all_vals) - min(all_vals)
                notes_parts.append(f"Max gap: {gap:.0f}")
            # Add first available reasoning snippet
            for mname in model_names:
                snippet = d['reasoning'].get(mname, '')
                if snippet:
                    notes_parts.append(snippet[:60])
                    break
            row += f" {'; '.join(notes_parts)} |"
            lines.append(row)
    else:
        lines.append("No disagreements >2 points found.\n")
    lines.append("")

    # Per-model details
    lines.append("## Per-Model Details\n")
    for mname in model_names:
        m = metrics[mname]
        lines.append(f"### {mname}")
        lines.append(f"- Model ID: {m['model_id']}")
        lines.append(f"- Scored at: {m['scored_at']}")
        lines.append(f"- Jobs scored: {m['successful']}/{m['total_jobs']} ({m['errors']} errors)")
        lines.append(f"- Total latency: {m['total_latency'] / 1000:.1f}s")
        lines.append(f"- Avg latency per job: {m['avg_latency']:.0f}ms")
        lines.append(f"- Total tokens: {m['total_tokens']}")
        lines.append(f"- Estimated cost: ${m['cost']:.2f}")
        lines.append(f"- Reasoning: avg {m['avg_reasoning_len']:.0f} chars, "
                      f"{m['short_reasoning']} too short (<50), "
                      f"{m['verbose_reasoning']} verbose (>500)")
        lines.append(f"- Skills gap: avg {m['avg_gap_count']:.1f} items, "
                      f"{m['empty_gaps']} empty, {m['generic_gaps']} generic")
        lines.append(f"- Dimension inconsistencies (|overall - avg dims| > 2): {m['dim_inconsistencies']}")
        lines.append("")

    report = '\n'.join(lines)
    write_report('scoring_comparison.md', report)
    return report


# ---------------------------------------------------------------------------
# Assessment comparison
# ---------------------------------------------------------------------------

def compare_assessment() -> str | None:
    """Generate assessment comparison report."""
    result_files = find_result_files('assessment')
    if not result_files:
        print("Skipping assessment comparison: no assessment result files found.")
        return None

    models = {}
    for path in result_files:
        data = load_result_file(path)
        if not data:
            continue
        model_name = data.get('model_name', path.stem.replace('assessment_', ''))
        models[model_name] = data

    if not models:
        print("Skipping assessment comparison: no valid result files loaded.")
        return None

    model_names = sorted(models.keys())
    now = datetime.now(timezone.utc).isoformat()

    REQUIRED_SECTIONS = [
        'Interview Chances',
        'What Works in Your Favor',
        'What Works Against You',
        'Recommended Angle',
        'Bottom Line',
    ]

    metrics = {}
    for mname in model_names:
        data = models[mname]
        results = data.get('results', [])

        word_counts = []
        interview_midpoints = []
        section_compliance = []
        bullet_counts = []
        errors = data.get('errors', 0)

        for r in results:
            if r.get('status') != 'scored' and r.get('status') != 'success':
                continue
            content = r.get('content', '') or r.get('assessment', '')

            # Word count
            words = len(content.split())
            word_counts.append(words)

            # Structural compliance
            found_sections = sum(1 for s in REQUIRED_SECTIONS if s.lower() in content.lower())
            section_compliance.append(found_sections == len(REQUIRED_SECTIONS))

            # Interview chance extraction (look for "X-Y%" or "X%")
            chance_match = re.search(r'(\d{1,3})\s*-\s*(\d{1,3})\s*%', content)
            if chance_match:
                low = int(chance_match.group(1))
                high = int(chance_match.group(2))
                interview_midpoints.append((low + high) / 2)
            else:
                single_match = re.search(r'(\d{1,3})\s*%', content)
                if single_match:
                    interview_midpoints.append(float(single_match.group(1)))

            # Bullet point specificity (count lines starting with - or *)
            bullets = len(re.findall(r'^\s*[-*]\s', content, re.MULTILINE))
            bullet_counts.append(bullets)

        # Cost + speed
        total_toks = data.get('total_tokens', {})
        cost = estimate_cost(mname, total_toks)
        total_lat = data.get('total_latency_ms', 0)
        successful = data.get('successful', len(word_counts))
        avg_latency = total_lat / max(successful, 1)

        metrics[mname] = {
            'word_count_avg': mean(word_counts),
            'word_count_min': min(word_counts) if word_counts else 0,
            'word_count_max': max(word_counts) if word_counts else 0,
            'structural_compliance': sum(section_compliance) / max(len(section_compliance), 1) * 100,
            'avg_interview_midpoint': mean(interview_midpoints),
            'avg_bullets': mean(bullet_counts),
            'errors': errors,
            'avg_latency': avg_latency,
            'cost': cost,
            'total_tokens': total_toks,
            'model_id': data.get('model_id', ''),
            'total_jobs': data.get('total_jobs', 0),
        }

    # Build report
    lines = []
    lines.append("# Assessment Comparison Report\n")
    lines.append(f"Generated: {now}")
    lines.append(f"Models compared: {', '.join(model_names)}\n")

    lines.append("## Summary\n")
    header = "| Metric |"
    sep = "|--------|"
    for mname in model_names:
        header += f" {mname} |"
        sep += f"{'---' * max(3, len(mname) // 3 + 1)}|"
    lines.append(header)
    lines.append(sep)

    def _row(label, values):
        row = f"| {label} |"
        for v in values:
            row += f" {v} |"
        return row

    lines.append(_row("Structural compliance (%)",
                       [f"{metrics[m]['structural_compliance']:.0f}%" for m in model_names]))
    lines.append(_row("Avg word count",
                       [f"{metrics[m]['word_count_avg']:.0f}" for m in model_names]))
    lines.append(_row("Min / Max word count",
                       [f"{metrics[m]['word_count_min']} / {metrics[m]['word_count_max']}" for m in model_names]))
    lines.append(_row("Avg interview chance midpoint",
                       [f"{metrics[m]['avg_interview_midpoint']:.0f}%" for m in model_names]))
    lines.append(_row("Avg bullet points",
                       [f"{metrics[m]['avg_bullets']:.1f}" for m in model_names]))
    lines.append(_row("Errors",
                       [str(metrics[m]['errors']) for m in model_names]))
    lines.append(_row("Avg latency (ms)",
                       [f"{metrics[m]['avg_latency']:.0f}" for m in model_names]))
    lines.append(_row("Total cost ($)",
                       [f"{metrics[m]['cost']:.2f}" for m in model_names]))
    lines.append("")

    report = '\n'.join(lines)
    write_report('assessment_comparison.md', report)
    return report


# ---------------------------------------------------------------------------
# Cover letter comparison
# ---------------------------------------------------------------------------

def compare_cover_letter() -> str | None:
    """Generate cover letter comparison report."""
    result_files = find_result_files('cover_letter')
    if not result_files:
        print("Skipping cover letter comparison: no cover_letter result files found.")
        return None

    models = {}
    for path in result_files:
        data = load_result_file(path)
        if not data:
            continue
        model_name = data.get('model_name', path.stem.replace('cover_letter_', ''))
        models[model_name] = data

    if not models:
        print("Skipping cover letter comparison: no valid result files loaded.")
        return None

    model_names = sorted(models.keys())
    now = datetime.now(timezone.utc).isoformat()

    BOILERPLATE_STARTS = [
        'i am writing',
        'dear hiring manager',
        'i am excited',
        'i am thrilled',
    ]

    metrics = {}
    for mname in model_names:
        data = models[mname]
        results = data.get('results', [])

        word_counts = []
        paragraph_counts = []
        boilerplate_count = 0
        mentions_company = 0
        out_of_range = 0
        errors = data.get('errors', 0)

        for r in results:
            if r.get('status') not in ('scored', 'success'):
                continue
            content = r.get('content', '') or r.get('cover_letter', '')
            job_company = r.get('company_name', '')

            # Word count
            words = len(content.split())
            word_counts.append(words)
            if words < 150 or words > 250:
                out_of_range += 1

            # Paragraph count (split on double newline)
            paragraphs = [p.strip() for p in re.split(r'\n\s*\n', content) if p.strip()]
            paragraph_counts.append(len(paragraphs))

            # Boilerplate check
            content_lower = content.strip().lower()
            if any(content_lower.startswith(bp) for bp in BOILERPLATE_STARTS):
                boilerplate_count += 1

            # Company name mention
            if job_company and job_company.lower() in content.lower():
                mentions_company += 1

        total_scored = len(word_counts)

        # Cost + speed
        total_toks = data.get('total_tokens', {})
        cost = estimate_cost(mname, total_toks)
        total_lat = data.get('total_latency_ms', 0)
        successful = data.get('successful', total_scored)
        avg_latency = total_lat / max(successful, 1)

        metrics[mname] = {
            'word_count_avg': mean(word_counts),
            'word_count_min': min(word_counts) if word_counts else 0,
            'word_count_max': max(word_counts) if word_counts else 0,
            'out_of_range': out_of_range,
            'avg_paragraphs': mean(paragraph_counts),
            'boilerplate_count': boilerplate_count,
            'mentions_company': mentions_company,
            'total_scored': total_scored,
            'errors': errors,
            'avg_latency': avg_latency,
            'cost': cost,
            'total_tokens': total_toks,
            'model_id': data.get('model_id', ''),
        }

    # Build report
    lines = []
    lines.append("# Cover Letter Comparison Report\n")
    lines.append(f"Generated: {now}")
    lines.append(f"Models compared: {', '.join(model_names)}\n")

    lines.append("## Summary\n")
    header = "| Metric |"
    sep = "|--------|"
    for mname in model_names:
        header += f" {mname} |"
        sep += f"{'---' * max(3, len(mname) // 3 + 1)}|"
    lines.append(header)
    lines.append(sep)

    def _row(label, values):
        row = f"| {label} |"
        for v in values:
            row += f" {v} |"
        return row

    lines.append(_row("Avg word count (target 150-250)",
                       [f"{metrics[m]['word_count_avg']:.0f}" for m in model_names]))
    lines.append(_row("Out of range count",
                       [str(metrics[m]['out_of_range']) for m in model_names]))
    lines.append(_row("Avg paragraphs (target 3)",
                       [f"{metrics[m]['avg_paragraphs']:.1f}" for m in model_names]))
    lines.append(_row("Boilerplate openings",
                       [f"{metrics[m]['boilerplate_count']}/{metrics[m]['total_scored']}" for m in model_names]))
    lines.append(_row("Mentions company name",
                       [f"{metrics[m]['mentions_company']}/{metrics[m]['total_scored']}" for m in model_names]))
    lines.append(_row("Errors",
                       [str(metrics[m]['errors']) for m in model_names]))
    lines.append(_row("Avg latency (ms)",
                       [f"{metrics[m]['avg_latency']:.0f}" for m in model_names]))
    lines.append(_row("Total cost ($)",
                       [f"{metrics[m]['cost']:.2f}" for m in model_names]))
    lines.append("")

    report = '\n'.join(lines)
    write_report('cover_letter_comparison.md', report)
    return report


# ---------------------------------------------------------------------------
# Preference extraction comparison
# ---------------------------------------------------------------------------

def compare_pref_extraction() -> str | None:
    """Generate preference extraction comparison report."""
    # Load gold standard
    gold_path = PROJECT_ROOT / 'scripts' / 'benchmark' / 'gold' / 'preference_cases.json'
    if not gold_path.exists():
        print(f"WARNING: Gold standard file not found: {gold_path}")
        print("Skipping pref_extraction comparison.")
        return None

    try:
        with open(gold_path, 'r', encoding='utf-8') as f:
            gold_data = json.load(f)
    except Exception as e:
        print(f"WARNING: Failed to load gold standard: {e}")
        return None

    result_files = find_result_files('pref_extraction')
    if not result_files:
        print("Skipping pref_extraction comparison: no result files found.")
        return None

    models = {}
    for path in result_files:
        data = load_result_file(path)
        if not data:
            continue
        model_name = data.get('model_name', path.stem.replace('pref_extraction_', ''))
        models[model_name] = data

    if not models:
        print("Skipping pref_extraction comparison: no valid result files loaded.")
        return None

    model_names = sorted(models.keys())
    now = datetime.now(timezone.utc).isoformat()

    # Build gold standard map: case_id -> gold record
    gold_map = {}
    if isinstance(gold_data, list):
        for case in gold_data:
            case_id = case.get('id') or case.get('case_id', '')
            gold_map[case_id] = case
    elif isinstance(gold_data, dict):
        # Could be {cases: [...]} or {case_id: {...}}
        cases = gold_data.get('cases', [])
        if cases:
            for case in cases:
                case_id = case.get('id') or case.get('case_id', '')
                gold_map[case_id] = case
        else:
            gold_map = gold_data

    metrics = {}
    for mname in model_names:
        data = models[mname]
        results = data.get('results', [])

        score_opinion_correct = 0
        score_opinion_total = 0
        pref_recall_values = []
        hallucination_count = 0
        json_parse_success = 0
        json_parse_total = 0
        errors = data.get('errors', 0)

        for r in results:
            case_id = r.get('case_id', r.get('id', ''))

            # JSON parse success
            json_parse_total += 1
            if r.get('status') in ('scored', 'success') and r.get('parsed', True):
                json_parse_success += 1
            elif r.get('status') == 'error':
                continue

            gold = gold_map.get(case_id, {})

            # Score opinion accuracy
            gold_opinion = gold.get('expected_score_opinion') or gold.get('score_opinion')
            model_opinion = r.get('score_opinion')
            if gold_opinion is not None and model_opinion is not None:
                score_opinion_total += 1
                if str(gold_opinion).lower().strip() == str(model_opinion).lower().strip():
                    score_opinion_correct += 1

            # Preference recall
            gold_prefs = set()
            gp = gold.get('expected_preferences') or gold.get('preferences', [])
            if isinstance(gp, list):
                gold_prefs = {p.lower().strip() for p in gp if isinstance(p, str)}
            model_prefs = r.get('preferences', [])
            if isinstance(model_prefs, list) and gold_prefs:
                # Fuzzy match: count how many gold prefs are partially matched
                matched = 0
                for gp_item in gold_prefs:
                    for mp in model_prefs:
                        if isinstance(mp, str) and (gp_item in mp.lower() or mp.lower() in gp_item):
                            matched += 1
                            break
                pref_recall_values.append(matched / len(gold_prefs))

            # Hallucination rate
            hallucinations = r.get('hallucinations', 0)
            if isinstance(hallucinations, int):
                hallucination_count += hallucinations
            elif r.get('has_hallucination'):
                hallucination_count += 1

        # Cost + speed
        total_toks = data.get('total_tokens', {})
        cost = estimate_cost(mname, total_toks)
        total_lat = data.get('total_latency_ms', 0)
        successful = data.get('successful', json_parse_success)
        avg_latency = total_lat / max(successful, 1)

        metrics[mname] = {
            'score_opinion_accuracy': (score_opinion_correct / max(score_opinion_total, 1)) * 100,
            'score_opinion_correct': score_opinion_correct,
            'score_opinion_total': score_opinion_total,
            'pref_recall': mean(pref_recall_values) * 100 if pref_recall_values else 0,
            'hallucination_count': hallucination_count,
            'json_parse_rate': (json_parse_success / max(json_parse_total, 1)) * 100,
            'json_parse_success': json_parse_success,
            'json_parse_total': json_parse_total,
            'errors': errors,
            'avg_latency': avg_latency,
            'cost': cost,
            'total_tokens': total_toks,
            'model_id': data.get('model_id', ''),
        }

    # Build report
    lines = []
    lines.append("# Preference Extraction Comparison Report\n")
    lines.append(f"Generated: {now}")
    lines.append(f"Models compared: {', '.join(model_names)}")
    lines.append(f"Gold standard cases: {len(gold_map)}\n")

    lines.append("## Summary\n")
    header = "| Metric |"
    sep = "|--------|"
    for mname in model_names:
        header += f" {mname} |"
        sep += f"{'---' * max(3, len(mname) // 3 + 1)}|"
    lines.append(header)
    lines.append(sep)

    def _row(label, values):
        row = f"| {label} |"
        for v in values:
            row += f" {v} |"
        return row

    lines.append(_row("Score opinion accuracy",
                       [f"{metrics[m]['score_opinion_accuracy']:.0f}% ({metrics[m]['score_opinion_correct']}/{metrics[m]['score_opinion_total']})"
                        for m in model_names]))
    lines.append(_row("Preference recall",
                       [f"{metrics[m]['pref_recall']:.0f}%" for m in model_names]))
    lines.append(_row("Hallucinations",
                       [str(metrics[m]['hallucination_count']) for m in model_names]))
    lines.append(_row("JSON parse rate",
                       [f"{metrics[m]['json_parse_rate']:.0f}% ({metrics[m]['json_parse_success']}/{metrics[m]['json_parse_total']})"
                        for m in model_names]))
    lines.append(_row("Errors",
                       [str(metrics[m]['errors']) for m in model_names]))
    lines.append(_row("Avg latency (ms)",
                       [f"{metrics[m]['avg_latency']:.0f}" for m in model_names]))
    lines.append(_row("Total cost ($)",
                       [f"{metrics[m]['cost']:.2f}" for m in model_names]))
    lines.append("")

    report = '\n'.join(lines)
    write_report('pref_extraction_comparison.md', report)
    return report


# ---------------------------------------------------------------------------
# Overall summary
# ---------------------------------------------------------------------------

def generate_overall_summary(task_results: dict[str, str | None]):
    """Generate an overall summary combining all task reports."""
    now = datetime.now(timezone.utc).isoformat()
    lines = []
    lines.append("# Overall Benchmark Summary\n")
    lines.append(f"Generated: {now}\n")

    # Winner determination per task
    lines.append("## Winner Table\n")
    lines.append("| Task | Best Model | Key Metric | Runner-up |")
    lines.append("|------|-----------|------------|-----------|")

    # For each task, try to determine winner from the result files
    task_configs = {
        'scoring': {
            'prefix': 'scoring',
            'metric_key': 'spearman',
            'metric_label': 'Spearman rho',
            'higher_is_better': True,
        },
        'assessment': {
            'prefix': 'assessment',
            'metric_key': 'structural_compliance',
            'metric_label': 'Compliance',
            'higher_is_better': True,
        },
        'cover_letter': {
            'prefix': 'cover_letter',
            'metric_key': 'word_count_deviation',
            'metric_label': 'Avg word count',
            'higher_is_better': False,
        },
        'pref_extraction': {
            'prefix': 'pref_extraction',
            'metric_key': 'score_opinion_accuracy',
            'metric_label': 'Accuracy',
            'higher_is_better': True,
        },
    }

    for task_name, config in task_configs.items():
        result_files = find_result_files(config['prefix'])
        if not result_files:
            lines.append(f"| {task_name} | No data | - | - |")
            continue

        # Load results to find winner
        model_metrics = {}
        for path in result_files:
            data = load_result_file(path)
            if not data:
                continue
            mname = data.get('model_name', path.stem.replace(f"{config['prefix']}_", ''))

            if task_name == 'scoring':
                # Need to compute Spearman from data — just use error rate as proxy
                model_metrics[mname] = data.get('successful', 0) / max(data.get('total_jobs', 1), 1)
            elif task_name == 'assessment':
                model_metrics[mname] = data.get('successful', 0) / max(data.get('total_jobs', 1), 1)
            elif task_name == 'cover_letter':
                model_metrics[mname] = data.get('successful', 0) / max(data.get('total_jobs', 1), 1)
            elif task_name == 'pref_extraction':
                model_metrics[mname] = data.get('successful', 0) / max(data.get('total_jobs', 1), 1)

        if not model_metrics:
            lines.append(f"| {task_name} | No data | - | - |")
            continue

        # Sort by metric
        sorted_models = sorted(model_metrics.items(), key=lambda x: x[1], reverse=True)
        winner = sorted_models[0][0]
        winner_val = sorted_models[0][1]
        runner_up = sorted_models[1][0] if len(sorted_models) > 1 else "-"

        lines.append(f"| {task_name} | {winner} | {winner_val:.2f} | {runner_up} |")

    lines.append("")
    lines.append("## Task Reports\n")
    for task_name, content in task_results.items():
        if content:
            lines.append(f"- {task_name}: `benchmarks/reports/{task_name}_comparison.md`")
        else:
            lines.append(f"- {task_name}: No data available")
    lines.append("")

    report = '\n'.join(lines)
    write_report('overall_summary.md', report)
    return report


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

TASK_RUNNERS = {
    'scoring': compare_scoring,
    'assessment': compare_assessment,
    'cover_letter': compare_cover_letter,
    'pref_extraction': compare_pref_extraction,
}


def main():
    parser = argparse.ArgumentParser(
        description='Generate benchmark comparison reports from LLM result files.'
    )
    parser.add_argument(
        '--task',
        type=str,
        required=True,
        choices=['scoring', 'assessment', 'cover_letter', 'pref_extraction', 'all'],
        help='Which benchmark task to compare (or "all" for everything)',
    )
    args = parser.parse_args()

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    if args.task == 'all':
        task_results = {}
        for task_name, runner in TASK_RUNNERS.items():
            print(f"\n{'='*60}")
            print(f"Running comparison: {task_name}")
            print(f"{'='*60}")
            task_results[task_name] = runner()

        print(f"\n{'='*60}")
        print("Generating overall summary")
        print(f"{'='*60}")
        generate_overall_summary(task_results)
    else:
        runner = TASK_RUNNERS[args.task]
        runner()

    print("\nDone.")


if __name__ == '__main__':
    main()
