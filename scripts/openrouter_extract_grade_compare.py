#!/usr/bin/env python3
"""Run extract+grade comparison for one job across multiple OpenRouter models."""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
from openai import OpenAI
import requests

from scripts.jd_grade_helper import (
    _build_single_grade_prompt,
    _extract_json_from_response,
    _read_candidate_inputs,
    normalize_jd_requirements,
)
from scripts.kimi_sequential_grade import (
    EXTRACT_PROMPT_TEMPLATE,
    _extract_json_array_from_response,
    _validate_requirements,
)
from src.storage.supabase_client import SupabaseClient


DEFAULT_MODELS = {
    "qwen": "qwen/qwen3-235b-a22b-2507",
    "qwen-thinking": "qwen/qwen3-235b-a22b-thinking-2507",
    "kimi": "moonshotai/kimi-k2.5",
    "minimax": "minimax/minimax-m2.5",
    "deepseek": "deepseek/deepseek-v3.2",
}

INDUSTRY_ADJUSTMENT = {
    "strong": 5,
    "moderate": 0,
    "weak": -20,
}


def _safe_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fetch_pricing_map(model_ids: list[str]) -> dict[str, dict[str, float]]:
    """Fetch OpenRouter pricing per token for the requested model IDs."""
    response = requests.get("https://openrouter.ai/api/v1/models", timeout=30)
    response.raise_for_status()
    data = response.json().get("data", [])

    wanted = set(model_ids)
    pricing_map: dict[str, dict[str, float]] = {}
    for model in data:
        model_id = model.get("id")
        if model_id not in wanted:
            continue
        pricing = model.get("pricing") or {}
        prompt = _safe_float(pricing.get("prompt"))
        completion = _safe_float(pricing.get("completion"))
        cache_read = _safe_float(pricing.get("input_cache_read"))
        if prompt is None or completion is None:
            continue
        pricing_map[model_id] = {
            "prompt_per_token_usd": prompt,
            "completion_per_token_usd": completion,
            "cache_read_per_token_usd": cache_read if cache_read is not None else prompt,
        }
    return pricing_map


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare extract+grade outputs on OpenRouter for one JD."
    )
    parser.add_argument(
        "--job-id",
        help="Optional explicit job id. If omitted, auto-select DoorDash Texas Marketplace role.",
    )
    parser.add_argument(
        "--output-dir",
        default="artifacts/model_compare",
        help="Directory where comparison artifacts are written.",
    )
    parser.add_argument(
        "--models",
        default="qwen,kimi,minimax",
        help=(
            "Comma-separated model labels to run. "
            f"Available: {', '.join(DEFAULT_MODELS.keys())}"
        ),
    )
    parser.add_argument(
        "--qwen-model",
        default=DEFAULT_MODELS["qwen"],
        help="OpenRouter model ID for Qwen run.",
    )
    parser.add_argument(
        "--qwen-thinking-model",
        default=DEFAULT_MODELS["qwen-thinking"],
        help="OpenRouter model ID for Qwen Thinking run.",
    )
    parser.add_argument(
        "--kimi-model",
        default=DEFAULT_MODELS["kimi"],
        help="OpenRouter model ID for Kimi run.",
    )
    parser.add_argument(
        "--minimax-model",
        default=DEFAULT_MODELS["minimax"],
        help="OpenRouter model ID for MiniMax run.",
    )
    parser.add_argument(
        "--deepseek-model",
        default=DEFAULT_MODELS["deepseek"],
        help="OpenRouter model ID for DeepSeek run.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.2,
        help="Temperature for both extract and grade calls.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=16384,
        help="Max output tokens per call.",
    )
    return parser.parse_args()


def _get_openrouter_client() -> OpenAI:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set")

    base_url = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    headers = {}
    app_url = os.environ.get("OPENROUTER_APP_URL")
    app_title = os.environ.get("OPENROUTER_APP_TITLE", "job-search-bot-compare")
    if app_url:
        headers["HTTP-Referer"] = app_url
    if app_title:
        headers["X-Title"] = app_title

    return OpenAI(api_key=api_key, base_url=base_url, default_headers=headers or None)


def _resolve_models(args: argparse.Namespace) -> list[tuple[str, str]]:
    """Resolve the requested model labels to concrete model IDs."""
    configured = {
        "qwen": args.qwen_model,
        "qwen-thinking": args.qwen_thinking_model,
        "kimi": args.kimi_model,
        "minimax": args.minimax_model,
        "deepseek": args.deepseek_model,
    }
    labels = [part.strip() for part in (args.models or "").split(",") if part.strip()]
    if not labels:
        raise ValueError("--models must include at least one model label")

    invalid = [label for label in labels if label not in configured]
    if invalid:
        raise ValueError(
            f"unknown model labels: {', '.join(invalid)}. "
            f"Available: {', '.join(configured.keys())}"
        )
    return [(label, configured[label]) for label in labels]


def _fetch_target_job(db: SupabaseClient, explicit_job_id: str | None) -> dict:
    columns = (
        "id,title,company_name,location,description_full,jd_requirements,"
        "updated_at,resume_fit_score,passes_title_filter,is_hidden,duplicate_of"
    )
    if explicit_job_id:
        result = (
            db.client.table("jobs")
            .select(columns)
            .eq("id", explicit_job_id)
            .limit(1)
            .execute()
        )
        if not result.data:
            raise ValueError(f"job not found: {explicit_job_id}")
        row = dict(result.data[0])
    else:
        result = (
            db.client.table("jobs")
            .select(columns)
            .ilike("company_name", "%doordash%")
            .ilike("title", "%marketplace%")
            .ilike("title", "%texas%")
            .or_("title.ilike.%senior manager%,title.ilike.%sr.%")
            .eq("is_hidden", False)
            .is_("duplicate_of", "null")
            .order("updated_at", desc=True)
            .limit(5)
            .execute()
        )
        if not result.data:
            raise ValueError(
                "could not find visible primary DoorDash Texas Marketplace senior manager role"
            )
        row = dict(result.data[0])

    if not row.get("description_full"):
        raise ValueError(f"job {row['id']} has empty description_full")

    row["jd_requirements"] = normalize_jd_requirements(row.get("jd_requirements"))
    return row


def _fetch_existing_matches(db: SupabaseClient, job_id: str) -> list[dict]:
    result = (
        db.client.table("requirement_matches")
        .select(
            "model,strong_match_count,match_count,partial_count,gap_count,"
            "industry_fit,scored_at,summary,prompt_version"
        )
        .eq("job_id", job_id)
        .order("scored_at", desc=True)
        .limit(50)
        .execute()
    )
    return list(result.data or [])


def _call_model(
    client: OpenAI,
    model: str,
    prompt: str,
    temperature: float,
    max_tokens: int,
) -> dict:
    started = time.time()
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
        top_p=0.95,
        max_tokens=max_tokens,
    )
    elapsed = time.time() - started
    choice = response.choices[0]
    content = choice.message.content or ""
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    usage = getattr(response, "usage", None)
    usage_dict = None
    if usage:
        prompt_details = getattr(usage, "prompt_tokens_details", None)
        completion_details = getattr(usage, "completion_tokens_details", None)
        usage_dict = {
            "prompt_tokens": getattr(usage, "prompt_tokens", None),
            "completion_tokens": getattr(usage, "completion_tokens", None),
            "total_tokens": getattr(usage, "total_tokens", None),
            "cached_prompt_tokens": getattr(prompt_details, "cached_tokens", None)
            if prompt_details
            else None,
            "cache_write_prompt_tokens": getattr(prompt_details, "cache_write_tokens", None)
            if prompt_details
            else None,
            "reasoning_tokens": getattr(completion_details, "reasoning_tokens", None)
            if completion_details
            else None,
            "actual_cost_usd": _safe_float(getattr(usage, "cost", None)),
            "cost_details": getattr(usage, "cost_details", None),
        }
    return {
        "content": content,
        "finish_reason": getattr(choice, "finish_reason", None),
        "elapsed_seconds": round(elapsed, 3),
        "usage": usage_dict,
    }


def _estimate_stage_cost(usage: dict | None, pricing: dict | None) -> float | None:
    """Estimate USD cost from usage and model pricing."""
    if not usage or not pricing:
        return None
    prompt_tokens = usage.get("prompt_tokens") or 0
    completion_tokens = usage.get("completion_tokens") or 0
    cached_prompt = usage.get("cached_prompt_tokens") or 0
    cache_write = usage.get("cache_write_prompt_tokens") or 0

    prompt_non_cached = max(prompt_tokens - cached_prompt - cache_write, 0)
    prompt_cost = (
        prompt_non_cached * pricing["prompt_per_token_usd"]
        + cached_prompt * pricing["cache_read_per_token_usd"]
        + cache_write * pricing["prompt_per_token_usd"]
    )
    completion_cost = completion_tokens * pricing["completion_per_token_usd"]
    return round(prompt_cost + completion_cost, 8)


def _build_stage_perf(
    elapsed_seconds: float | None, usage: dict | None, pricing: dict | None
) -> dict:
    """Build speed/token/cost metrics for one LLM call."""
    prompt_tokens = (usage or {}).get("prompt_tokens") or 0
    completion_tokens = (usage or {}).get("completion_tokens") or 0
    total_tokens = (usage or {}).get("total_tokens") or 0
    actual_cost = (usage or {}).get("actual_cost_usd")
    estimated_cost = _estimate_stage_cost(usage, pricing)
    tps = None
    if elapsed_seconds and elapsed_seconds > 0:
        tps = round(total_tokens / elapsed_seconds, 2)
    return {
        "elapsed_seconds": elapsed_seconds,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "tokens_per_second": tps,
        "actual_cost_usd": actual_cost,
        "estimated_cost_usd": estimated_cost,
    }


def _build_model_totals(extract_perf: dict | None, grade_perf: dict | None) -> dict:
    """Aggregate speed/token/cost metrics across extract + grade."""
    extract_perf = extract_perf or {}
    grade_perf = grade_perf or {}
    elapsed = (extract_perf.get("elapsed_seconds") or 0) + (grade_perf.get("elapsed_seconds") or 0)
    total_tokens = (extract_perf.get("total_tokens") or 0) + (grade_perf.get("total_tokens") or 0)
    prompt_tokens = (extract_perf.get("prompt_tokens") or 0) + (grade_perf.get("prompt_tokens") or 0)
    completion_tokens = (extract_perf.get("completion_tokens") or 0) + (
        grade_perf.get("completion_tokens") or 0
    )

    actual_parts = [extract_perf.get("actual_cost_usd"), grade_perf.get("actual_cost_usd")]
    actual_sum = None
    if all(v is not None for v in actual_parts):
        actual_sum = round(float(actual_parts[0]) + float(actual_parts[1]), 8)

    estimated_parts = [
        extract_perf.get("estimated_cost_usd"),
        grade_perf.get("estimated_cost_usd"),
    ]
    estimated_sum = None
    if all(v is not None for v in estimated_parts):
        estimated_sum = round(float(estimated_parts[0]) + float(estimated_parts[1]), 8)

    tps = None
    if elapsed > 0:
        tps = round(total_tokens / elapsed, 2)
    return {
        "elapsed_seconds": round(elapsed, 3),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "tokens_per_second": tps,
        "actual_cost_usd": actual_sum,
        "estimated_cost_usd": estimated_sum,
    }


def _compute_grade_summary(data: dict, requirement_count: int) -> dict:
    grades = data.get("grades") if isinstance(data, dict) else []
    strong = 0
    match = 0
    partial = 0
    gap = 0
    for item in grades:
        if not isinstance(item, dict):
            continue
        label = item.get("grade")
        if label == "strong_match":
            strong += 1
        elif label == "match":
            match += 1
        elif label == "partial":
            partial += 1
        elif label == "gap":
            gap += 1

    base = 0
    if requirement_count > 0:
        base = ((strong + match) * 100 + partial * 50) / requirement_count
    industry_fit = data.get("industry_fit")
    adjustment = INDUSTRY_ADJUSTMENT.get(industry_fit, 0)
    adjusted = max(0, min(100, int(round(base + adjustment))))
    return {
        "strong_match_count": strong,
        "match_count": match,
        "partial_count": partial,
        "gap_count": gap,
        "coverage_base_percent": int(round(base)),
        "coverage_adjusted_percent": adjusted,
        "industry_fit": industry_fit,
    }


def _write_text(path: Path, text: str) -> None:
    path.write_text(text or "", encoding="utf-8")


def _run_model(
    client: OpenAI,
    model_label: str,
    model_id: str,
    job: dict,
    career_profile: str,
    candidate_preferences: str,
    run_dir: Path,
    temperature: float,
    max_tokens: int,
    pricing: dict | None,
) -> dict:
    result = {
        "label": model_label,
        "model_id": model_id,
        "extract": {"status": "pending"},
        "grade": {"status": "pending"},
    }
    extract_prompt = EXTRACT_PROMPT_TEMPLATE.format(
        title=job["title"],
        company=job["company_name"],
        location=job.get("location") or "Not specified",
        description=job["description_full"],
    )

    try:
        extract_call = _call_model(
            client=client,
            model=model_id,
            prompt=extract_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        extract_raw_path = run_dir / f"{model_label}_extract_raw.txt"
        _write_text(extract_raw_path, extract_call["content"])
        reqs = _extract_json_array_from_response(extract_call["content"])
        reqs = _validate_requirements(reqs)
        result["extract"] = {
            "status": "ok",
            "finish_reason": extract_call["finish_reason"],
            "elapsed_seconds": extract_call["elapsed_seconds"],
            "usage": extract_call["usage"],
            "performance": _build_stage_perf(
                extract_call["elapsed_seconds"], extract_call["usage"], pricing
            ),
            "requirements_count": len(reqs),
            "raw_output_path": str(extract_raw_path),
        }
    except Exception as exc:
        result["extract"] = {
            "status": "error",
            "error": str(exc),
        }
        result["grade"] = {
            "status": "skipped",
            "reason": "extract failed",
        }
        return result

    grade_job = dict(job)
    grade_job["jd_requirements"] = reqs
    grade_prompt = _build_single_grade_prompt(
        grade_job,
        career_profile=career_profile,
        candidate_preferences=candidate_preferences,
    )

    try:
        grade_call = _call_model(
            client=client,
            model=model_id,
            prompt=grade_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        grade_raw_path = run_dir / f"{model_label}_grade_raw.txt"
        _write_text(grade_raw_path, grade_call["content"])
        grade_json = _extract_json_from_response(grade_call["content"])
        grade_summary = _compute_grade_summary(grade_json, len(reqs))
        parsed_path = run_dir / f"{model_label}_grade_parsed.json"
        parsed_path.write_text(json.dumps(grade_json, indent=2), encoding="utf-8")
        result["grade"] = {
            "status": "ok",
            "finish_reason": grade_call["finish_reason"],
            "elapsed_seconds": grade_call["elapsed_seconds"],
            "usage": grade_call["usage"],
            "performance": _build_stage_perf(
                grade_call["elapsed_seconds"], grade_call["usage"], pricing
            ),
            "raw_output_path": str(grade_raw_path),
            "parsed_output_path": str(parsed_path),
            "summary": grade_summary,
        }
    except Exception as exc:
        result["grade"] = {
            "status": "error",
            "error": str(exc),
        }

    return result


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    args = _parse_args()

    db = SupabaseClient()
    job = _fetch_target_job(db, args.job_id)
    existing_matches = _fetch_existing_matches(db, job["id"])
    career_profile, candidate_preferences = _read_candidate_inputs()

    client = _get_openrouter_client()

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = (
        PROJECT_ROOT
        / args.output_dir
        / f"{timestamp}_{job['id'].replace('-', '')[:8]}"
    )
    run_dir.mkdir(parents=True, exist_ok=True)

    models = _resolve_models(args)
    pricing_map = _fetch_pricing_map([model_id for _, model_id in models])

    all_results = []
    for label, model_id in models:
        print(f"[{label}] extract+grade via {model_id}")
        pricing = pricing_map.get(model_id)
        all_results.append(
            _run_model(
                client=client,
                model_label=label,
                model_id=model_id,
                job=job,
                career_profile=career_profile,
                candidate_preferences=candidate_preferences,
                run_dir=run_dir,
                temperature=args.temperature,
                max_tokens=args.max_tokens,
                pricing=pricing,
            )
        )

    for item in all_results:
        extract_perf = item.get("extract", {}).get("performance")
        grade_perf = item.get("grade", {}).get("performance")
        item["totals"] = _build_model_totals(extract_perf, grade_perf)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "job": {
            "id": job["id"],
            "title": job["title"],
            "company_name": job["company_name"],
            "location": job.get("location"),
            "updated_at": job.get("updated_at"),
            "resume_fit_score": job.get("resume_fit_score"),
            "passes_title_filter": job.get("passes_title_filter"),
            "is_hidden": job.get("is_hidden"),
            "duplicate_of": job.get("duplicate_of"),
            "existing_jd_requirements_count": len(job.get("jd_requirements") or []),
        },
        "existing_requirement_matches": existing_matches,
        "run_config": {
            "temperature": args.temperature,
            "max_tokens": args.max_tokens,
            "models": {label: model_id for label, model_id in models},
            "pricing_per_token_usd": pricing_map,
        },
        "results": all_results,
    }

    summary_path = run_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved comparison outputs: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
