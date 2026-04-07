"""Submit job applications via ATS APIs.

Supports Greenhouse and Lever public application endpoints.
"""

import logging
import os
from dataclasses import dataclass
from typing import Dict, Optional

import requests

from .profile import ApplicantProfile

logger = logging.getLogger(__name__)


@dataclass
class SubmitResult:
    success: bool
    confirmation_id: Optional[str] = None
    status_code: int = 0
    error: Optional[str] = None
    response_body: Optional[Dict] = None
    submit_method: str = 'api'


def submit_application(provider: str, token: str, job_id: str,
                       profile: ApplicantProfile,
                       auto_answers: Optional[Dict[str, str]] = None) -> SubmitResult:
    """Submit an application via ATS API.

    Args:
        provider: 'greenhouse' or 'lever'
        token: Board/company token
        job_id: ATS-specific job/posting ID
        profile: Applicant profile with resume path
        auto_answers: Optional dict of field_name -> answer for auto-answerable questions

    Returns:
        SubmitResult with success status and details
    """
    if provider == 'greenhouse':
        return _submit_greenhouse(token, job_id, profile, auto_answers)
    elif provider == 'lever':
        return _submit_lever(token, job_id, profile)
    else:
        return SubmitResult(success=False, error=f'Unsupported provider: {provider}')


def _submit_greenhouse(token: str, job_id: str, profile: ApplicantProfile,
                       auto_answers: Optional[Dict[str, str]] = None) -> SubmitResult:
    """Submit application via Greenhouse Job Board API.

    POST /v1/boards/{token}/jobs/{job_id} (multipart/form-data)
    """
    url = f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}'

    try:
        with open(profile.resume_path, 'rb') as resume_file:
            # Build multipart form data
            files = {
                'resume': (os.path.basename(profile.resume_path), resume_file,
                          'application/pdf'),
            }
            data = {
                'first_name': profile.first_name,
                'last_name': profile.last_name,
                'email': profile.email,
                'phone': profile.phone,
            }

            # Add LinkedIn URL
            if profile.linkedin_url:
                data['urls[LinkedIn]'] = profile.linkedin_url

            # Add auto-answerable question responses
            if auto_answers:
                for field_name, answer in auto_answers.items():
                    if answer:  # skip None/empty
                        data[field_name] = answer

            resp = requests.post(url, data=data, files=files, timeout=30)

        # Handle auth errors gracefully
        if resp.status_code in (401, 403):
            return SubmitResult(
                success=False,
                status_code=resp.status_code,
                error=f'auth_required ({resp.status_code})',
            )

        if resp.status_code == 404:
            return SubmitResult(
                success=False,
                status_code=404,
                error='Job not found (404)',
            )

        # Greenhouse returns 200 on success with candidate data
        body = {}
        try:
            body = resp.json()
        except ValueError:
            pass

        if resp.status_code in (200, 201):
            # Extract confirmation ID if available
            conf_id = str(body.get('id', '')) if body else ''
            return SubmitResult(
                success=True,
                confirmation_id=conf_id or None,
                status_code=resp.status_code,
                response_body=body,
            )

        # 422 = validation error (missing required fields, etc.)
        error_msg = body.get('message') or body.get('error') or resp.text[:200]
        return SubmitResult(
            success=False,
            status_code=resp.status_code,
            error=f'HTTP {resp.status_code}: {error_msg}',
            response_body=body,
        )

    except FileNotFoundError:
        return SubmitResult(success=False, error=f'Resume not found: {profile.resume_path}')
    except requests.Timeout:
        return SubmitResult(success=False, error='Timeout')
    except requests.RequestException as e:
        return SubmitResult(success=False, error=str(e))


def _submit_lever(token: str, posting_id: str,
                  profile: ApplicantProfile) -> SubmitResult:
    """Submit application via Lever Postings API.

    POST /v0/postings/{token}/{posting_id}/apply (multipart/form-data)
    Note: the /apply suffix is required.
    """
    url = f'https://api.lever.co/v0/postings/{token}/{posting_id}/apply'

    try:
        with open(profile.resume_path, 'rb') as resume_file:
            files = {
                'resume': (os.path.basename(profile.resume_path), resume_file,
                          'application/pdf'),
            }
            data = {
                'name': profile.full_name,
                'email': profile.email,
                'phone': profile.phone,
            }

            if profile.linkedin_url:
                data['urls[LinkedIn]'] = profile.linkedin_url
            if profile.current_company:
                data['org'] = profile.current_company

            resp = requests.post(url, data=data, files=files, timeout=30)

        if resp.status_code == 404:
            return SubmitResult(
                success=False,
                status_code=404,
                error='Posting not found (404)',
            )

        body = {}
        try:
            body = resp.json()
        except ValueError:
            pass

        # Lever returns 200 with {ok: true/false}
        if resp.status_code == 200:
            if body.get('ok'):
                app_id = body.get('applicationId', '')
                return SubmitResult(
                    success=True,
                    confirmation_id=app_id or None,
                    status_code=200,
                    response_body=body,
                )
            else:
                error_msg = body.get('error') or 'Lever returned ok=false'
                return SubmitResult(
                    success=False,
                    status_code=200,
                    error=error_msg,
                    response_body=body,
                )

        error_msg = body.get('message') or body.get('error') or resp.text[:200]
        return SubmitResult(
            success=False,
            status_code=resp.status_code,
            error=f'HTTP {resp.status_code}: {error_msg}',
            response_body=body,
        )

    except FileNotFoundError:
        return SubmitResult(success=False, error=f'Resume not found: {profile.resume_path}')
    except requests.Timeout:
        return SubmitResult(success=False, error='Timeout')
    except requests.RequestException as e:
        return SubmitResult(success=False, error=str(e))
