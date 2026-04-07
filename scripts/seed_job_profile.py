#!/usr/bin/env python3
"""Seed job_profile table with target role criteria for scoring/triage.

The job_profile row tells the grading pipeline what kind of roles you're
targeting. Without it, JD grading and triage prompts lack context about
your background and preferences.

Edit the PROFILE dict below with your own values, then run:
    python scripts/seed_job_profile.py

This is idempotent — it upserts on user_id='default'.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient


# ============================================================================
# EDIT THIS — replace with your own profile
# ============================================================================
PROFILE = {
    'user_id': 'default',

    # What roles are you targeting? Free text, read by grading prompts.
    'target_roles': (
        'Strategy & Operations, Business Operations, Chief of Staff, '
        'General Manager, Strategic Initiatives, BizOps, '
        'AI/Agent Product Manager'
    ),

    # Roles to exclude even if they match keywords
    'excluded_roles': (
        'Software Engineer, Data Scientist, Sales, Marketing, '
        'HR/People Ops, Finance/Accounting, Legal, Recruiting'
    ),

    # Where are you willing to work?
    'location_preferences': (
        'Austin TX (preferred), San Francisco/Bay Area, New York, '
        'Seattle, Remote (US)'
    ),

    # Min/max years of experience for seniority targeting
    'seniority_min_years': 4,
    'seniority_max_years': 15,

    # Your background summary (read by grading prompts at runtime)
    'background': (
        'Replace this with a 2-3 sentence summary of your career background. '
        'Example: "5 years in strategy & operations across logistics and '
        'management consulting. Built and led dispatch team at a Series B '
        'trucking startup. McKinsey engagement manager experience."'
    ),

    # What makes a job a good fit? Criteria beyond title/location.
    'target_criteria': (
        'Replace this with what you look for in a role. '
        'Example: "High autonomy, small team, operator role not just analyst. '
        'Prefer companies with real revenue over pre-revenue startups. '
        'Industry fit: logistics, supply chain, SaaS, AI/ML."'
    ),

    # What to avoid?
    'exclusion_criteria': (
        'Replace this with dealbreakers. '
        'Example: "Pure people management roles, companies with <10 employees, '
        'non-US positions, roles requiring 10+ years experience."'
    ),

    # Any additional instructions for the scoring pipeline
    'additional_instructions': '',
}


def main():
    print("Job Profile Seed Script")
    print("=" * 40)

    db = SupabaseClient()

    try:
        db.client.table('job_profile').upsert(
            PROFILE,
            on_conflict='user_id'
        ).execute()
        print(f"[OK] Upserted job_profile for user_id='{PROFILE['user_id']}'")
        print("\nFields seeded:")
        for key, val in PROFILE.items():
            preview = str(val)[:80] + ('...' if len(str(val)) > 80 else '')
            print(f"  {key}: {preview}")
    except Exception as e:
        print(f"[ERROR] Failed to upsert job_profile: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
