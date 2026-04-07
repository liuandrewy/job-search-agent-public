#!/usr/bin/env python3
"""Parallel DeepSeek extract + grade runner for unscored jobs."""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

from scripts.jd_grade_helper import (
    _build_single_grade_prompt,
    _extract_json_from_response,
    _read_candidate_inputs,
    _validate_and_upsert_single,
    normalize_jd_requirements,
)
from scripts.kimi_sequential_grade import (
    EXTRACT_PROMPT_TEMPLATE,
    _extract_json_array_from_response,
    _validate_requirements,
)
from scripts.openrouter_extract_grade_compare import _call_model, _get_openrouter_client
from src.storage.supabase_client import SupabaseClient
from src.utils.gradeable import apply_gradeable_filters


DEFAULT_MODEL = "deepseek/deepseek-v3.2"
DEFAULT_OUTPUT_DIR = "artifacts/deepseek_parallel_extract_grade"
MIN_REQUIREMENTS = 10
MAX_REQUIREMENTS = 20
LOG_LOCK = Lock()


def _log(message: str) -> None:
    with LOG_LOCK:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{ts}] {message}", flush=True)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run DeepSeek extract + grade on unscored jobs with parallelism."
    )
    parser.add_argument("--limit", type=int, default=5, help="Number of jobs to process.")
    parser.add_argument(
        "--job-ids",
        help="Optional comma-separated explicit job IDs to process instead of auto-selection.",
    )
    parser.add_argument(
        "--exclude-ids",
        default="",
        help="Comma-separated job IDs to skip during auto-selection.",
    )
    parser.add_argument("--concurrency", type=int, default=5, help="Parallel worker count.")
    parser.add_argument("--min-score", type=int, default=None, help="Minimum resume_fit_score (additive filter on top of gradeable).")
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="OpenRouter model ID to use for both extract and grade.",
    )
    parser.add_argument(
        "--output-dir",
        default=DEFAULT_OUTPUT_DIR,
        help="Directory where per-run artifacts are written.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="Temperature for grade calls (0.0 = deterministic, best for evaluation).",
    )
    parser.add_argument(
        "--extract-temperature",
        type=float,
        default=0.0,
        help="Temperature for extract calls.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=16384,
        help="Max output tokens per call.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Retry count for malformed/invalid model outputs per stage.",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=2.0,
        help="Base delay in seconds before retrying malformed/invalid outputs.",
    )
    return parser.parse_args()


def _parse_id_list(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


def _fetch_candidate_page(
    db: SupabaseClient, offset: int, page_size: int, require_missing_reqs: bool,
    min_score: int | None = None,
) -> list[dict]:
    query = db.client.table("jobs").select(
        "id,title,company_name,location,description_full,jd_requirements,resume_fit_score,updated_at"
    )
    query = apply_gradeable_filters(query)
    if min_score is not None:
        query = query.gte("resume_fit_score", min_score)
    query = (
        query
        .order("resume_fit_score", desc=True)
        .order("updated_at", desc=True)
        .range(offset, offset + page_size - 1)
    )
    if require_missing_reqs:
        query = query.is_("jd_requirements", "null")
    result = query.execute()
    return list(result.data or [])


def _filter_unscored(db: SupabaseClient, rows: list[dict]) -> list[dict]:
    if not rows:
        return []
    ids = [row["id"] for row in rows]
    scored = (
        db.client.table("requirement_matches")
        .select("job_id")
        .in_("job_id", ids)
        .execute()
    )
    scored_ids = {row["job_id"] for row in (scored.data or [])}
    return [row for row in rows if row["id"] not in scored_ids]


def _select_jobs(
    limit: int, min_score: int | None = None,
    exclude_ids: set[str] | None = None,
) -> list[dict]:
    db = SupabaseClient()
    selected = []
    seen_ids = set(exclude_ids or set())
    page_size = 40

    for require_missing_reqs in (True, False):
        offset = 0
        while len(selected) < limit:
            page = _fetch_candidate_page(db, offset, page_size, require_missing_reqs, min_score=min_score)
            if not page:
                break
            for row in _filter_unscored(db, page):
                if row["id"] in seen_ids:
                    continue
                selected.append(row)
                seen_ids.add(row["id"])
                if len(selected) >= limit:
                    break
            offset += page_size
    return selected[:limit]


def _fetch_jobs_by_ids(job_ids: list[str]) -> list[dict]:
    db = SupabaseClient()
    if not job_ids:
        return []
    result = (
        db.client.table("jobs")
        .select("id,title,company_name,location,description_full,jd_requirements,resume_fit_score,updated_at")
        .in_("id", job_ids)
        .execute()
    )
    rows = {row["id"]: row for row in (result.data or [])}
    missing = [job_id for job_id in job_ids if job_id not in rows]
    if missing:
        raise ValueError(f"job IDs not found: {', '.join(missing)}")
    return [rows[job_id] for job_id in job_ids]


def _usage_metrics(usage: dict | None) -> dict:
    usage = usage or {}
    return {
        "prompt_tokens": usage.get("prompt_tokens") or 0,
        "completion_tokens": usage.get("completion_tokens") or 0,
        "total_tokens": usage.get("total_tokens") or 0,
        "cached_prompt_tokens": usage.get("cached_prompt_tokens") or 0,
        "reasoning_tokens": usage.get("reasoning_tokens") or 0,
        "actual_cost_usd": usage.get("actual_cost_usd"),
        "cost_details": usage.get("cost_details"),
    }


def _validate_extract_requirements(reqs: list) -> list:
    cleaned = _validate_requirements(reqs)
    if len(cleaned) < MIN_REQUIREMENTS:
        raise ValueError(
            f"Too few requirements extracted ({len(cleaned)}); expected at least {MIN_REQUIREMENTS}"
        )
    if len(cleaned) > MAX_REQUIREMENTS:
        raise ValueError(
            f"Too many requirements extracted ({len(cleaned)}); expected at most {MAX_REQUIREMENTS}"
        )
    return cleaned


def _build_retry_prompt(prompt: str, stage: str, attempt: int, error: str) -> str:
    if attempt == 0:
        return prompt
    if stage == "extract":
        return (
            f"{prompt}\n\n"
            "IMPORTANT RETRY INSTRUCTIONS:\n"
            f"- Previous attempt failed: {error[:200]}\n"
            f"- Return ONLY a valid JSON array with {MIN_REQUIREMENTS}-{MAX_REQUIREMENTS} items.\n"
            "- No markdown fences.\n"
            "- No commentary.\n"
        )
    return (
        f"{prompt}\n\n"
        "IMPORTANT RETRY INSTRUCTIONS:\n"
        f"- Previous attempt failed: {error[:200]}\n"
        "- Return ONLY one valid JSON object matching the requested schema.\n"
        "- No markdown fences.\n"
        "- No commentary.\n"
    )


def _run_stage_with_retries(
    *,
    client,
    model: str,
    base_prompt: str,
    stage: str,
    temperature: float,
    max_tokens: int,
    max_retries: int,
    retry_delay: float,
    raw_prefix: Path,
    parser,
    validator=None,
):
    attempts = []
    last_error = None
    for attempt in range(max_retries + 1):
        _log(f"{stage.upper()} attempt {attempt + 1}/{max_retries + 1}")
        prompt = _build_retry_prompt(base_prompt, stage, attempt, last_error or "")
        raw_path = raw_prefix.parent / f"{raw_prefix.name}_attempt{attempt + 1}.txt"

        try:
            call = _call_model(
                client=client,
                model=model,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            _log(
                f"{stage.upper()} attempt {attempt + 1} failed: {last_error}"
            )
            attempts.append(
                {
                    "attempt": attempt + 1,
                    "status": "error",
                    "error": last_error,
                    "raw_output_path": None,
                    "elapsed_seconds": None,
                    "usage": _usage_metrics(None),
                }
            )
            if attempt < max_retries:
                time.sleep(retry_delay * (attempt + 1))
                continue
            raise RuntimeError(
                f"{stage} failed after {max_retries + 1} attempts: {last_error}"
            ) from exc

        raw_path.write_text(call["content"] or "", encoding="utf-8")

        try:
            parsed = parser(call["content"])
            if validator is not None:
                parsed = validator(parsed)
            _log(
                f"{stage.upper()} attempt {attempt + 1} OK "
                f"({call['elapsed_seconds']:.1f}s)"
            )
            return parsed, call, attempts + [{
                "attempt": attempt + 1,
                "status": "ok",
                "raw_output_path": str(raw_path),
                "elapsed_seconds": call["elapsed_seconds"],
                "usage": _usage_metrics(call.get("usage")),
            }]
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            _log(
                f"{stage.upper()} attempt {attempt + 1} failed: {last_error}"
            )
            attempts.append(
                {
                    "attempt": attempt + 1,
                    "status": "error",
                    "error": last_error,
                    "raw_output_path": str(raw_path),
                    "elapsed_seconds": call["elapsed_seconds"],
                    "usage": _usage_metrics(call.get("usage")),
                }
            )
            if attempt < max_retries:
                time.sleep(retry_delay * (attempt + 1))
                continue
            raise RuntimeError(
                f"{stage} failed after {max_retries + 1} attempts: {last_error}"
            ) from exc


def _validate_grade_and_upsert(db: SupabaseClient, job_id: str, model: str, payload: dict) -> dict:
    """Validate grade payload against job requirements and persist on success."""
    return {
        "grade_data": payload,
        "db_outcome": _validate_and_upsert_single(db, job_id, model, payload),
    }


def _process_job(
    job: dict,
    model: str,
    temperature: float,
    extract_temperature: float,
    max_tokens: int,
    max_retries: int,
    retry_delay: float,
    run_dir: Path,
    career_profile: str,
    candidate_preferences: str,
) -> dict:
    client = _get_openrouter_client()
    db = SupabaseClient()
    job_id = job["id"]
    job_dir = run_dir / job_id.replace("-", "")[:8]
    job_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    _log(f"START {job_id} | {job['company_name']} | {job['title']}")

    extract_prompt = EXTRACT_PROMPT_TEMPLATE.format(
        title=job["title"],
        company=job["company_name"],
        location=job.get("location") or "Not specified",
        description=job["description_full"],
    )
    reqs, extract_call, extract_attempts = _run_stage_with_retries(
        client=client,
        model=model,
        base_prompt=extract_prompt,
        stage="extract",
        temperature=extract_temperature,
        max_tokens=max_tokens,
        max_retries=max_retries,
        retry_delay=retry_delay,
        raw_prefix=job_dir / "extract_raw",
        parser=_extract_json_array_from_response,
        validator=_validate_extract_requirements,
    )
    (job_dir / "extract_raw.txt").write_text(
        Path(extract_attempts[-1]["raw_output_path"]).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (job_dir / "extract_parsed.json").write_text(json.dumps(reqs, indent=2), encoding="utf-8")

    db.client.table("jobs").update({"jd_requirements": reqs}).eq("id", job_id).execute()

    grade_job = dict(job)
    grade_job["jd_requirements"] = reqs
    grade_prompt = _build_single_grade_prompt(grade_job, career_profile, candidate_preferences)
    grade_result, grade_call, grade_attempts = _run_stage_with_retries(
        client=client,
        model=model,
        base_prompt=grade_prompt,
        stage="grade",
        temperature=temperature,
        max_tokens=max_tokens,
        max_retries=max_retries,
        retry_delay=retry_delay,
        raw_prefix=job_dir / "grade_raw",
        parser=_extract_json_from_response,
        validator=lambda payload: _validate_grade_and_upsert(db, job_id, model, payload),
    )
    (job_dir / "grade_raw.txt").write_text(
        Path(grade_attempts[-1]["raw_output_path"]).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    grade_data = grade_result["grade_data"]
    (job_dir / "grade_parsed.json").write_text(json.dumps(grade_data, indent=2), encoding="utf-8")
    outcome = grade_result["db_outcome"]
    total_elapsed = round(time.time() - started, 3)
    _log(
        f"DONE {job_id} | coverage={outcome['coverage']}% | "
        f"extract={extract_call['elapsed_seconds']:.1f}s | "
        f"grade={grade_call['elapsed_seconds']:.1f}s | total={total_elapsed:.1f}s"
    )
    result = {
        "job_id": job_id,
        "title": job["title"],
        "company_name": job["company_name"],
        "resume_fit_score": job.get("resume_fit_score"),
        "extract": {
            "elapsed_seconds": extract_call["elapsed_seconds"],
            "usage": _usage_metrics(extract_call.get("usage")),
            "requirements_count": len(reqs),
            "raw_output_path": str(job_dir / "extract_raw.txt"),
            "parsed_output_path": str(job_dir / "extract_parsed.json"),
            "attempts": extract_attempts,
        },
        "grade": {
            "elapsed_seconds": grade_call["elapsed_seconds"],
            "usage": _usage_metrics(grade_call.get("usage")),
            "raw_output_path": str(job_dir / "grade_raw.txt"),
            "parsed_output_path": str(job_dir / "grade_parsed.json"),
            "attempts": grade_attempts,
        },
        "db_outcome": outcome,
        "total_elapsed_seconds": total_elapsed,
    }
    return result


def _sum_usage(result_items: list[dict], stage: str) -> dict:
    prompt = completion = total = cached = reasoning = 0
    actual_cost = 0.0
    actual_cost_present = False
    elapsed = 0.0
    for item in result_items:
        stage_data = item.get(stage, {})
        usage = stage_data.get("usage", {})
        prompt += usage.get("prompt_tokens") or 0
        completion += usage.get("completion_tokens") or 0
        total += usage.get("total_tokens") or 0
        cached += usage.get("cached_prompt_tokens") or 0
        reasoning += usage.get("reasoning_tokens") or 0
        elapsed += stage_data.get("elapsed_seconds") or 0
        stage_cost = usage.get("actual_cost_usd")
        if stage_cost is not None:
            actual_cost += float(stage_cost)
            actual_cost_present = True
    return {
        "elapsed_seconds": round(elapsed, 3),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "cached_prompt_tokens": cached,
        "reasoning_tokens": reasoning,
        "actual_cost_usd": round(actual_cost, 8) if actual_cost_present else None,
    }


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    args = _parse_args()

    explicit_ids = _parse_id_list(args.job_ids)
    exclude_ids = set(_parse_id_list(args.exclude_ids))
    if explicit_ids:
        jobs = _fetch_jobs_by_ids(explicit_ids)
    else:
        jobs = _select_jobs(args.limit, min_score=args.min_score, exclude_ids=exclude_ids)
        if len(jobs) < args.limit:
            _log(f"Only found {len(jobs)} eligible unscored jobs.")
            if not jobs:
                return 1
    _log(
        f"Batch start | model={args.model} | selected_jobs={len(jobs)} | "
        f"concurrency={args.concurrency}"
    )

    career_profile, candidate_preferences = _read_candidate_inputs()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = PROJECT_ROOT / args.output_dir / timestamp
    run_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    results = []
    errors = []

    total_jobs = len(jobs)
    completed = 0
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        future_map = {
            executor.submit(
                _process_job,
                job,
                args.model,
                args.temperature,
                args.extract_temperature,
                args.max_tokens,
                args.max_retries,
                args.retry_delay,
                run_dir,
                career_profile,
                candidate_preferences,
            ): job
            for job in jobs
        }
        for future in as_completed(future_map):
            job = future_map[future]
            try:
                result = future.result()
                results.append(result)
                completed += 1
                _log(
                    f"PROGRESS {completed}/{total_jobs} OK | {job['id']} | {job['company_name']} | "
                    f"extract={result['extract']['elapsed_seconds']:.1f}s | "
                    f"grade={result['grade']['elapsed_seconds']:.1f}s | "
                    f"coverage={result['db_outcome']['coverage']}%"
                )
            except Exception as exc:
                error = {
                    "job_id": job["id"],
                    "title": job["title"],
                    "company_name": job["company_name"],
                    "stage": "extract" if "extract failed" in str(exc).lower() else (
                        "grade" if "grade failed" in str(exc).lower() else "unknown"
                    ),
                    "error": f"{type(exc).__name__}: {exc}",
                }
                errors.append(error)
                completed += 1
                _log(
                    f"PROGRESS {completed}/{total_jobs} ERR | {job['id']} | "
                    f"{job['company_name']} | stage={error['stage']} | {error['error']}"
                )

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": args.model,
        "config": {
            "limit": args.limit,
            "concurrency": args.concurrency,
            "min_score": args.min_score,
            "temperature": args.temperature,
            "extract_temperature": args.extract_temperature,
            "max_tokens": args.max_tokens,
            "max_retries": args.max_retries,
            "retry_delay": args.retry_delay,
        },
        "selected_jobs": [
            {
                "job_id": job["id"],
                "title": job["title"],
                "company_name": job["company_name"],
                "resume_fit_score": job.get("resume_fit_score"),
                "had_existing_requirements": bool(normalize_jd_requirements(job.get("jd_requirements"))),
            }
            for job in jobs
        ],
        "success_count": len(results),
        "error_count": len(errors),
        "wall_clock_seconds": round(time.time() - started, 3),
        "extract_totals": _sum_usage(results, "extract"),
        "grade_totals": _sum_usage(results, "grade"),
        "results": sorted(results, key=lambda item: item["job_id"]),
        "errors": errors,
    }
    summary["overall_totals"] = {
        "elapsed_seconds": round(
            summary["extract_totals"]["elapsed_seconds"] + summary["grade_totals"]["elapsed_seconds"],
            3,
        ),
        "prompt_tokens": summary["extract_totals"]["prompt_tokens"] + summary["grade_totals"]["prompt_tokens"],
        "completion_tokens": summary["extract_totals"]["completion_tokens"] + summary["grade_totals"]["completion_tokens"],
        "total_tokens": summary["extract_totals"]["total_tokens"] + summary["grade_totals"]["total_tokens"],
        "cached_prompt_tokens": summary["extract_totals"]["cached_prompt_tokens"] + summary["grade_totals"]["cached_prompt_tokens"],
        "reasoning_tokens": summary["extract_totals"]["reasoning_tokens"] + summary["grade_totals"]["reasoning_tokens"],
        "actual_cost_usd": None,
    }
    extract_cost = summary["extract_totals"]["actual_cost_usd"]
    grade_cost = summary["grade_totals"]["actual_cost_usd"]
    if extract_cost is not None and grade_cost is not None:
        summary["overall_totals"]["actual_cost_usd"] = round(extract_cost + grade_cost, 8)

    summary_path = run_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _log(
        f"Batch complete | success={len(results)} | errors={len(errors)} | "
        f"saved summary: {summary_path}"
    )
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
