"""One-off script to mark zombie pipeline runs as failed.

Finds all pipeline_runs where status='running' and started_at is older
than 1 hour, then marks them as 'failed' with a cleanup note.
"""

import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone, timedelta
from src.storage.supabase_client import SupabaseClient


def fix_zombie_runs():
    db = SupabaseClient()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()

    # Find all zombie runs
    result = db.client.table('pipeline_runs').select('id, status, started_at').eq(
        'status', 'running'
    ).lt('started_at', cutoff).execute()

    zombies = result.data
    print(f"Found {len(zombies)} zombie run(s)")

    for run in zombies:
        print(f"  Fixing run {run['id']} (started {run['started_at']})")
        db.client.table('pipeline_runs').update({
            'status': 'failed',
            'completed_at': datetime.now(timezone.utc).isoformat(),
            'error_message': 'Zombie cleanup: run was stuck in running status and never completed'
        }).eq('id', run['id']).execute()

    # Verify: no more zombie runs
    verify = db.client.table('pipeline_runs').select('id, started_at').eq(
        'status', 'running'
    ).lt('started_at', cutoff).execute()

    if len(verify.data) == 0:
        print(f"Verified: 0 zombie runs remaining (fixed {len(zombies)})")
    else:
        print(f"WARNING: {len(verify.data)} zombie runs still remain!")
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(fix_zombie_runs())
