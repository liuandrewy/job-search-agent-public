"""Load and validate applicant profile for auto-apply."""

import logging
import os
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class ApplicantProfile:
    first_name: str
    last_name: str
    email: str
    phone: str
    linkedin_url: str
    current_company: str
    resume_path: str

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    def validate(self) -> list[str]:
        """Return list of validation errors (empty = valid)."""
        errors = []
        if not self.first_name:
            errors.append("first_name is required")
        if not self.last_name:
            errors.append("last_name is required")
        if not self.email:
            errors.append("email is required")
        if not self.resume_path:
            errors.append("resume_path is required")
        elif not os.path.isfile(self.resume_path):
            errors.append(f"resume file not found: {self.resume_path}")
        return errors


def load_profile(db) -> Optional[ApplicantProfile]:
    """Load applicant profile from Supabase.

    Args:
        db: SupabaseClient instance

    Returns:
        ApplicantProfile or None if not found
    """
    row = db.get_applicant_profile()
    if not row:
        logger.error("No applicant_profile found. Run scripts/seed_applicant_profile.py first.")
        return None

    profile = ApplicantProfile(
        first_name=row.get('first_name', ''),
        last_name=row.get('last_name', ''),
        email=row.get('email', ''),
        phone=row.get('phone', ''),
        linkedin_url=row.get('linkedin_url', ''),
        current_company=row.get('current_company', ''),
        resume_path=row.get('resume_path', ''),
    )

    errors = profile.validate()
    if errors:
        for err in errors:
            logger.error(f"Profile validation: {err}")
        return None

    return profile
