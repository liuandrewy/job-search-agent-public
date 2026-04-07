#!/usr/bin/env python3
"""Grade a job with stored jd_requirements and write results to requirement_matches."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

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
from scripts.openrouter_extract_grade_compare import (
    DEFAULT_MODELS,
    _call_model,
    _get_openrouter_client,
)
from src.storage.supabase_client import SupabaseClient


DEFAULT_JOB_ID = "f342fa33-b7fa-4333-8b9d-19045651675e"
DEFAULT_MODEL_LABELS = "qwen,kimi,minimax,qwen-thinking,deepseek"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Grade stored JD requirements with selected OpenRouter models and write to DB."
    )
    parser.add_argument(
        "--job-id",
        default=DEFAULT_JOB_ID,
        help="Job ID to grade against stored jd_requirements.",
    )
    parser.add_argument(
        "--models",
        default=DEFAULT_MODEL_LABELS,
        help=(
            "Comma-separated model labels to run. "
            f"Available: {', '.join(DEFAULT_MODELS.keys())}"
        ),
    )
    parser.add_argument(
        "--output-dir",
        default="artifacts/model_grade_writeback",
        help="Directory where raw and parsed outputs are written.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.2,
        help="Temperature for grading calls.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=16384,
        help="Max output tokens per grading call.",
    )
    return parser.parse_args()


def _resolve_models(labels_arg: str) -> list[tuple[str, str]]:
    labels = [part.strip() for part in (labels_arg or "").split(",") if part.strip()]
    if not labels:
        raise ValueError("--models must include at least one label")

    invalid = [label for label in labels if label not in DEFAULT_MODELS]
    if invalid:
        raise ValueError(
            f"unknown model labels: {', '.join(invalid)}. "
            f"Available: {', '.join(DEFAULT_MODELS.keys())}"
        )
    return [(label, DEFAULT_MODELS[label]) for label in labels]


def _fetch_job(db: SupabaseClient, job_id: str) -> dict:
    result = (
        db.client.table("jobs")
        .select("id,title,company_name,location,description_full,jd_requirements")
        .eq("id", job_id)
        .limit(1)
        .execute()
    )
    if not result.data:
        raise ValueError(f"job not found: {job_id}")

    job = dict(result.data[0])
    reqs = normalize_jd_requirements(job.get("jd_requirements"))
    if not reqs:
        raise ValueError(f"job {job_id} has no usable jd_requirements")
    job["jd_requirements"] = reqs
    return job


def _write_text(path: Path, text: str) -> None:
    path.write_text(text or "", encoding="utf-8")


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    args = _parse_args()

    models = _resolve_models(args.models)
    db = SupabaseClient()
    job = _fetch_job(db, args.job_id)
    career_profile, candidate_preferences = _read_candidate_inputs()
    client = _get_openrouter_client()

    prompt = _build_single_grade_prompt(job, career_profile, candidate_preferences)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = PROJECT_ROOT / args.output_dir / f"{timestamp}_{job['id'].replace('-', '')[:8]}"
    run_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for label, model_id in models:
        print(f"[{label}] grading stored requirements via {model_id}")
        call = _call_model(
            client=client,
            model=model_id,
            prompt=prompt,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
        )

        raw_path = run_dir / f"{label}_grade_raw.txt"
        _write_text(raw_path, call["content"])

        data = _extract_json_from_response(call["content"])
        parsed_path = run_dir / f"{label}_grade_parsed.json"
        parsed_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

        outcome = _validate_and_upsert_single(db, job["id"], model_id, data)
        results.append(
            {
                "label": label,
                "model_id": model_id,
                "raw_output_path": str(raw_path),
                "parsed_output_path": str(parsed_path),
                "elapsed_seconds": call["elapsed_seconds"],
                "usage": call["usage"],
                "db_outcome": outcome,
            }
        )
        print(
            f"  wrote model={model_id} | coverage={outcome['coverage']}% "
            f"| strong={outcome['strong']} match={outcome['match']} "
            f"partial={outcome['partial']} gap={outcome['gap']}"
        )

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "job_id": job["id"],
        "job_title": job["title"],
        "job_company": job["company_name"],
        "models": [model_id for _, model_id in models],
        "results": results,
    }
    summary_path = run_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"saved artifacts: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
