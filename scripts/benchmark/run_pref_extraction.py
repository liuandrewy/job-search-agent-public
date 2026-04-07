"""Run preference-extraction benchmark across multiple LLM providers.

Loads gold-standard test cases with expected outputs, calls each model
to extract structured preferences from feedback conversations, and
compares results against expectations.

Usage:
    python -m scripts.benchmark.run_pref_extraction --models claude-opus,gemini-flash
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from scripts.benchmark.providers import get_provider

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
GOLD_PATH = os.path.join(PROJECT_ROOT, 'scripts', 'benchmark', 'gold', 'preference_cases.json')
RESULTS_DIR = os.path.join(PROJECT_ROOT, 'benchmarks', 'results')

SYSTEM_PROMPT = """You are analyzing a feedback conversation about a job match. Extract structured preferences from the conversation.

Return ONLY valid JSON with this exact structure (no markdown, no explanation):
{
  "liked": ["aspect1", "aspect2"],
  "disliked": ["aspect1"],
  "preference_updates": ["Prefer X over Y", "Avoid Z"],
  "score_opinion": "too_high" | "too_low" | "accurate"
}

Rules:
- "liked": specific aspects the user liked about this job/match (0-5 items)
- "disliked": specific aspects the user disliked (0-5 items)
- "preference_updates": actionable scoring adjustments for future matches, phrased as instructions (0-5 items)
- "score_opinion": whether the user thinks the score was too high, too low, or accurate
- If unclear, default score_opinion to "accurate"
- Be specific and concrete, not generic"""


def build_extraction_prompt(case: dict) -> str:
    ctx = case['job_context']
    context_line = f"Job: {ctx['title']} at {ctx['company_name']} (score: {ctx.get('resume_fit_score', '?')}/10)"
    conversation = "\n".join(
        f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
        for m in case['messages']
    )
    return f"{context_line}\n\nConversation:\n{conversation}"


def load_gold_cases() -> list:
    """Load gold-standard preference extraction test cases."""
    if not os.path.exists(GOLD_PATH):
        print(f"ERROR: Gold standard file not found at {GOLD_PATH}")
        print("Create the file at scripts/benchmark/gold/preference_cases.json first.")
        sys.exit(1)

    with open(GOLD_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)

    cases = data.get('cases', [])
    if not cases:
        print("ERROR: No test cases found in gold standard file.")
        sys.exit(1)

    return cases


def parse_json_response(content: str) -> tuple:
    """Attempt to parse JSON from the model response.

    Returns (parsed_dict, success_bool).
    """
    # Strip markdown code fences if present
    text = content.strip()
    if text.startswith('```'):
        lines = text.split('\n')
        # Remove first and last lines (``` markers)
        lines = [l for l in lines if not l.strip().startswith('```')]
        text = '\n'.join(lines).strip()

    try:
        parsed = json.loads(text)
        return parsed, True
    except json.JSONDecodeError:
        return {}, False


def run_extraction_for_model(model_name: str, cases: list) -> dict:
    """Run preference extraction for all test cases with a single model."""
    print(f"\n{'='*60}")
    print(f"  Model: {model_name}")
    print(f"  Cases: {len(cases)}")
    print(f"{'='*60}")

    provider = get_provider(model_name)
    results = []

    for i, case in enumerate(cases, 1):
        case_id = case.get('case_id', f'case_{i}')
        description = case.get('description', '')
        expected = case.get('expected', {})
        print(f"  [{i}/{len(cases)}] {case_id}: {description}")

        user_prompt = build_extraction_prompt(case)

        try:
            result = provider.complete(
                system=SYSTEM_PROMPT,
                user=user_prompt,
                json_mode=True,
                temperature=0.1,
                max_tokens=1024,
            )

            actual, parse_success = parse_json_response(result.content)

            score_opinion_match = (
                actual.get('score_opinion') == expected.get('score_opinion')
                if parse_success
                else False
            )

            results.append({
                'case_id': case_id,
                'description': description,
                'expected': expected,
                'actual': actual if parse_success else {'raw': result.content},
                'score_opinion_match': score_opinion_match,
                'latency_ms': result.latency_ms,
                'tokens': {
                    'prompt': result.usage.get('prompt_tokens', 0),
                    'completion': result.usage.get('completion_tokens', 0),
                    'total': result.usage.get('total_tokens', 0),
                },
                'parse_success': parse_success,
            })

            status = 'MATCH' if score_opinion_match else 'MISMATCH'
            parse_label = 'OK' if parse_success else 'PARSE_FAIL'
            print(f"           {result.latency_ms}ms | {parse_label} | score_opinion: {status}")

        except Exception as e:
            print(f"           ERROR: {e}")
            results.append({
                'case_id': case_id,
                'description': description,
                'expected': expected,
                'actual': {'error': str(e)},
                'score_opinion_match': False,
                'latency_ms': 0,
                'tokens': {'prompt': 0, 'completion': 0, 'total': 0},
                'parse_success': False,
            })

    # Summary stats
    total = len(results)
    parse_ok = sum(1 for r in results if r['parse_success'])
    opinion_ok = sum(1 for r in results if r['score_opinion_match'])
    print(f"\n  Summary: {parse_ok}/{total} parsed, {opinion_ok}/{total} score_opinion matched")

    return {
        'model_name': model_name,
        'model_id': provider.model_id,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'total_cases': total,
        'results': results,
    }


def save_results(output: dict, model_name: str):
    """Save results to benchmarks/results/pref_extraction_{model_name}.json."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, f'pref_extraction_{model_name}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\n  Saved: {path}")


def main():
    parser = argparse.ArgumentParser(
        description='Run preference-extraction benchmark across LLM providers.'
    )
    parser.add_argument(
        '--models', required=True,
        help='Comma-separated list of model names (e.g. claude-opus,gemini-flash)'
    )
    args = parser.parse_args()

    model_names = [m.strip() for m in args.models.split(',') if m.strip()]
    if not model_names:
        print("ERROR: No models specified.")
        sys.exit(1)

    # Load gold-standard test cases
    print("Loading gold-standard test cases...")
    cases = load_gold_cases()
    print(f"Loaded {len(cases)} test cases")

    # Run each model
    for model_name in model_names:
        try:
            output = run_extraction_for_model(model_name, cases)
            save_results(output, model_name)
        except Exception as e:
            print(f"\nERROR running model {model_name}: {e}")
            continue

    print("\nDone.")


if __name__ == '__main__':
    main()
