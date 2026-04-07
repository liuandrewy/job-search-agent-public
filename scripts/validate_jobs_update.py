"""
Job Validation Update Script
Generated: 2026-02-12
Validates 50 pending enrichment jobs, hides dead/hallucinated listings, updates URLs.
"""
import sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

# --- Dead listings ---
dead_jobs = [
    ("c65908ee-f86c-48d8-bcd3-a4ae689f43aa", "Tenstorrent 'Chief of Staff, AI' — Greenhouse redirects to general board, not in 81 current openings"),
    ("95aa55e4-983a-4bb8-8fcd-2fc4e548f46f", "Tenstorrent 'Chief of Staff, CPU' — removed from active Greenhouse board"),
    ("aa26f0a9-134c-4193-b65c-ebe4de8dd358", "Serent Capital 'Director, Pricing & Product Marketing' — Breezy HR shows Position Closed"),
    ("4062839d-8098-4b16-8a82-ca7d93597515", "Serent Capital 'Senior Director, Growth Team' — Breezy HR shows Position Closed"),
    ("3d3441be-31e1-44f8-9568-f685cf08d9d9", "Upwork 'Chief of Staff to Enterprise GM' — not in 53 current Upwork openings (Greenhouse)"),
    ("b89f080d-87a8-4dc3-b446-3718721f6c35", "SamCart 'Chief of Staff to CEO' — Greenhouse 500, migrated to Workable, only 1 open position"),
    ("30431532-541f-4783-b030-c9d0b5ebec64", "Cloudflare 'Chief of Staff to CTO' — Greenhouse ?error=true, Built In confirms removed Jan 27 2026"),
    ("d78e4851-2316-4e07-9e78-87512d695442", "Microsoft 'Director, S&O for Startups' — 404 on careers.microsoft.com, listing expired"),
    ("2c72d2e2-9bc1-4fa8-9dde-b23fa6cd56c9", "Procore 'Director, Pricing & Monetization' — BuiltIn 404, SmartRecruiters shows expired"),
    ("98ed6d89-c5b3-4890-b5d4-858dafd91ded", "Random Golf Club 'Chief of Staff' — BuiltIn 404, removed Nov 28 2024"),
    ("04fbd5e2-c3e0-46e9-b36f-24935022b026", "LegalZoom 'Head of Strategy & Operations' — BuiltIn 404, removed Apr 15 2022"),
    ("e1be2c0c-e448-4aa9-af08-dc5a703cdb48", "Realtor.com 'Chief of Staff to CEO' — BuiltIn 404, removed Nov 8 2024, role filled"),
    ("be63e0c3-9edc-414b-9ba4-caa664a0a5e5", "Upwork 'Chief of Staff to Enterprise GM' (BuiltIn) — BuiltIn 404, Greenhouse redirects to general board"),
    ("815d8a7a-b73c-4d8c-b586-30511369cd43", "Way 'Chief of Staff to CEO' — BuiltIn 404, removed Jul 22 2024"),
    ("ae8f15bd-3910-4e39-952c-6fd62cdffaf3", "Favor 'Chief of Staff' — BuiltIn 404, removed Jun 20 2023"),
    ("3bc01105-d1c0-4248-a4b8-cba0291aeeae", "Google 'Vendor Strategy & Operations Leader' — generic URL, ZipRecruiter confirms expired"),
]
for job_id, reason in dead_jobs:
    db.client.table('jobs').update({
        'is_hidden': True,
    }).eq('id', job_id).execute()
    print(f"Hidden (dead): {job_id} — {reason}")

# --- Hallucinations ---
hallucination_jobs = [
    ("371e9f59-6f75-4210-9445-afda0f7b6b8c", "Ontra 'Staff BizOps Manager' — generic careers URL, zero results across all platforms, no evidence role ever existed"),
]
for job_id, reason in hallucination_jobs:
    db.client.table('jobs').update({
        'is_hidden': True,
    }).eq('id', job_id).execute()
    print(f"Hidden (hallucination): {job_id} — {reason}")

# --- URL updates ---
updated_jobs = [
    ("bfe7adf0-eb0f-4a55-aa80-ef4c74275dfe", "https://jobs.ashbyhq.com/junipersquare/73c675b5-30fe-43a0-adaa-39f1d900be9d", "Juniper Square 'Chief of Staff' — BuiltIn dead, active on Ashby"),
    ("439f1336-ee70-4fa7-ad8f-ea4ac32e0ad8", "https://careersatdoordash.com/jobs/associate-marketplace---strategy-operations/7514810", "DoorDash 'Associate, Marketplace - S&O' — original URL lacked job ID"),
    ("ed7ac621-307b-4657-b11b-cfb3cd25b88e", "https://careersatdoordash.com/jobs/senior-manager-strategic-growth---strategy-operations/6702001", "DoorDash 'Sr Mgr, Strategic Growth' — bizops.careers 404, found on DoorDash careers"),
]
for job_id, new_url, reason in updated_jobs:
    db.client.table('jobs').update({
        'canonical_url': new_url,
    }).eq('id', job_id).execute()
    print(f"Updated URL: {job_id} — {reason}")

print(f"\nDone. Hidden {len(dead_jobs)} dead + {len(hallucination_jobs)} hallucinations. Updated {len(updated_jobs)} URLs.")
