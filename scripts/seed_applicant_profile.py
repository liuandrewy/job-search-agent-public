"""Seed the applicant_profile table for auto-apply.

Usage:
    py scripts/seed_applicant_profile.py --resume path/to/resume.pdf
    py scripts/seed_applicant_profile.py --resume path/to/resume.pdf --email you@example.com
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient


def main():
    parser = argparse.ArgumentParser(description='Seed applicant profile for auto-apply')
    parser.add_argument('--resume', required=True, help='Path to resume PDF file')
    parser.add_argument('--first-name', default='Jane', help='First name')
    parser.add_argument('--last-name', default='Smith', help='Last name')
    parser.add_argument('--email', default=os.getenv('APPLICANT_EMAIL', ''), help='Email address')
    parser.add_argument('--phone', default=os.getenv('APPLICANT_PHONE', ''), help='Phone number')
    parser.add_argument('--linkedin', default='https://linkedin.com/in/yourprofile', help='LinkedIn URL')
    parser.add_argument('--company', default='', help='Current company (leave blank for career break)')
    args = parser.parse_args()

    # Validate resume file
    resume_path = os.path.abspath(args.resume)
    if not os.path.isfile(resume_path):
        print(f"ERROR: Resume file not found: {resume_path}")
        sys.exit(1)

    if not args.email:
        print("ERROR: Email required. Pass --email or set APPLICANT_EMAIL in .env")
        sys.exit(1)

    db = SupabaseClient()

    profile_data = {
        'user_id': 'default',
        'first_name': args.first_name,
        'last_name': args.last_name,
        'email': args.email,
        'phone': args.phone,
        'linkedin_url': args.linkedin,
        'current_company': args.company,
        'resume_path': resume_path,
    }

    # Upsert on user_id
    result = db.client.table('applicant_profile').upsert(
        profile_data, on_conflict='user_id'
    ).execute()

    if result.data:
        print(f"OK  Applicant profile seeded:")
        print(f"    Name:     {args.first_name} {args.last_name}")
        print(f"    Email:    {args.email}")
        print(f"    LinkedIn: {args.linkedin}")
        print(f"    Resume:   {resume_path}")
    else:
        print("ERROR: Failed to seed profile")
        sys.exit(1)


if __name__ == '__main__':
    main()
