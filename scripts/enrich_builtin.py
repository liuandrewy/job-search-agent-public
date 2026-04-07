"""Batch enrich BuiltIn jobs via CDP Chrome + Playwright — bypasses Cloudflare.

Uses the shared JobSearchBot Chrome profile (port 9222) which has CF cookies.
Navigates to each BuiltIn page, extracts JD via `.html-parsed-content` selector,
and writes to Supabase.

Usage:
    python scripts/enrich_builtin.py --queue _builtin_enrich_queue.json
    python scripts/enrich_builtin.py --queue _builtin_enrich_queue.json --limit 50 --delay 3
    python scripts/enrich_builtin.py --queue _builtin_enrich_queue.json --dry-run

Queue file format (JSON array):
    [{"id": "uuid", "title": "...", "canonical_url": "https://www.builtinaustin.com/job/..."}]

Results are saved to _builtin_enrich_results.json (crash-resumable).
"""
import json
import time
import sys
import os
import argparse

# Fix Windows console encoding — BuiltIn titles contain Unicode dashes etc.
if sys.stdout.encoding and sys.stdout.encoding.lower().startswith("cp"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from playwright.sync_api import sync_playwright
from src.utils.chrome_cdp import ensure_chrome_cdp, CDP_PORT
from src.storage.supabase_client import SupabaseClient

RESULTS_FILE = "_builtin_enrich_results.json"
DELAY = 2.0  # seconds between navigations

JS_EXTRACT = """() => {
    const jd = document.querySelector('.html-parsed-content');
    if (jd && jd.innerText.trim().length > 50) return jd.innerText.trim();
    const post = document.querySelector('.job-post-item');
    if (post && post.innerText.trim().length > 50) return post.innerText.trim();
    return null;
}"""

# Detect closed / expired listings
JS_DETECT_CLOSED = """() => {
    const body = (document.body.innerText || '').substring(0, 3000).toLowerCase();
    if (/job\s+not\s+found|position.*closed|no longer.*available|page not found|404|this role is no longer|expired/.test(body))
        return true;
    return false;
}"""


def main():
    parser = argparse.ArgumentParser(description="Batch enrich BuiltIn jobs via CDP")
    parser.add_argument("--queue", required=True, help="Path to queue JSON file")
    parser.add_argument("--limit", type=int, default=0, help="Max jobs to process (0=all)")
    parser.add_argument("--delay", type=float, default=DELAY, help="Seconds between requests")
    parser.add_argument("--dry-run", action="store_true", help="Extract but don't save to DB")
    args = parser.parse_args()

    with open(args.queue, "r") as f:
        jobs = json.load(f)

    # Resume support: skip already-done jobs
    done_ids = set()
    results = []
    if os.path.exists(RESULTS_FILE):
        with open(RESULTS_FILE, "r") as f:
            results = json.load(f)
        done_ids = {r["id"] for r in results if r["status"] == "ok"}
        print(f"Resuming: {len(done_ids)} already done, {len(jobs) - len(done_ids)} remaining")

    sc = SupabaseClient()
    ok = len(done_ids)
    fail = sum(1 for r in results if r["status"] != "ok")

    # Ensure Chrome is running with CDP
    ensure_chrome_cdp()
    cdp_url = f"http://127.0.0.1:{CDP_PORT}"

    processed = 0
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()

        try:
            for i, job in enumerate(jobs):
                if job["id"] in done_ids:
                    continue
                if args.limit and processed >= args.limit:
                    print(f"\nHit --limit {args.limit}, stopping.")
                    break

                url = job["canonical_url"]
                job_id = job["id"]
                title = job.get("title", "?")

                jd = None
                closed = False
                last_err = ""
                for attempt in range(2):  # 1 retry
                    try:
                        page.wait_for_load_state("load", timeout=5000)
                    except Exception:
                        pass

                    try:
                        page.goto(url, wait_until="networkidle", timeout=25000)
                    except Exception as e:
                        if "ERR_ABORTED" not in str(e) and "interrupted" not in str(e):
                            last_err = str(e)[:120]
                            if attempt == 0:
                                time.sleep(2)
                                continue
                            break

                    try:
                        page.wait_for_selector(
                            ".html-parsed-content, .job-post-item",
                            timeout=10000,
                        )
                        jd = page.evaluate(JS_EXTRACT)
                        if jd and len(jd) >= 50:
                            break
                    except Exception as e:
                        # Selector not found — check if page says closed
                        try:
                            closed = page.evaluate(JS_DETECT_CLOSED)
                        except Exception:
                            pass
                        last_err = str(e)[:120]
                        if attempt == 0:
                            time.sleep(2)

                if jd and len(jd) >= 50:
                    if not args.dry_run:
                        sc.update_job_enrichment(job_id, jd)
                    print(f"[{i+1}/{len(jobs)}] OK ({len(jd):,} chars): {title}")
                    results.append({"id": job_id, "status": "ok", "chars": len(jd), "title": title})
                    ok += 1
                    done_ids.add(job_id)
                elif closed:
                    if not args.dry_run:
                        sc.client.table('jobs').update({
                            'enrichment_failure_reason': f"Closed: BuiltIn listing expired/removed",
                            'enriched_at': time.strftime('%Y-%m-%dT%H:%M:%SZ'),
                        }).eq('id', job_id).execute()
                    print(f"[{i+1}/{len(jobs)}] CLOSED: {title}")
                    results.append({"id": job_id, "status": "closed", "title": title})
                    fail += 1
                elif last_err:
                    print(f"[{i+1}/{len(jobs)}] FAIL: {title} — {last_err}")
                    results.append({"id": job_id, "status": "error", "error": last_err, "title": title})
                    fail += 1
                else:
                    print(f"[{i+1}/{len(jobs)}] SKIP (no JD): {title}")
                    results.append({"id": job_id, "status": "no_jd", "title": title})
                    fail += 1

                processed += 1

                # Save progress after each job (crash-safe)
                with open(RESULTS_FILE, "w") as f:
                    json.dump(results, f, indent=2)

                time.sleep(args.delay)

        finally:
            page.close()
            browser.close()  # disconnects CDP, doesn't kill Chrome

    print(f"\nDone: {ok} ok, {fail} failed, {processed} processed this run, {len(jobs)} total")


if __name__ == "__main__":
    main()
