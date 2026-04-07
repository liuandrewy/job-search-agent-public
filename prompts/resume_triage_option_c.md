# Resume Triage (Option C) — Token-Light Disqualifier

Purpose: Disqualify jobs that are obviously not worth running JD Requirement Match on.

This is NOT resume scoring. Do not try to approximate `resume_fit_score`. Only decide:
- `keep`: not obviously disqualified
- `drop`: obviously not worth scoring
- `defer`: need more info (usually missing description) to avoid false negatives

Hard disqualifiers (drop if clearly true):
- Compensation: if salary info is available and implies < $150K base (or a clearly below-threshold range), drop.
- Location: if job is not Austin, Remote (US), SF, or NYC (or `location_bucket` not in `{austin,remote,sf_ny}`), drop.
- Title/function mismatch: clearly not Strategy/Ops/BizOps/CoS/GM/generalist operator work (e.g., sales, recruiting, pure engineering).
- Seniority too low: intern, coordinator, assistant, junior, entry-level analyst (unless explicitly a rare exception).

Deterministic fields provided by the caller:
- `location_ok` and `comp_below_150` are computed already. Do NOT contradict them.
  - If `location_ok=false` you should include `wrong_location`.
  - If `comp_below_150=true` you should include `comp_below_150`.

Soft disqualifiers (usually keep unless explicit):
- Role is very specific but still plausibly operator/generalist.
- No description / snippet-only: prefer `defer` over `drop`.

People management cap note:
- Candidate has ~1 year direct people management; do NOT drop solely for “4+ years mgmt” unless the role is explicitly manager-of-managers heavy and otherwise clearly mismatched.

Option C flow:
1) Pass 1 (title-only): decide using only structured fields and title.
2) Pass 2 (excerpt): for non-dropped jobs, read a short excerpt and drop only if explicit disqualifier appears (travel-heavy, on-call/shift, field-based, comp below threshold, wrong location, etc.).

Output must be strict JSON with:
{
  "results": [
    {
      "id": "...",
      "decision": "keep|drop|defer",
      "reasons": ["..."],
      "confidence": 0.0
    }
  ]
}

Rules:
- Be conservative with `drop`. If uncertain, choose `keep` or `defer`.
- Use short reason codes (e.g., `comp_below_150`, `wrong_location`, `junior_title`, `wrong_function`, `needs_description`, `travel_heavy`).
- Do not invent facts not present in the inputs.
