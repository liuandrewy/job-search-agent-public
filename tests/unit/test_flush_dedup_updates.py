"""Unit tests for _flush_dedup_updates helper."""

import pytest
from unittest.mock import MagicMock, patch, call
from src.storage.supabase_client import SupabaseClient


@pytest.fixture
def client():
    """Create a SupabaseClient with a mocked Supabase client."""
    with patch('src.storage.supabase_client.create_client'):
        with patch('src.storage.supabase_client.SUPABASE_URL', 'https://test.supabase.co'):
            with patch('src.storage.supabase_client.SUPABASE_SERVICE_KEY', 'test-key'):
                sc = SupabaseClient()
                sc.client = MagicMock()
                return sc


class TestFlushDedupUpdates:
    """Test the _flush_dedup_updates helper."""

    def test_empty_updates_noop(self, client):
        """Empty list should not call update."""
        client._flush_dedup_updates([])
        client.client.table.assert_not_called()

    def test_single_update(self, client):
        """Single update should call update().eq() once."""
        eq_mock = MagicMock()
        update_mock = MagicMock()
        update_mock.eq.return_value = eq_mock

        table_mock = MagicMock()
        table_mock.update.return_value = update_mock
        client.client.table.return_value = table_mock

        updates = [{'id': 'job-1', 'duplicate_of': 'job-2'}]
        client._flush_dedup_updates(updates)

        table_mock.update.assert_called_once_with({'duplicate_of': 'job-2'})
        update_mock.eq.assert_called_once_with('id', 'job-1')

    def test_multiple_updates(self, client):
        """Multiple updates should each call update().eq()."""
        eq_mock = MagicMock()
        update_mock = MagicMock()
        update_mock.eq.return_value = eq_mock

        table_mock = MagicMock()
        table_mock.update.return_value = update_mock
        client.client.table.return_value = table_mock

        updates = [
            {'id': 'job-1', 'duplicate_of': 'job-primary'},
            {'id': 'job-2', 'duplicate_of': 'job-primary'},
            {'id': 'job-3', 'is_hidden': True},
        ]
        client._flush_dedup_updates(updates)
        assert table_mock.update.call_count == 3

    def test_error_on_single_update_continues(self, client):
        """When one update fails, remaining updates should still proceed."""
        call_count = [0]

        def update_side_effect(payload):
            call_count[0] += 1
            eq_mock = MagicMock()
            if call_count[0] == 1:
                eq_mock.execute.side_effect = Exception("update failed")
            update_result = MagicMock()
            update_result.eq.return_value = eq_mock
            return update_result

        table_mock = MagicMock()
        table_mock.update.side_effect = update_side_effect
        client.client.table.return_value = table_mock

        updates = [
            {'id': 'job-1', 'duplicate_of': 'primary'},
            {'id': 'job-2', 'duplicate_of': 'primary'},
        ]
        client._flush_dedup_updates(updates)

        # Should have attempted both updates even though first failed
        assert table_mock.update.call_count == 2

    def test_does_not_mutate_input_dicts(self, client):
        """Should not mutate the original update dicts."""
        eq_mock = MagicMock()
        update_mock = MagicMock()
        update_mock.eq.return_value = eq_mock

        table_mock = MagicMock()
        table_mock.update.return_value = update_mock
        client.client.table.return_value = table_mock

        updates = [
            {'id': 'job-1', 'duplicate_of': 'primary'},
            {'id': 'job-2', 'duplicate_of': 'primary'},
        ]
        original_dicts = [dict(u) for u in updates]

        client._flush_dedup_updates(updates)

        for i, u in enumerate(updates):
            assert 'id' in u, f"updates[{i}] was mutated — 'id' key removed"
            assert u == original_dicts[i]

    def test_passes_correct_payload(self, client):
        """Should pass fields without 'id' to update(), and use 'id' in eq()."""
        eq_mock = MagicMock()
        update_mock = MagicMock()
        update_mock.eq.return_value = eq_mock

        table_mock = MagicMock()
        table_mock.update.return_value = update_mock
        client.client.table.return_value = table_mock

        updates = [{'id': 'job-1', 'duplicate_of': 'primary', 'is_hidden': True}]
        client._flush_dedup_updates(updates)

        table_mock.update.assert_called_once_with({'duplicate_of': 'primary', 'is_hidden': True})
        update_mock.eq.assert_called_once_with('id', 'job-1')
