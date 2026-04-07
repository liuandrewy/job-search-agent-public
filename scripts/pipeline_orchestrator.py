#!/usr/bin/env python3
"""Async parallel orchestrator for triage, grading, and judging streams."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scripts.kimi_judge as kimi_judge_module
from scripts.deepseek_parallel_extract_grade import _process_job, _select_jobs
from scripts.jd_grade_helper import _read_candidate_inputs
from scripts.kimi_judge import (
    _fetch_jobs_for_ids,
    _fetch_unscored_eligible_jobs,
    judge_one_job,
)
from scripts.triage_and_grade import (
    fetch_untriaged_jobs,
    triage_batch,
    write_triage_results,
)
from src.storage.supabase_client import get_client

load_dotenv()

TRIAGE_BATCH_SIZE = 50
GRADE_POLL_SIZE = 10
TRIAGE_EMPTY_POLLS_TO_DRAIN = 3
GRADE_EMPTY_POLLS_TO_DRAIN = 5
JUDGE_EMPTY_POLLS_TO_DRAIN = 5
TRIAGE_EMPTY_SLEEP = 5
JUDGE_EMPTY_SLEEP = 15
REPORT_INTERVAL = 5


@dataclass
class StreamStats:
    """Mutable counters for one stream."""

    processed: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    elapsed: float = 0.0
    _started: float = field(default_factory=time.monotonic, repr=False)

    def add(
        self,
        *,
        processed: int = 0,
        passed: int = 0,
        failed: int = 0,
        errors: int = 0,
    ) -> None:
        self.processed += processed
        self.passed += passed
        self.failed += failed
        self.errors += errors

    def refresh_elapsed(self) -> None:
        self.elapsed = max(0.0, time.monotonic() - self._started)


@dataclass
class PipelineOrchestrator:
    """Shared orchestrator state across all streams."""

    db: Any
    stages: set[str]
    triage_limit: int
    grade_limit: int
    judge_limit: int
    grade_concurrency: int
    judge_concurrency: int
    no_thinking: bool = False
    shutdown_event: asyncio.Event = field(default_factory=asyncio.Event)
    started_at: float = field(default_factory=time.monotonic)
    stats: dict[str, StreamStats] = field(
        default_factory=lambda: {
            "triage": StreamStats(),
            "grade": StreamStats(),
            "judge": StreamStats(),
        }
    )
    active_streams: set[str] = field(default_factory=set)
    grade_in_flight: set[str] = field(default_factory=set)
    grade_seen_ids: set[str] = field(default_factory=set)
    judge_in_flight: set[str] = field(default_factory=set)
    judge_seen_ids: set[str] = field(default_factory=set)

    def finish_stream(self, stage: str) -> None:
        self.stats[stage].refresh_elapsed()
        self.active_streams.discard(stage)


async def _run_triage_batch(db: Any, jobs: list[dict]) -> tuple[int, int, list[str]]:
    """Wraps triage_batch + write_triage_results."""
    results = await asyncio.to_thread(triage_batch, jobs)
    return write_triage_results(db, jobs, results)


def _init_grader_context() -> dict[str, Any]:
    """Build all 10 args for _process_job. Read from _read_candidate_inputs()."""
    career_profile, candidate_preferences = _read_candidate_inputs()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = Path("artifacts") / "pipeline_orchestrator" / f"grader-{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return {
        "model": "deepseek/deepseek-v3-0324",
        "temperature": 0.3,
        "extract_temperature": 0.2,
        "max_tokens": 16000,
        "max_retries": 2,
        "retry_delay": 5.0,
        "run_dir": run_dir,
        "career_profile": career_profile,
        "candidate_preferences": candidate_preferences,
    }


def _init_judge_context() -> dict[str, Any]:
    """Build AsyncOpenAI client for Kimi."""
    from openai import AsyncOpenAI

    api_key = os.environ.get("KIMI_JUDGE_API_KEY") or os.environ.get("KIMI_API_KEY")
    if not api_key:
        raise RuntimeError("KIMI_JUDGE_API_KEY (or KIMI_API_KEY) not set")

    base_url = os.environ.get("KIMI_BASE_URL", "https://integrate.api.nvidia.com/v1")
    base_url = base_url.replace("/chat/completions", "").rstrip("/")

    career_profile, candidate_preferences = _read_candidate_inputs()
    client = AsyncOpenAI(api_key=api_key, base_url=base_url)
    return {
        "client": client,
        "career_profile": career_profile,
        "candidate_preferences": candidate_preferences,
    }


def _parse_stages(raw_stages: str) -> set[str]:
    allowed = {"triage", "grade", "judge"}
    stages = {part.strip().lower() for part in raw_stages.split(",") if part.strip()}
    if not stages:
        raise ValueError("--stages must include at least one stage")
    unknown = stages - allowed
    if unknown:
        raise ValueError(f"Unknown stage(s): {', '.join(sorted(unknown))}")
    return stages


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Parallel pipeline orchestrator for triage, grade, and judge"
    )
    parser.add_argument(
        "--stages",
        default="triage,grade,judge",
        help="Comma-separated stages: triage,grade,judge (default: all)",
    )
    parser.add_argument("--triage-limit", type=int, default=600)
    parser.add_argument("--grade-limit", type=int, default=100)
    parser.add_argument("--judge-limit", type=int, default=50)
    parser.add_argument("--grade-concurrency", type=int, default=5)
    parser.add_argument("--judge-concurrency", type=int, default=5)
    parser.add_argument("--no-thinking", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


async def _sleep_with_shutdown(event: asyncio.Event, seconds: float) -> None:
    if seconds <= 0:
        return
    try:
        await asyncio.wait_for(event.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        return


def _grade_backoff_seconds(empty_polls: int) -> int:
    if empty_polls <= 1:
        return 15
    if empty_polls == 2:
        return 30
    return 60


def _filter_grade_candidates(
    candidates: list[dict],
    in_flight: set[str],
    seen_ids: set[str],
    max_count: int,
) -> list[dict]:
    selected: list[dict] = []
    local_seen: set[str] = set()

    for job in candidates:
        job_id = job.get("id")
        if not job_id:
            continue
        if job_id in in_flight or job_id in seen_ids or job_id in local_seen:
            continue
        selected.append(job)
        local_seen.add(job_id)
        if len(selected) >= max_count:
            break

    return selected


async def triage_stream(orch: PipelineOrchestrator) -> None:
    stats = orch.stats["triage"]
    empty_polls = 0

    try:
        while not orch.shutdown_event.is_set() and stats.processed < orch.triage_limit:
            remaining = orch.triage_limit - stats.processed
            poll_limit = min(orch.triage_limit, remaining)
            jobs = await asyncio.to_thread(fetch_untriaged_jobs, orch.db, poll_limit)

            if not jobs:
                empty_polls += 1
                if empty_polls >= TRIAGE_EMPTY_POLLS_TO_DRAIN:
                    break
                await _sleep_with_shutdown(orch.shutdown_event, TRIAGE_EMPTY_SLEEP)
                continue

            empty_polls = 0

            for start in range(0, len(jobs), TRIAGE_BATCH_SIZE):
                if orch.shutdown_event.is_set() or stats.processed >= orch.triage_limit:
                    break

                batch = jobs[start:start + TRIAGE_BATCH_SIZE]
                batch_remaining = orch.triage_limit - stats.processed
                batch = batch[:batch_remaining]
                if not batch:
                    break

                try:
                    pass_count, fail_count, _pass_ids = await _run_triage_batch(
                        orch.db, batch
                    )
                    stats.add(
                        processed=len(batch),
                        passed=pass_count,
                        failed=fail_count,
                    )
                except Exception:
                    stats.add(processed=len(batch), errors=1)

    finally:
        orch.finish_stream("triage")


async def grader_stream(orch: PipelineOrchestrator) -> None:
    stats = orch.stats["grade"]
    empty_polls = 0

    try:
        ctx = _init_grader_context()
    except Exception:
        stats.add(errors=1)
        orch.finish_stream("grade")
        return

    executor = ThreadPoolExecutor(max_workers=orch.grade_concurrency)

    try:
        while not orch.shutdown_event.is_set() and stats.processed < orch.grade_limit:
            remaining = orch.grade_limit - stats.processed
            exclude_ids = set(orch.grade_in_flight) | set(orch.grade_seen_ids)
            poll_size = min(GRADE_POLL_SIZE, remaining)
            candidates = await asyncio.to_thread(
                _select_jobs,
                poll_size,
                None,
                exclude_ids,
            )
            jobs = _filter_grade_candidates(
                candidates,
                orch.grade_in_flight,
                orch.grade_seen_ids,
                remaining,
            )

            if not jobs:
                empty_polls += 1
                if empty_polls >= GRADE_EMPTY_POLLS_TO_DRAIN:
                    break
                await _sleep_with_shutdown(
                    orch.shutdown_event,
                    _grade_backoff_seconds(empty_polls),
                )
                continue

            empty_polls = 0
            loop = asyncio.get_running_loop()

            for job in jobs:
                job_id = job.get("id")
                if job_id:
                    orch.grade_in_flight.add(job_id)
                    orch.grade_seen_ids.add(job_id)

            tasks = [
                loop.run_in_executor(
                    executor,
                    _process_job,
                    job,
                    ctx["model"],
                    ctx["temperature"],
                    ctx["extract_temperature"],
                    ctx["max_tokens"],
                    ctx["max_retries"],
                    ctx["retry_delay"],
                    ctx["run_dir"],
                    ctx["career_profile"],
                    ctx["candidate_preferences"],
                )
                for job in jobs
            ]
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)

            for job, outcome in zip(jobs, outcomes):
                job_id = job.get("id")
                if job_id:
                    orch.grade_in_flight.discard(job_id)

                if isinstance(outcome, Exception):
                    stats.add(processed=1, errors=1)
                else:
                    stats.add(processed=1, passed=1)

    finally:
        executor.shutdown(wait=True)
        orch.finish_stream("grade")


async def judge_stream(orch: PipelineOrchestrator) -> None:
    stats = orch.stats["judge"]
    empty_polls = 0

    try:
        ctx = _init_judge_context()
    except Exception:
        stats.add(errors=1)
        orch.finish_stream("judge")
        return

    kimi_judge_module.THINKING = not orch.no_thinking
    sem = asyncio.Semaphore(orch.judge_concurrency)

    try:
        while not orch.shutdown_event.is_set() and stats.processed < orch.judge_limit:
            remaining = orch.judge_limit - stats.processed
            ranked_jobs = await asyncio.to_thread(
                _fetch_unscored_eligible_jobs,
                orch.db,
                None,
            )

            filtered_ranked: list[tuple[str, int, str]] = []
            for item in ranked_jobs:
                if not item:
                    continue
                job_id = item[0]
                if job_id in orch.judge_in_flight or job_id in orch.judge_seen_ids:
                    continue
                filtered_ranked.append(item)
                if len(filtered_ranked) >= remaining:
                    break

            if not filtered_ranked:
                empty_polls += 1
                if empty_polls >= JUDGE_EMPTY_POLLS_TO_DRAIN:
                    break
                await _sleep_with_shutdown(orch.shutdown_event, JUDGE_EMPTY_SLEEP)
                continue

            empty_polls = 0

            # Mark selected IDs seen up-front so retries/polls don't pick them again.
            for job_id, _score, _model in filtered_ranked:
                orch.judge_seen_ids.add(job_id)
                orch.judge_in_flight.add(job_id)

            hydrated = await asyncio.to_thread(_fetch_jobs_for_ids, orch.db, filtered_ranked)
            batch_results: list[dict[str, Any]] = []
            tasks = [
                judge_one_job(
                    sem,
                    ctx["client"],
                    orch.db,
                    job,
                    ctx["career_profile"],
                    ctx["candidate_preferences"],
                    int(job.get("sonnet_coverage") or 0),
                    batch_results,
                )
                for job in hydrated
            ]
            task_outcomes = await asyncio.gather(*tasks, return_exceptions=True)

            for item in filtered_ranked:
                orch.judge_in_flight.discard(item[0])

            internal_errors = sum(1 for item in task_outcomes if isinstance(item, Exception))
            if internal_errors:
                stats.add(errors=internal_errors)

            ok_count = sum(1 for row in batch_results if row.get("status") == "ok")
            err_count = sum(1 for row in batch_results if row.get("status") == "error")
            trunc_count = sum(1 for row in batch_results if row.get("status") == "truncated")

            stats.add(
                processed=len(batch_results),
                passed=ok_count,
                failed=trunc_count,
                errors=err_count,
            )

    finally:
        orch.finish_stream("judge")


def _fmt_stage(prefix: str, stats: StreamStats) -> str:
    return (
        f"{prefix}:p{stats.processed}/ok{stats.passed}/f{stats.failed}/e{stats.errors}"
    )


def _format_progress_line(orch: PipelineOrchestrator) -> str:
    for stage in orch.stats.values():
        stage.refresh_elapsed()

    elapsed = int(max(0.0, time.monotonic() - orch.started_at))
    mm = elapsed // 60
    ss = elapsed % 60
    active = ",".join(sorted(orch.active_streams)) or "none"

    parts = [
        f"[{mm:02d}:{ss:02d}]",
        _fmt_stage("T", orch.stats["triage"]),
        _fmt_stage("G", orch.stats["grade"]),
        _fmt_stage("J", orch.stats["judge"]),
        f"active={active}",
    ]
    return " | ".join(parts)


async def progress_reporter(orch: PipelineOrchestrator) -> None:
    try:
        while True:
            print(f"\r{_format_progress_line(orch)}", end="", flush=True)
            await asyncio.sleep(REPORT_INTERVAL)
    except asyncio.CancelledError:
        print(f"\r{_format_progress_line(orch)}", end="", flush=True)
        print()
        raise


def _install_sigint_handler(orch: PipelineOrchestrator) -> None:
    def _trigger_shutdown() -> None:
        if not orch.shutdown_event.is_set():
            print("\nSIGINT received, draining in-flight work before shutdown...")
            orch.shutdown_event.set()

    try:
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGINT, _trigger_shutdown)
    except (NotImplementedError, RuntimeError):
        signal.signal(signal.SIGINT, lambda _sig, _frame: _trigger_shutdown())


def _print_config(args: argparse.Namespace, stages: set[str]) -> None:
    print("=== Pipeline Orchestrator ===")
    print(f"stages={','.join(sorted(stages))}")
    print(
        "limits: "
        f"triage={args.triage_limit}, grade={args.grade_limit}, judge={args.judge_limit}"
    )
    print(
        "concurrency: "
        f"grade={args.grade_concurrency}, judge={args.judge_concurrency}"
    )
    print(f"thinking={'off' if args.no_thinking else 'on'}")


async def _run_dry_run(orch: PipelineOrchestrator) -> int:
    print("\nDRY RUN: counting currently eligible jobs")

    if "triage" in orch.stages:
        triage_jobs = await asyncio.to_thread(fetch_untriaged_jobs, orch.db, orch.triage_limit)
        print(
            f"  triage eligible: {len(triage_jobs)} "
            f"(limit {orch.triage_limit}, batch {TRIAGE_BATCH_SIZE})"
        )

    if "grade" in orch.stages:
        grade_jobs = await asyncio.to_thread(_select_jobs, orch.grade_limit, None, set())
        print(
            f"  grade eligible: {len(grade_jobs)} "
            f"(limit {orch.grade_limit}, poll {GRADE_POLL_SIZE})"
        )

    if "judge" in orch.stages:
        judge_jobs = await asyncio.to_thread(_fetch_unscored_eligible_jobs, orch.db, None)
        print(
            f"  judge eligible: {min(len(judge_jobs), orch.judge_limit)} "
            f"of {len(judge_jobs)} (limit {orch.judge_limit})"
        )

    return 0


def _print_final_summary(orch: PipelineOrchestrator) -> None:
    total_elapsed = int(max(0.0, time.monotonic() - orch.started_at))
    mm = total_elapsed // 60
    ss = total_elapsed % 60

    print("=== Final Summary ===")
    print(f"elapsed={mm:02d}:{ss:02d}")

    for stage in ("triage", "grade", "judge"):
        if stage not in orch.stages:
            continue
        stats = orch.stats[stage]
        print(
            f"  {stage:<6} processed={stats.processed} "
            f"ok={stats.passed} fail={stats.failed} err={stats.errors} "
            f"elapsed={stats.elapsed:.1f}s"
        )


async def run_pipeline(args: argparse.Namespace, db: Any | None = None) -> int:
    stages = _parse_stages(args.stages)
    _print_config(args, stages)

    orchestrator = PipelineOrchestrator(
        db=db or get_client(),
        stages=stages,
        triage_limit=max(0, args.triage_limit),
        grade_limit=max(0, args.grade_limit),
        judge_limit=max(0, args.judge_limit),
        grade_concurrency=max(1, args.grade_concurrency),
        judge_concurrency=max(1, args.judge_concurrency),
        no_thinking=bool(args.no_thinking),
    )

    if args.dry_run:
        return await _run_dry_run(orchestrator)

    _install_sigint_handler(orchestrator)

    stream_specs: list[tuple[str, Any]] = []
    if "triage" in stages:
        stream_specs.append(("triage", triage_stream(orchestrator)))
    if "grade" in stages:
        stream_specs.append(("grade", grader_stream(orchestrator)))
    if "judge" in stages:
        stream_specs.append(("judge", judge_stream(orchestrator)))

    if not stream_specs:
        print("No streams selected; exiting.")
        return 0

    orchestrator.active_streams = {name for name, _ in stream_specs}

    reporter_task = asyncio.create_task(progress_reporter(orchestrator))
    stream_tasks = [
        asyncio.create_task(coro, name=f"{name}_stream")
        for name, coro in stream_specs
    ]

    try:
        await asyncio.gather(*stream_tasks)
    finally:
        orchestrator.shutdown_event.set()
        reporter_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reporter_task

    _print_final_summary(orchestrator)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        return asyncio.run(run_pipeline(args))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
