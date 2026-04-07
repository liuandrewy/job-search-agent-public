"""Diagnostic script: investigate scoring errors and test fixes."""

import sys
import os
import json
import re

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient
from src.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

def main():
    db = SupabaseClient()

    print("=" * 70)
    print("STEP 1: Query scoring errors from pipeline_errors")
    print("=" * 70)

    result = db.client.table('pipeline_errors') \
        .select('error_type, message, stack_trace, created_at') \
        .eq('source', 'scoring') \
        .order('created_at', desc=True) \
        .limit(20) \
        .execute()

    errors = result.data
    print(f"\nFound {len(errors)} scoring errors total\n")

    # Group by distinct error messages (first 200 chars)
    seen_messages = {}
    for err in errors:
        key = err['message'][:200]
        if key not in seen_messages:
            seen_messages[key] = err
        if len(seen_messages) >= 10:
            break

    for i, (key, err) in enumerate(seen_messages.items(), 1):
        print(f"--- Error {i} ({err['error_type']}) ---")
        print(f"Message: {err['message'][:500]}")
        if err.get('stack_trace'):
            # Show just the last few lines of stack trace
            lines = err['stack_trace'].strip().split('\n')
            print(f"Stack trace (tail):")
            for line in lines[-5:]:
                print(f"  {line}")
        print()

    print("=" * 70)
    print("STEP 2: LLM configuration")
    print("=" * 70)
    print(f"LLM_BASE_URL: {LLM_BASE_URL}")
    print(f"LLM_MODEL: {LLM_MODEL}")
    print(f"LLM_API_KEY: {'***' + LLM_API_KEY[-4:] if LLM_API_KEY else 'NOT SET'}")

    print("\n" + "=" * 70)
    print("STEP 3: Fetch 3 unscored jobs")
    print("=" * 70)

    unscored = db.get_unscored_jobs(limit=3)
    print(f"\nFound {len(unscored)} unscored jobs\n")

    for i, job in enumerate(unscored, 1):
        print(f"Job {i}: {job.get('title', '?')} at {job.get('company_name', '?')}")
        print(f"  ID: {job['id']}")
        print(f"  Location: {job.get('location', '?')}")
        print(f"  Snippet: {(job.get('description_snippet') or '')[:100]}...")
        print()

    if not unscored:
        print("No unscored jobs to test with. Exiting.")
        return

    print("=" * 70)
    print("STEP 4: Test single-job scoring with RAW response inspection")
    print("=" * 70)

    from openai import OpenAI
    from src.llm.client import build_system_prompt, build_single_job_prompt, normalize_category

    client = OpenAI(
        api_key=LLM_API_KEY,
        base_url=LLM_BASE_URL,
        timeout=60
    )

    system_prompt = build_system_prompt()

    for i, job in enumerate(unscored[:3], 1):
        print(f"\n--- Scoring Job {i}: {job.get('title', '?')} ---")

        user_prompt = build_single_job_prompt(
            title=job.get('title', ''),
            company=job.get('company_name', ''),
            location=job.get('location', 'Not specified'),
            description=job.get('description_snippet', '') or 'No description'
        )

        try:
            response = client.chat.completions.create(
                model=LLM_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.1
            )

            raw_content = response.choices[0].message.content
            print(f"Finish reason: {response.choices[0].finish_reason}")
            print(f"Raw response ({len(raw_content or '')} chars):")
            print(repr(raw_content[:1000]))
            print()

            # Now try to parse it
            content = (raw_content or '').strip()

            # Strip markdown fences
            if content.startswith('```'):
                content = re.sub(r'^```(?:json)?\s*', '', content)
                content = re.sub(r'\s*```$', '', content)
                print(f"After stripping fences: {repr(content[:500])}")

            # Try to find JSON object
            if not content.startswith('{'):
                json_match = re.search(r'\{.*\}', content, re.DOTALL)
                if json_match:
                    content = json_match.group()
                    print(f"Extracted JSON object: {repr(content[:500])}")
                else:
                    print(f"FAILED: No JSON object found in response")
                    continue

            parsed = json.loads(content)
            category = normalize_category(parsed.get('classification', ''))
            reasoning = parsed.get('reasoning', '')
            print(f"Parsed OK -> category={category}, reasoning={reasoning[:150]}")

            # Try to write to DB
            try:
                db.update_job_score(
                    job_id=job['id'],
                    fit_category=category,
                    fit_reasoning=reasoning[:1000]
                )
                print(f"DB write SUCCESS for job {job['id']}")
            except Exception as e:
                print(f"DB write FAILED: {e}")

        except Exception as e:
            print(f"LLM call FAILED: {type(e).__name__}: {e}")

    print("\n" + "=" * 70)
    print("STEP 5: Test batch scoring with RAW response inspection")
    print("=" * 70)

    from src.llm.client import build_batch_prompt

    job_lines = []
    for i, job in enumerate(unscored[:3], 1):
        snippet = (job.get('description_snippet', '') or '')[:800]
        job_lines.append(
            f"---\nJob {i}:\nTitle: {job.get('title', 'Unknown')}\n"
            f"Company: {job.get('company_name', 'Unknown')}\n"
            f"Location: {job.get('location', 'Not specified')}\n"
            f"Description: {snippet}"
        )

    jobs_text = "\n".join(job_lines)
    user_prompt = build_batch_prompt(jobs_text)

    try:
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.1
        )

        raw_content = response.choices[0].message.content
        print(f"\nFinish reason: {response.choices[0].finish_reason}")
        print(f"Raw batch response ({len(raw_content or '')} chars):")
        print(repr(raw_content[:2000]))

        content = (raw_content or '').strip()

        if content.startswith('```'):
            content = re.sub(r'^```(?:json)?\s*', '', content)
            content = re.sub(r'\s*```$', '', content)
            print(f"\nAfter stripping fences: {repr(content[:500])}")

        if not content.startswith('['):
            array_match = re.search(r'\[[\s\S]*\]', content)
            if array_match:
                content = array_match.group()
                print(f"Extracted JSON array: {repr(content[:500])}")

        results = json.loads(content)
        print(f"\nParsed OK -> {len(results)} results")
        for r in results:
            cat = normalize_category(r.get('classification', r.get('category', '')))
            print(f"  Job {r.get('index')}: {cat} - {r.get('reasoning', '')[:100]}")

    except Exception as e:
        print(f"\nBatch scoring FAILED: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()


if __name__ == '__main__':
    main()
