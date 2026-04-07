"""
Send an email via Resend.

Usage:
    python scripts/send_email.py --to you@gmail.com --subject "Job Insights" --body-file scripts/job_insights_email.html
    python scripts/send_email.py --to you@gmail.com --subject "Test" --body "<p>Hello world</p>"

Requires:
    RESEND_API_KEY in .env (or as environment variable).
    RESEND_FROM in .env — your verified sender (e.g. "you@yourdomain.com" or "onboarding@resend.dev" for testing).

    To get started with Resend:
    1. Sign up at https://resend.com
    2. Add and verify a sending domain (or use onboarding@resend.dev for testing)
    3. Create an API key at https://resend.com/api-keys
"""

import argparse
import os
import sys
from pathlib import Path

import resend
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

resend.api_key = os.getenv("RESEND_API_KEY")
RESEND_FROM = os.getenv("RESEND_FROM", "onboarding@resend.dev")


def send_email(to: str, subject: str, body_html: str):
    if not resend.api_key:
        print("Error: Set RESEND_API_KEY in your .env file.")
        print("Get one at https://resend.com/api-keys")
        sys.exit(1)

    params = {
        "from": RESEND_FROM,
        "to": [to],
        "subject": subject,
        "html": body_html,
    }

    result = resend.Emails.send(params)
    print(f"Email sent to {to} (id: {result['id']})")
    return result


def main():
    parser = argparse.ArgumentParser(description="Send an email via Resend")
    parser.add_argument("--to", required=True, help="Recipient email address")
    parser.add_argument("--subject", required=True, help="Email subject line")
    parser.add_argument("--body", help="Email body (HTML string)")
    parser.add_argument("--body-file", help="Path to an HTML file to use as the body")
    args = parser.parse_args()

    if args.body_file:
        body = Path(args.body_file).read_text(encoding="utf-8")
    elif args.body:
        body = args.body
    else:
        print("Error: Provide either --body or --body-file")
        sys.exit(1)

    send_email(to=args.to, subject=args.subject, body_html=body)


if __name__ == "__main__":
    main()
