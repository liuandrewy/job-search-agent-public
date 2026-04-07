"""Tests for clean_llm_json helper that strips markdown fences and extracts JSON."""

import json
import pytest
from src.llm.client import clean_llm_json


class TestCleanLlmJson:
    """Test JSON extraction from various LLM response formats."""

    def test_plain_json_object(self):
        raw = '{"classification": "HIGH_FIT", "reasoning": "Good match"}'
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "HIGH_FIT"

    def test_plain_json_array(self):
        raw = '[{"index": 1, "classification": "HIGH_FIT"}]'
        result = json.loads(clean_llm_json(raw))
        assert len(result) == 1

    def test_markdown_fenced_object(self):
        raw = '```json\n{"classification": "NOT_FIT", "reasoning": "Wrong role"}\n```'
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "NOT_FIT"

    def test_markdown_fenced_array(self):
        raw = '```json\n[\n  {"index": 1, "classification": "HIGH_FIT", "reasoning": "Great"}\n]\n```'
        result = json.loads(clean_llm_json(raw))
        assert len(result) == 1
        assert result[0]["classification"] == "HIGH_FIT"

    def test_fences_without_json_tag(self):
        raw = '```\n{"classification": "LOW_FIT", "reasoning": "Meh"}\n```'
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "LOW_FIT"

    def test_preamble_before_json(self):
        raw = 'Here is the classification:\n{"classification": "MEDIUM_FIT", "reasoning": "Decent"}'
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "MEDIUM_FIT"

    def test_preamble_before_fenced_json(self):
        raw = 'Sure, here is my analysis:\n```json\n{"classification": "HIGH_FIT", "reasoning": "Perfect"}\n```'
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "HIGH_FIT"

    def test_trailing_text_after_json(self):
        raw = '{"classification": "NOT_FIT", "reasoning": "Nope"}\n\nLet me know if you need anything else.'
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "NOT_FIT"

    def test_nested_braces_in_reasoning(self):
        raw = '```json\n{"classification": "HIGH_FIT", "reasoning": "The role involves {strategic planning} and cross-functional work"}\n```'
        result = json.loads(clean_llm_json(raw))
        assert "{strategic planning}" in result["reasoning"]

    def test_whitespace_around_fences(self):
        raw = '  ```json  \n  {"classification": "LOW_FIT", "reasoning": "Stretch"}  \n  ```  '
        result = json.loads(clean_llm_json(raw))
        assert result["classification"] == "LOW_FIT"

    def test_escaped_quotes_in_reasoning(self):
        raw = '```json\n{"classification": "NOT_FIT", "reasoning": "This is a \\"Design Build\\" role"}\n```'
        result = json.loads(clean_llm_json(raw))
        assert '"Design Build"' in result["reasoning"]

    def test_multiline_batch_response(self):
        raw = """```json
[
  {"index": 1, "classification": "HIGH_FIT", "reasoning": "Strategy role at AI company"},
  {"index": 2, "classification": "NOT_FIT", "reasoning": "Engineering role"},
  {"index": 3, "classification": "MEDIUM_FIT", "reasoning": "Adjacent but interesting"}
]
```"""
        result = json.loads(clean_llm_json(raw))
        assert len(result) == 3
        assert result[0]["classification"] == "HIGH_FIT"
        assert result[2]["classification"] == "MEDIUM_FIT"

    def test_empty_string_returns_empty(self):
        assert clean_llm_json("") == ""

    def test_no_json_returns_raw(self):
        raw = "I cannot classify this job."
        assert clean_llm_json(raw) == raw
