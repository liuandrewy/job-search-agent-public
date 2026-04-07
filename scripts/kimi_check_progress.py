#!/usr/bin/env python3
"""Check Kimi grading progress. Supports --worker A/B or reads all workers."""
import sys, os, json, argparse
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from dotenv import load_dotenv
load_dotenv()
from src.storage.supabase_client import get_client

parser = argparse.ArgumentParser()
parser.add_argument('--worker', default=None, help='Worker ID (A, B, or omit for combined)')
args = parser.parse_args()

db = get_client()
kimi = db.table('requirement_matches').select('job_id').eq('model', 'kimi').execute().data
db_count = len(kimi)

base = os.path.join(os.path.dirname(__file__), '..')

# Find results files
if args.worker:
    files = [(args.worker, os.path.join(base, f'_kimi_sequential_results_{args.worker}.json'))]
else:
    # Try both workers + legacy file
    files = []
    for w in ['A', 'B']:
        p = os.path.join(base, f'_kimi_sequential_results_{w}.json')
        if os.path.exists(p):
            files.append((w, p))
    legacy = os.path.join(base, '_kimi_sequential_results.json')
    if os.path.exists(legacy) and not files:
        files.append(('legacy', legacy))

all_results = []
for label, path in files:
    try:
        r = json.load(open(path, encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        r = []
    ok = sum(1 for x in r if x['status'] == 'ok')
    fail = len(r) - ok
    print(f'[Worker {label}] {len(r)} done (OK: {ok}, Failed: {fail})')
    if r:
        print(f'  Last: {r[-1]["status"]} | {r[-1]["label"]}')
    all_results.extend(r)

print(f'\nDB: {db_count} kimi scores total')

if all_results:
    ok_results = [x for x in all_results if x['status'] == 'ok']
    if ok_results:
        times = [x['elapsed'] for x in ok_results]
        avg = sum(times) / len(times)
        # Estimate remaining from DB
        remaining = max(0, 618 - db_count)  # approximate total eligible
        print(f'Avg: {avg:.0f}s | Remaining: ~{remaining} | ETA: {avg * remaining / 3600:.1f}hr')
