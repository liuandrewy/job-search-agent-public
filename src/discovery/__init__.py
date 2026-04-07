"""Discovery modules for finding jobs from various ATS platforms."""

from .greenhouse import fetch_jobs as fetch_greenhouse_jobs, fetch_jobs_for_companies as fetch_greenhouse_for_companies, discover_greenhouse_jobs
from .lever import fetch_jobs as fetch_lever_jobs, fetch_jobs_for_companies as fetch_lever_for_companies, discover_lever_jobs
from .ashby import fetch_jobs as fetch_ashby_jobs, fetch_jobs_for_companies as fetch_ashby_for_companies
from .workday import fetch_jobs as fetch_workday_jobs, fetch_jobs_for_companies as fetch_workday_for_companies, discover_workday_jobs
from .smartrecruiters import fetch_jobs as fetch_smartrecruiters_jobs, fetch_jobs_for_companies as fetch_smartrecruiters_for_companies
from .chiefofstaff import fetch_jobs as fetch_chiefofstaff_jobs
from .indeed import fetch_indeed_jobs, fetch_indeed_all_queries, scrape_indeed_jobs, scrape_indeed_all_queries
from .workable import fetch_jobs as fetch_workable_jobs, fetch_jobs_for_companies as fetch_workable_for_companies
from .gem import fetch_jobs as fetch_gem_jobs, fetch_jobs_for_companies as fetch_gem_for_companies
from .recruitee import fetch_jobs as fetch_recruitee_jobs, fetch_jobs_for_companies as fetch_recruitee_for_companies
from .pinpoint import fetch_jobs as fetch_pinpoint_jobs, fetch_jobs_for_companies as fetch_pinpoint_for_companies
from .themuse import fetch_jobs as fetch_themuse_jobs
from .hn_hiring import fetch_jobs as fetch_hn_hiring_jobs

__all__ = [
    # Greenhouse
    'fetch_greenhouse_jobs',
    'fetch_greenhouse_for_companies',
    'discover_greenhouse_jobs',
    # Lever
    'fetch_lever_jobs',
    'fetch_lever_for_companies',
    'discover_lever_jobs',
    # Ashby
    'fetch_ashby_jobs',
    'fetch_ashby_for_companies',
    # Workday
    'fetch_workday_jobs',
    'fetch_workday_for_companies',
    'discover_workday_jobs',
    # SmartRecruiters
    'fetch_smartrecruiters_jobs',
    'fetch_smartrecruiters_for_companies',
    # Chief of Staff Network
    'fetch_chiefofstaff_jobs',
    # Indeed
    'fetch_indeed_jobs',
    'fetch_indeed_all_queries',
    'scrape_indeed_jobs',
    'scrape_indeed_all_queries',
    # Workable
    'fetch_workable_jobs',
    'fetch_workable_for_companies',
    # Gem
    'fetch_gem_jobs',
    'fetch_gem_for_companies',
    # Recruitee
    'fetch_recruitee_jobs',
    'fetch_recruitee_for_companies',
    # Pinpoint
    'fetch_pinpoint_jobs',
    'fetch_pinpoint_for_companies',
    # The Muse
    'fetch_themuse_jobs',
    # HN Who is Hiring
    'fetch_hn_hiring_jobs',
]
