param(
    [switch]$Apply,
    [int]$PageSize = 1000,
    [int]$SampleSize = 50
)

Write-Host "[DEPRECATED] scripts/backfill_location_buckets_v2.ps1 is disabled."
Write-Host "Use canonical classifier contract via scripts/backfill_location_buckets.py instead:"

$mode = if ($Apply) { "--apply" } else { "--dry-run" }
Write-Host "  python -m scripts.backfill_location_buckets $mode --page-size $PageSize --sample-size $SampleSize"

exit 1
