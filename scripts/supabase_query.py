#!/usr/bin/env python3
"""Run SQL against the Supabase Management API.

Usage examples:
  python scripts/supabase_query.py --query "select now()"
  python scripts/supabase_query.py --file scripts/migrations/032_fix_stringified_jd_requirements.sql
  Get-Content scripts/migrations/032_fix_stringified_jd_requirements.sql | python scripts/supabase_query.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv


DEFAULT_TIMEOUT_SECONDS = 60


class SupabaseQueryError(RuntimeError):
    """Raised when Supabase Management API query execution fails."""


def extract_project_ref(supabase_url: str) -> str:
    """Extract project ref from a Supabase URL like https://xxxxx.supabase.co."""
    parsed = urlparse(supabase_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Invalid SUPABASE_URL: {supabase_url!r}")

    hostname = parsed.hostname.strip().lower()
    if not hostname.endswith(".supabase.co"):
        raise ValueError(
            f"SUPABASE_URL must end with .supabase.co; got {parsed.hostname!r}"
        )

    project_ref = hostname.split(".", 1)[0]
    if not project_ref:
        raise ValueError(f"Could not derive project ref from SUPABASE_URL: {supabase_url!r}")
    return project_ref


def resolve_project_ref(project_ref: str | None) -> str:
    """Resolve project ref from arg, env var, or SUPABASE_URL."""
    if project_ref:
        return project_ref

    env_project_ref = os.getenv("SUPABASE_PROJECT_REF")
    if env_project_ref:
        return env_project_ref

    supabase_url = os.getenv("SUPABASE_URL")
    if not supabase_url:
        raise ValueError(
            "Missing project ref. Set --project-ref, SUPABASE_PROJECT_REF, or SUPABASE_URL."
        )
    return extract_project_ref(supabase_url)


def resolve_access_token(token: str | None, token_env_var: str = "SUPABASE_ACCESS_TOKEN") -> str:
    """Resolve Supabase access token from arg or env var."""
    if token:
        return token

    env_token = os.getenv(token_env_var)
    if env_token:
        return env_token

    raise ValueError(
        f"Missing access token. Set --access-token or {token_env_var}."
    )


def build_management_api_url(project_ref: str) -> str:
    """Build Supabase Management API URL for SQL query execution."""
    return f"https://api.supabase.com/v1/projects/{project_ref}/database/query"


def execute_query(
    query: str,
    *,
    project_ref: str,
    access_token: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> Any:
    """Execute SQL query via Supabase Management API and return parsed JSON response."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise ValueError("Query is empty.")

    url = build_management_api_url(project_ref)
    response = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        json={"query": cleaned_query},
        timeout=timeout_seconds,
    )

    try:
        payload = response.json()
    except ValueError:
        payload = {"raw": response.text}

    if not response.ok:
        raise SupabaseQueryError(
            f"Supabase query failed ({response.status_code}): {payload}"
        )

    return payload


def load_query_from_args(args: argparse.Namespace) -> str:
    """Load SQL query from --query, --file, or stdin."""
    if args.query:
        return args.query

    if args.file:
        return Path(args.file).read_text(encoding="utf-8")

    if not sys.stdin.isatty():
        return sys.stdin.read()

    raise ValueError("No SQL query provided. Use --query, --file, or stdin.")


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Run SQL against the Supabase Management API.",
    )
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument("--query", help="SQL query string to execute.")
    source_group.add_argument("--file", help="Path to a SQL file to execute.")

    parser.add_argument(
        "--project-ref",
        help="Supabase project ref (falls back to SUPABASE_PROJECT_REF or SUPABASE_URL).",
    )
    parser.add_argument(
        "--access-token",
        help="Supabase access token (falls back to SUPABASE_ACCESS_TOKEN).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Request timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS}).",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Print compact JSON output (single line).",
    )
    return parser


def main() -> int:
    """CLI entrypoint."""
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args()

    try:
        query = load_query_from_args(args)
        project_ref = resolve_project_ref(args.project_ref)
        access_token = resolve_access_token(args.access_token)
        result = execute_query(
            query,
            project_ref=project_ref,
            access_token=access_token,
            timeout_seconds=args.timeout,
        )
    except (ValueError, OSError, SupabaseQueryError, requests.RequestException) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.compact:
        print(json.dumps(result, separators=(",", ":")))
    else:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
