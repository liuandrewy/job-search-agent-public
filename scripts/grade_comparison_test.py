#!/usr/bin/env python3
"""Grade comparison test: v2 baseline vs v3 prompt across DeepSeek + Claude subagents.

Workflow:
    1. PREP: Fetch jobs, build v3 prompts, save to disk, call DeepSeek API
       py scripts/grade_comparison_test.py prep [--job-ids ...]

    2. SUBAGENTS: Claude Code launches haiku/sonnet/opus subagents that read
       prompt files and write result JSON files (handled outside this script)

    3. REPORT: Read all result files and generate comparison report
       py scripts/grade_comparison_test.py report --run-dir <dir>
"""

import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from scripts.jd_grade_helper import (
    INDUSTRY_ADJ,
    VALID_GRADES,
    _build_single_grade_prompt,
    _extract_json_from_response,
    _read_candidate_inputs,
    normalize_jd_requirements,
)
from src.storage.supabase_client import SupabaseClient

# ── Test job IDs (previously audited, have v2 deepseek grades) ──────────────
DEFAULT_TEST_IDS = [
    "4ddeb5fb-2a4a-4cb8-9fc0-2db3b75500f1",  # Uber Eats Strategic Ops Mgr (97% v2)
    "a78c1bca-7fe4-4713-bb2b-f73cb59c9662",  # FlowFuse Technical PM (95% v2)
    "f342fa33-b7fa-4333-8b9d-19045651675e",  # DoorDash Sr Mgr Marketplace TX (85% v2)
    "149983ff-ce8a-4dd8-82ba-e115dff7a96a",  # Filmhub BizOps & Analytics (72% v2)
    "447601e0-e37d-4f46-ada6-7a3c50532a40",  # Commure Sr Ops Mgr (64% v2)
]

OUTPUT_DIR = PROJECT_ROOT / "artifacts" / "grade_comparison_test"


def _log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


# ── Coverage computation ────────────────────────────────────────────────────

def _compute_coverage(grades: list, industry_fit: str) -> dict:
    counts = Counter(g["grade"] for g in grades)
    strong = counts.get("strong_match", 0)
    match = counts.get("match", 0)
    partial = counts.get("partial", 0)
    gap = counts.get("gap", 0)
    total = len(grades)

    if total == 0:
        return {"coverage": 0, "raw_coverage": 0, "strong": 0, "match": 0,
                "partial": 0, "gap": 0, "total": 0, "strong_pct": 0,
                "industry_fit": industry_fit, "industry_adj": 0}

    raw = (strong * 1.0 + match * 0.75 + partial * 0.4) / total * 100
    adj = INDUSTRY_ADJ.get(industry_fit, 0)
    coverage = max(0, min(100, round(raw + adj)))

    return {
        "coverage": coverage,
        "raw_coverage": round(raw, 1),
        "strong": strong,
        "match": match,
        "partial": partial,
        "gap": gap,
        "total": total,
        "strong_pct": round(strong / total * 100, 1),
        "industry_fit": industry_fit,
        "industry_adj": adj,
    }


def _grade_distribution_str(stats: dict) -> str:
    t = stats["total"]
    if t == 0:
        return "no grades"
    return (
        f"strong={stats['strong']}({stats['strong_pct']:.0f}%) "
        f"match={stats['match']} partial={stats['partial']} gap={stats['gap']} "
        f"| coverage={stats['coverage']}% (raw {stats['raw_coverage']}% {stats['industry_adj']:+d}%)"
    )


# ── DB access ───────────────────────────────────────────────────────────────

def fetch_test_jobs(job_ids: list[str]) -> list[dict]:
    db = SupabaseClient()
    result = db.client.table("jobs").select(
        "id, title, company_name, location, description_full, jd_requirements"
    ).in_("id", job_ids).execute()

    jobs_by_id = {j["id"]: j for j in (result.data or [])}
    missing = [jid for jid in job_ids if jid not in jobs_by_id]
    if missing:
        raise ValueError(f"Jobs not found: {missing}")

    jobs = []
    for jid in job_ids:
        job = dict(jobs_by_id[jid])
        job["jd_requirements"] = normalize_jd_requirements(job.get("jd_requirements"))
        jobs.append(job)
    return jobs


def fetch_v2_baselines(job_ids: list[str]) -> dict:
    db = SupabaseClient()
    result = db.client.table("requirement_matches").select(
        "job_id, model, grades, summary, strong_match_count, match_count, "
        "partial_count, gap_count, industry_fit, industry_overlap, company_domain, prompt_version"
    ).in_("job_id", job_ids).like("model", "%deepseek%").execute()

    return {row["job_id"]: row for row in (result.data or [])}


# ── DeepSeek API caller ────────────────────────────────────────────────────

def _call_deepseek(prompt: str) -> dict:
    from openai import OpenAI

    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set")

    client = OpenAI(
        api_key=api_key,
        base_url=os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        default_headers={"X-Title": "grade-comparison-test"},
    )

    started = time.time()
    response = client.chat.completions.create(
        model="deepseek/deepseek-v3.2",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=16384,
    )
    elapsed = round(time.time() - started, 2)

    choice = response.choices[0]
    content = choice.message.content or ""
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )

    usage = getattr(response, "usage", None)
    return {
        "content": content,
        "finish_reason": getattr(choice, "finish_reason", None),
        "elapsed_seconds": elapsed,
        "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
        "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
    }


# ── Report generation ──────────────────────────────────────────────────────

def _load_result_file(path: Path) -> dict | None:
    """Load a parsed result JSON and compute stats."""
    if not path.exists():
        return None
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

    grades = parsed.get("grades", [])
    valid = all(isinstance(g, dict) and g.get("grade") in VALID_GRADES for g in grades)
    if not valid or not grades:
        return None

    industry_fit = parsed.get("industry_fit", "moderate")
    stats = _compute_coverage(grades, industry_fit)
    return {
        "status": "ok",
        "grades": grades,
        "industry_fit": industry_fit,
        "industry_overlap": parsed.get("industry_overlap", []),
        "company_domain": parsed.get("company_domain", []),
        "summary": parsed.get("summary", ""),
        "stats": stats,
    }


def generate_report(run_dir: Path) -> str:
    """Generate comparison report from all files in a run directory."""
    jobs = json.loads((run_dir / "jobs.json").read_text(encoding="utf-8"))
    job_ids = [j["id"] for j in jobs]

    # Load v2 baselines
    v2_baselines = {}
    v2_dir = run_dir / "v2_baseline"
    if v2_dir.exists():
        for f in v2_dir.glob("*.json"):
            data = json.loads(f.read_text(encoding="utf-8"))
            if "job_id" in data:
                v2_baselines[data["job_id"]] = data

    # Discover model directories (anything with _parsed.json files, not v2_baseline/prompts)
    skip_dirs = {"v2_baseline", "prompts"}
    model_labels = []
    for d in sorted(run_dir.iterdir()):
        if d.is_dir() and d.name not in skip_dirs and any(d.glob("*_parsed.json")):
            model_labels.append(d.name)

    # Load job requirements from DB for requirement text
    db_jobs = {}
    try:
        db = SupabaseClient()
        result = db.client.table("jobs").select(
            "id, title, company_name, location, jd_requirements"
        ).in_("id", job_ids).execute()
        for row in (result.data or []):
            row["jd_requirements"] = normalize_jd_requirements(row.get("jd_requirements"))
            db_jobs[row["id"]] = row
    except Exception:
        pass  # Fall back to jobs.json metadata if DB unavailable

    # Load results per model per job
    results = {}
    for job_meta in jobs:
        jid = job_meta["id"]
        results[jid] = {}
        for ml in model_labels:
            parsed_path = run_dir / ml / f"{jid[:8]}_parsed.json"
            r = _load_result_file(parsed_path)
            if r:
                results[jid][ml] = r

    # ── Build report ──
    lines = [
        "# Grade Comparison Test: v2 Baseline vs v3 Prompt",
        f"\nGenerated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"Models tested: {', '.join(model_labels)}",
        f"Jobs tested: {len(jobs)}",
        "",
        "## Summary Table",
        "",
        "| Job | " + " | ".join(["v2 baseline"] + model_labels) + " |",
        "|-----|" + "|".join(["-----"] * (len(model_labels) + 1)) + "|",
    ]

    for job_meta in jobs:
        jid = job_meta["id"]
        short = f"{job_meta.get('company_name', '?')[:15]} — {job_meta.get('title', '?')[:25]}"

        # v2 cell
        v2 = v2_baselines.get(jid)
        if v2:
            total = (v2["strong_match_count"] + v2["match_count"] +
                     v2["partial_count"] + v2["gap_count"])
            if total > 0:
                raw = (v2["strong_match_count"] * 1.0 + v2["match_count"] * 0.75 +
                       v2["partial_count"] * 0.4) / total * 100
                adj = INDUSTRY_ADJ.get(v2.get("industry_fit", "moderate"), 0)
                v2_cov = max(0, min(100, round(raw + adj)))
                v2_sp = round(v2["strong_match_count"] / total * 100)
                v2_cell = f"{v2_cov}% ({v2_sp}% str)"
            else:
                v2_cell = "empty"
        else:
            v2_cell = "n/a"

        cells = [v2_cell]
        for ml in model_labels:
            r = results.get(jid, {}).get(ml)
            if r and r.get("status") == "ok":
                s = r["stats"]
                cells.append(f"{s['coverage']}% ({s['strong_pct']:.0f}% str)")
            else:
                cells.append("—")

        lines.append(f"| {short} | " + " | ".join(cells) + " |")

    # ── Detailed per-job comparison ──
    lines.extend(["", "---", "", "## Detailed Per-Job Comparison"])

    for job_meta in jobs:
        jid = job_meta["id"]
        db_job = db_jobs.get(jid, {})
        reqs = {r["id"]: r for r in (db_job.get("jd_requirements") or [])}
        title = db_job.get("title", job_meta.get("title", "?"))
        company = db_job.get("company_name", job_meta.get("company_name", "?"))

        lines.extend(["", f"### {title} at {company}",
                       f"Reqs: {len(reqs)}", ""])

        # Collect all grades
        all_grades = {}
        v2 = v2_baselines.get(jid, {})
        v2_grades_list = v2.get("grades", [])
        all_grades["v2"] = {g["requirement_id"]: g for g in v2_grades_list} if v2_grades_list else {}
        for ml in model_labels:
            r = results.get(jid, {}).get(ml, {})
            gl = r.get("grades", [])
            all_grades[ml] = {g["requirement_id"]: g for g in gl}

        header = ["v2"] + model_labels
        lines.append("| # | Requirement | " + " | ".join(header) + " |")
        lines.append("|---|-------------|" + "|".join(["-----"] * len(header)) + "|")

        abbrev_map = {"strong_match": "STRONG", "match": "MATCH", "partial": "PARTIAL", "gap": "GAP"}
        for req_id in sorted(reqs.keys()):
            req = reqs[req_id]
            req_text = req["text"][:50].replace("|", "/")
            flag = " **R**" if req.get("required") else ""

            cells = []
            for h in header:
                g = all_grades.get(h, {}).get(req_id, {})
                cells.append(abbrev_map.get(g.get("grade", "—"), "—"))

            lines.append(f"| {req_id} | {req_text}{flag} | " + " | ".join(cells) + " |")

        # Notable disagreements
        lines.extend(["", "**Notable v2→v3 downgrades (2+ levels):**"])
        v2g = all_grades.get("v2", {})
        rank = {"strong_match": 3, "match": 2, "partial": 1, "gap": 0}
        found_any = False
        for req_id in sorted(reqs.keys()):
            v2_grade = v2g.get(req_id, {}).get("grade", "—")
            for ml in model_labels:
                v3_g = all_grades.get(ml, {}).get(req_id, {})
                v3_grade = v3_g.get("grade", "—")
                if (v2_grade in VALID_GRADES and v3_grade in VALID_GRADES
                        and rank.get(v2_grade, 0) - rank.get(v3_grade, 0) >= 2):
                    req_text = reqs.get(req_id, {}).get("text", "?")[:80]
                    reasoning = v3_g.get("reasoning", "")
                    lines.append(f"- Req {req_id} ({req_text}): v2={v2_grade} → {ml}={v3_grade}")
                    if reasoning:
                        lines.append(f"  > {reasoning[:200]}")
                    found_any = True
        if not found_any:
            lines.append("- None")

    # ── Aggregate stats ──
    lines.extend(["", "---", "", "## Aggregate Statistics", "",
                   "| Model | Avg Coverage | Avg strong% | Avg match% | Avg partial% | Avg gap% |",
                   "|-------|-------------|------------|-----------|-------------|---------|"])

    for ml in ["v2"] + model_labels:
        coverages, strongs, matches, partials, gaps = [], [], [], [], []
        for job_meta in jobs:
            jid = job_meta["id"]
            if ml == "v2":
                v2 = v2_baselines.get(jid)
                if v2:
                    total = (v2["strong_match_count"] + v2["match_count"] +
                             v2["partial_count"] + v2["gap_count"])
                    if total > 0:
                        raw = (v2["strong_match_count"] * 1.0 + v2["match_count"] * 0.75 +
                               v2["partial_count"] * 0.4) / total * 100
                        adj = INDUSTRY_ADJ.get(v2.get("industry_fit", "moderate"), 0)
                        coverages.append(max(0, min(100, round(raw + adj))))
                        strongs.append(v2["strong_match_count"] / total * 100)
                        matches.append(v2["match_count"] / total * 100)
                        partials.append(v2["partial_count"] / total * 100)
                        gaps.append(v2["gap_count"] / total * 100)
            else:
                r = results.get(jid, {}).get(ml, {})
                if r and r.get("status") == "ok":
                    s = r["stats"]
                    coverages.append(s["coverage"])
                    strongs.append(s["strong_pct"])
                    matches.append(s["match"] / s["total"] * 100 if s["total"] else 0)
                    partials.append(s["partial"] / s["total"] * 100 if s["total"] else 0)
                    gaps.append(s["gap"] / s["total"] * 100 if s["total"] else 0)

        n = len(coverages)
        if n == 0:
            lines.append(f"| {ml} | — | — | — | — | — |")
        else:
            lines.append(
                f"| {ml} | {sum(coverages)/n:.0f}% | {sum(strongs)/n:.0f}% | "
                f"{sum(matches)/n:.0f}% | {sum(partials)/n:.0f}% | {sum(gaps)/n:.0f}% |"
            )

    report = "\n".join(lines) + "\n"
    report_path = run_dir / "comparison_report.md"
    report_path.write_text(report, encoding="utf-8")
    _log(f"Report saved: {report_path}")
    return report


# ── PREP command ────────────────────────────────────────────────────────────

def cmd_prep(args) -> int:
    job_ids = (
        [s.strip() for s in args.job_ids.split(",") if s.strip()]
        if args.job_ids else DEFAULT_TEST_IDS
    )

    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = OUTPUT_DIR / ts
    run_dir.mkdir(parents=True, exist_ok=True)
    _log(f"Run dir: {run_dir}")

    # Fetch jobs and baselines
    _log("Fetching test jobs and v2 baselines...")
    jobs = fetch_test_jobs(job_ids)
    v2_baselines = fetch_v2_baselines(job_ids)
    _log(f"Fetched {len(jobs)} jobs, {len(v2_baselines)} v2 baselines")

    # Save job metadata
    jobs_meta = [
        {"id": j["id"], "title": j["title"], "company_name": j["company_name"],
         "location": j.get("location"), "n_reqs": len(j.get("jd_requirements", []))}
        for j in jobs
    ]
    (run_dir / "jobs.json").write_text(json.dumps(jobs_meta, indent=2), encoding="utf-8")

    # Save v2 baselines
    v2_dir = run_dir / "v2_baseline"
    v2_dir.mkdir(exist_ok=True)
    for jid, baseline in v2_baselines.items():
        (v2_dir / f"{jid[:8]}.json").write_text(
            json.dumps(baseline, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    # Build and save prompts
    _log("Building v3 prompts...")
    career_profile, candidate_preferences = _read_candidate_inputs()
    prompts_dir = run_dir / "prompts"
    prompts_dir.mkdir(exist_ok=True)
    prompts = {}
    for job in jobs:
        prompt = _build_single_grade_prompt(job, career_profile, candidate_preferences)
        prompt_path = prompts_dir / f"{job['id'][:8]}.txt"
        prompt_path.write_text(prompt, encoding="utf-8")
        prompts[job["id"]] = prompt
        _log(f"  Saved prompt: {prompt_path.name} ({len(prompt)} chars)")

    # Call DeepSeek
    if not args.skip_deepseek:
        ds_dir = run_dir / "deepseek"
        ds_dir.mkdir(exist_ok=True)

        for job in jobs:
            short = job["id"][:8]
            _log(f"DeepSeek: {job['title']} at {job['company_name']}...")

            try:
                response = _call_deepseek(prompts[job["id"]])
            except Exception as exc:
                _log(f"  ERROR: {exc}")
                (ds_dir / f"{short}_error.txt").write_text(str(exc), encoding="utf-8")
                continue

            (ds_dir / f"{short}_raw.txt").write_text(response["content"], encoding="utf-8")

            try:
                parsed = _extract_json_from_response(response["content"])
                (ds_dir / f"{short}_parsed.json").write_text(
                    json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                grades = parsed.get("grades", [])
                industry_fit = parsed.get("industry_fit", "moderate")
                if not isinstance(industry_fit, str):
                    industry_fit = "moderate"
                stats = _compute_coverage(grades, industry_fit)
                _log(f"  {_grade_distribution_str(stats)} [{response['elapsed_seconds']}s]")
            except ValueError as exc:
                _log(f"  PARSE ERROR: {exc}")

    _log(f"\n{'='*60}")
    _log(f"Prep complete. Run dir: {run_dir}")
    _log(f"Prompt files saved to: {run_dir / 'prompts'}")
    _log(f"Launch subagents to grade, writing results to:")
    for ml in ("haiku", "sonnet", "opus"):
        _log(f"  {run_dir / ml / '<jobid8>_parsed.json'}")
    _log(f"Then run: py scripts/grade_comparison_test.py report --run-dir {run_dir}")

    return 0


# ── REPORT command ──────────────────────────────────────────────────────────

def cmd_report(args) -> int:
    run_dir = Path(args.run_dir)
    if not run_dir.exists():
        print(f"Error: run dir not found: {run_dir}")
        return 1
    report = generate_report(run_dir)
    print("\n" + report)
    return 0


# ── CLI ─────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Grade comparison test: v2 vs v3 across models.")
    subparsers = parser.add_subparsers(dest="command")

    prep_p = subparsers.add_parser("prep", help="Fetch jobs, build prompts, call DeepSeek")
    prep_p.add_argument("--job-ids", help="Comma-separated job IDs (default: 5 test jobs)")
    prep_p.add_argument("--skip-deepseek", action="store_true", help="Only save prompts, skip DeepSeek API")

    report_p = subparsers.add_parser("report", help="Generate comparison report from run dir")
    report_p.add_argument("--run-dir", required=True, help="Path to run directory")

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "prep":
        return cmd_prep(args)
    elif args.command == "report":
        return cmd_report(args)
    else:
        print("Usage: grade_comparison_test.py {prep|report}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
