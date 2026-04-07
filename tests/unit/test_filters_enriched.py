"""Unit tests for enriched field filters (is_remote, department extraction, etc.)."""

import pytest


class TestIsRemoteDetection:
    def test_remote_location_string(self):
        """is_remote should be True for 'Remote' location."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Remote'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['is_remote'] == True

    def test_remote_phrase_in_austin_location_string(self):
        """is_remote should be True for 'Austin, TX (Remote)' location."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Austin, TX (Remote)'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['is_remote'] == True

    def test_anywhere_location_string(self):
        """is_remote should be True for 'Anywhere' location."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Anywhere'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['is_remote'] == True

    def test_distributed_location_string(self):
        """is_remote should be True for 'Distributed' location."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Distributed'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['is_remote'] == True

    def test_non_remote_location(self):
        """is_remote should be False for non-remote location."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Austin, TX'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['is_remote'] == False

    def test_lever_remote_workplace_type(self):
        """Lever is_remote should use workplaceType field."""
        from src.discovery import lever

        job = {
            'text': 'PM',
            'categories': {'location': 'Austin, TX'},
            'workplaceType': 'remote',
            'hostedUrl': 'https://example.com',
        }
        result = lever.transform_lever_job(job, 'test-co')
        assert result['is_remote'] == True

    def test_ashby_explicit_is_remote(self):
        """Ashby should use explicit isRemote flag."""
        from src.discovery import ashby

        job = {
            'title': 'PM',
            'locationName': 'Austin, TX',
            'isRemote': True,
            'id': '123',
        }
        result = ashby.transform_ashby_job(job, 'test-co')
        assert result['is_remote'] == True


class TestDepartmentExtraction:
    def test_greenhouse_department_extraction(self):
        """Greenhouse should extract department from departments array."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Austin'},
            'departments': [{'name': 'Strategy & Operations'}],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['department'] == 'Strategy & Operations'

    def test_greenhouse_empty_departments(self):
        """Greenhouse should handle empty departments array."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Austin'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['department'] == ''

    def test_lever_department_extraction(self):
        """Lever should extract department from categories.team."""
        from src.discovery import lever

        job = {
            'text': 'PM',
            'categories': {'team': 'Business Operations', 'location': 'Austin'},
            'hostedUrl': 'https://example.com',
        }
        result = lever.transform_lever_job(job, 'test-co')
        assert result['department'] == 'Business Operations'

    def test_ashby_department_extraction(self):
        """Ashby should extract department from departmentName."""
        from src.discovery import ashby

        job = {
            'title': 'PM',
            'departmentName': 'Corporate Strategy',
            'id': '123',
        }
        result = ashby.transform_ashby_job(job, 'test-co')
        assert result['department'] == 'Corporate Strategy'


class TestPostedAtExtraction:
    def test_greenhouse_posted_at(self):
        """Greenhouse should extract posted_at from updated_at."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Austin'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
            'updated_at': '2024-01-15T10:30:00Z',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['posted_at'] == '2024-01-15T10:30:00Z'

    def test_lever_posted_at_from_timestamp(self):
        """Lever should convert createdAt milliseconds to ISO format."""
        from src.discovery import lever

        job = {
            'text': 'PM',
            'categories': {},
            'hostedUrl': 'https://example.com',
            'createdAt': 1705312200000,  # 2024-01-15T10:30:00Z
        }
        result = lever.transform_lever_job(job, 'test-co')
        assert result['posted_at'].startswith('2024-01-15')

    def test_ashby_posted_at(self):
        """Ashby should extract posted_at from publishedAt."""
        from src.discovery import ashby

        job = {
            'title': 'PM',
            'id': '123',
            'publishedAt': '2024-01-15T10:30:00Z',
        }
        result = ashby.transform_ashby_job(job, 'test-co')
        assert result['posted_at'] == '2024-01-15T10:30:00Z'


class TestEmploymentTypeExtraction:
    def test_greenhouse_default_full_time(self):
        """Greenhouse should default to Full-time."""
        from src.discovery import greenhouse

        job = {
            'title': 'PM',
            'location': {'name': 'Austin'},
            'departments': [],
            'content': '',
            'absolute_url': 'https://example.com',
        }
        result = greenhouse.transform_greenhouse_job(job, 'test-co')
        assert result['employment_type'] == 'Full-time'

    def test_lever_employment_type_from_commitment(self):
        """Lever should extract employment_type from categories.commitment."""
        from src.discovery import lever

        job = {
            'text': 'PM',
            'categories': {'commitment': 'Part-time'},
            'hostedUrl': 'https://example.com',
        }
        result = lever.transform_lever_job(job, 'test-co')
        assert result['employment_type'] == 'Part-time'

    def test_lever_default_full_time(self):
        """Lever should default to Full-time when commitment missing."""
        from src.discovery import lever

        job = {
            'text': 'PM',
            'categories': {},
            'hostedUrl': 'https://example.com',
        }
        result = lever.transform_lever_job(job, 'test-co')
        assert result['employment_type'] == 'Full-time'

    def test_ashby_employment_type(self):
        """Ashby should extract employmentType."""
        from src.discovery import ashby

        job = {
            'title': 'PM',
            'id': '123',
            'employmentType': 'Contract',
        }
        result = ashby.transform_ashby_job(job, 'test-co')
        assert result['employment_type'] == 'Contract'
