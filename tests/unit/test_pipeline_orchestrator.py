"""Unit tests for scripts.pipeline_orchestrator."""

import argparse
import asyncio

from scripts import pipeline_orchestrator as orch


def _args(**overrides):
    base = dict(
        stages="triage,grade,judge",
        triage_limit=600,
        grade_limit=100,
        judge_limit=50,
        grade_concurrency=5,
        judge_concurrency=5,
        no_thinking=False,
        dry_run=False,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def test_streamstats_accumulation():
    stats = orch.StreamStats()
    stats.add(processed=5, passed=3, failed=2)
    stats.add(processed=2, passed=1, errors=1)
    stats.refresh_elapsed()

    assert stats.processed == 7
    assert stats.passed == 4
    assert stats.failed == 2
    assert stats.errors == 1
    assert stats.elapsed >= 0


def test_triage_stream_exits_after_three_empty_polls(monkeypatch):
    calls = {"count": 0}

    def _fake_fetch(_db, _limit=600):
        calls["count"] += 1
        return []

    async def _fast_sleep(_event, _seconds):
        return None

    monkeypatch.setattr(orch, "fetch_untriaged_jobs", _fake_fetch)
    monkeypatch.setattr(orch, "_sleep_with_shutdown", _fast_sleep)

    pipeline = orch.PipelineOrchestrator(
        db=object(),
        stages={"triage"},
        triage_limit=600,
        grade_limit=0,
        judge_limit=0,
        grade_concurrency=1,
        judge_concurrency=1,
    )
    pipeline.active_streams = {"triage"}

    asyncio.run(orch.triage_stream(pipeline))

    assert calls["count"] == orch.TRIAGE_EMPTY_POLLS_TO_DRAIN
    assert pipeline.stats["triage"].processed == 0
    assert "triage" not in pipeline.active_streams


def test_stage_subset_selection_excludes_judge(monkeypatch):
    called = []

    async def _triage(_orch):
        called.append("triage")

    async def _grade(_orch):
        called.append("grade")

    async def _judge(_orch):
        called.append("judge")

    async def _reporter(_orch):
        await asyncio.sleep(0)

    monkeypatch.setattr(orch, "triage_stream", _triage)
    monkeypatch.setattr(orch, "grader_stream", _grade)
    monkeypatch.setattr(orch, "judge_stream", _judge)
    monkeypatch.setattr(orch, "progress_reporter", _reporter)
    monkeypatch.setattr(orch, "_install_sigint_handler", lambda _orch: None)

    rc = asyncio.run(
        orch.run_pipeline(
            _args(
                stages="triage,grade",
                triage_limit=1,
                grade_limit=1,
                judge_limit=1,
            ),
            db=object(),
        )
    )

    assert rc == 0
    assert "triage" in called
    assert "grade" in called
    assert "judge" not in called


def test_in_flight_set_prevents_duplicate_grade_selection():
    candidates = [
        {"id": "job-a"},
        {"id": "job-b"},
        {"id": "job-a"},
        {"id": "job-c"},
    ]
    selected = orch._filter_grade_candidates(
        candidates=candidates,
        in_flight={"job-b"},
        seen_ids={"job-c"},
        max_count=10,
    )

    assert [job["id"] for job in selected] == ["job-a"]


def test_dry_run_mode(monkeypatch, capsys):
    monkeypatch.setattr(
        orch,
        "fetch_untriaged_jobs",
        lambda _db, _limit=600: [{"id": "t1"}, {"id": "t2"}],
    )
    monkeypatch.setattr(
        orch,
        "_select_jobs",
        lambda _limit, _min_score=None, _exclude_ids=None: [
            {"id": "g1"},
            {"id": "g2"},
            {"id": "g3"},
        ],
    )
    monkeypatch.setattr(
        orch,
        "_fetch_unscored_eligible_jobs",
        lambda _db, _location_filter=None: [
            ("j1", 90, "sonnet"),
            ("j2", 80, "sonnet"),
            ("j3", 75, "sonnet"),
        ],
    )

    async def _should_not_run(_orch):
        raise AssertionError("stream should not run during dry-run")

    monkeypatch.setattr(orch, "triage_stream", _should_not_run)
    monkeypatch.setattr(orch, "grader_stream", _should_not_run)
    monkeypatch.setattr(orch, "judge_stream", _should_not_run)

    rc = asyncio.run(
        orch.run_pipeline(
            _args(
                dry_run=True,
                triage_limit=100,
                grade_limit=100,
                judge_limit=2,
            ),
            db=object(),
        )
    )

    out = capsys.readouterr().out
    assert rc == 0
    assert "DRY RUN" in out
    assert "triage eligible: 2" in out
    assert "grade eligible: 3" in out
    assert "judge eligible: 2 of 3" in out
