"""Unit tests for src.apply.field_resolver."""

from unittest.mock import patch, MagicMock

import pytest

from src.apply.field_resolver import (
    resolve_unknown_field,
    draft_short_essay,
    _draft_via_skill,
    _load_essay_bank,
)


# ---------------------------------------------------------------------------
# resolve_unknown_field tests
# ---------------------------------------------------------------------------

class TestResolveUnknownField:

    @patch("src.apply.field_resolver.call_llm")
    def test_returns_correct_structure(self, mock_call):
        mock_call.return_value = {
            "answer": "Yes",
            "confidence": "high",
            "reasoning": "US citizen with work authorization",
        }
        result = resolve_unknown_field(
            question_text="Are you authorized to work in the US?",
            field_type="radio",
            options=["Yes", "No"],
            jd_context="Strategy role at tech company",
        )
        assert result["answer"] == "Yes"
        assert result["confidence"] == "high"
        assert "reasoning" in result

    @patch("src.apply.field_resolver.call_llm")
    def test_uses_haiku_model(self, mock_call):
        mock_call.return_value = {"answer": "3", "confidence": "high", "reasoning": "ok"}
        resolve_unknown_field(
            question_text="How many years of experience?",
            field_type="text",
            options=None,
            jd_context="",
        )
        call_kwargs = mock_call.call_args
        # model should be Haiku
        assert "haiku" in (call_kwargs.kwargs.get("model") or call_kwargs[1].get("model", "")).lower()

    @patch("src.apply.field_resolver.call_llm")
    def test_includes_options_in_message(self, mock_call):
        mock_call.return_value = {"answer": "Male", "confidence": "high", "reasoning": "from profile"}
        resolve_unknown_field(
            question_text="Gender",
            field_type="select",
            options=["Male", "Female", "Non-binary", "Prefer not to say"],
            jd_context="",
        )
        user_msg = mock_call.call_args.kwargs.get("user_message") or mock_call.call_args[0][1]
        assert "Male" in user_msg
        assert "Female" in user_msg

    @patch("src.apply.field_resolver.call_llm")
    def test_defaults_added_for_missing_keys(self, mock_call):
        """If LLM returns partial response, defaults should be filled in."""
        mock_call.return_value = {"answer": "42"}  # missing confidence, reasoning
        result = resolve_unknown_field(
            question_text="How old are you?",
            field_type="text",
            options=None,
            jd_context="",
        )
        assert result["answer"] == "42"
        assert result["confidence"] == "low"  # default
        assert result["reasoning"] == ""  # default

    @patch("src.apply.field_resolver.call_llm")
    def test_llm_error_propagates(self, mock_call):
        mock_call.side_effect = ValueError("LLM call failed after 2 attempts")
        with pytest.raises(ValueError, match="LLM call failed"):
            resolve_unknown_field(
                question_text="test",
                field_type="text",
                options=None,
                jd_context="",
            )

    @patch("src.apply.field_resolver.call_llm")
    def test_jd_context_truncated(self, mock_call):
        """Long JD context should be truncated in the message."""
        mock_call.return_value = {"answer": "x", "confidence": "high", "reasoning": "ok"}
        long_jd = "y" * 10_000
        resolve_unknown_field(
            question_text="test",
            field_type="text",
            options=None,
            jd_context=long_jd,
        )
        user_msg = mock_call.call_args.kwargs.get("user_message") or mock_call.call_args[0][1]
        # Should be truncated to 2000 chars of JD context
        assert len(user_msg) < 3000


# ---------------------------------------------------------------------------
# draft_short_essay tests
# ---------------------------------------------------------------------------

class TestDraftShortEssay:
    """Tests for draft_short_essay with use_skill=False (inline fallback)."""

    @patch("src.apply.field_resolver.call_llm")
    def test_returns_correct_structure(self, mock_call):
        mock_call.return_value = {
            "draft": "I am excited about this role because...",
            "source": "original",
            "category": "why_company",
        }
        result = draft_short_essay(
            question_text="Why do you want to work at Acme Corp?",
            company="Acme Corp",
            title="Strategy Manager",
            jd_context="Strategy and operations role...",
            use_skill=False,
        )
        assert result["draft"] == "I am excited about this role because..."
        assert result["source"] == "original"
        assert result["category"] == "why_company"

    @patch("src.apply.field_resolver.call_llm")
    def test_uses_sonnet_model(self, mock_call):
        mock_call.return_value = {"draft": "text", "source": "original", "category": "motivation"}
        draft_short_essay(
            question_text="Tell us about yourself",
            company="Co",
            title="Role",
            jd_context="",
            use_skill=False,
        )
        call_kwargs = mock_call.call_args
        model = call_kwargs.kwargs.get("model") or call_kwargs[1].get("model", "")
        assert "sonnet" in model.lower()

    @patch("src.apply.field_resolver.call_llm")
    def test_essay_bank_match(self, mock_call):
        mock_call.return_value = {
            "draft": "I use AI daily for geo-fencing...",
            "source": "essay_bank",
            "category": "bank_match",
        }
        result = draft_short_essay(
            question_text="How do you use AI in your daily work?",
            company="TechCo",
            title="BizOps Manager",
            jd_context="AI company...",
            essay_bank=[{"name": "essay_ai_usage_daily.md", "content": "I use AI for..."}],
            use_skill=False,
        )
        assert result["source"] == "essay_bank"

    @patch("src.apply.field_resolver.call_llm")
    def test_defaults_added_for_missing_keys(self, mock_call):
        mock_call.return_value = {"draft": "Some answer"}  # missing source, category
        result = draft_short_essay(
            question_text="test",
            company="Co",
            title="Role",
            jd_context="",
            use_skill=False,
        )
        assert result["draft"] == "Some answer"
        assert result["source"] == "original"  # default
        assert result["category"] == "motivation"  # default

    @patch("src.apply.field_resolver.call_llm")
    def test_llm_error_propagates(self, mock_call):
        mock_call.side_effect = ValueError("LLM call failed after 2 attempts")
        with pytest.raises(ValueError, match="LLM call failed"):
            draft_short_essay(
                question_text="test",
                company="Co",
                title="Role",
                jd_context="",
                use_skill=False,
            )

    @patch("src.apply.field_resolver.call_llm")
    def test_custom_essay_bank_passed_to_system(self, mock_call):
        """When essay_bank is provided, it should appear in the system prompt."""
        mock_call.return_value = {"draft": "x", "source": "original", "category": "motivation"}
        draft_short_essay(
            question_text="test",
            company="Co",
            title="Role",
            jd_context="",
            essay_bank=[{"name": "test_essay.md", "content": "MY_CUSTOM_BANK_CONTENT"}],
            use_skill=False,
        )
        system_prompt = mock_call.call_args.kwargs.get("system") or mock_call.call_args[0][0]
        assert "MY_CUSTOM_BANK_CONTENT" in system_prompt


# ---------------------------------------------------------------------------
# draft_short_essay via free-response skill (use_skill=True, default)
# ---------------------------------------------------------------------------


class TestDraftViaSkill:
    """Tests for the free-response skill path (use_skill=True)."""

    @patch("src.apply.field_resolver.call_llm_text")
    def test_skill_path_returns_correct_structure(self, mock_text):
        mock_text.return_value = "I'm drawn to this role because of the supply chain focus."
        result = draft_short_essay(
            question_text="Why this company?",
            company="Flexport",
            title="Strategy Lead",
            jd_context="Logistics company...",
            use_skill=True,
        )
        assert result["draft"] == "I'm drawn to this role because of the supply chain focus."
        assert result["source"] == "free_response_skill"
        assert result["category"] == "unknown"

    @patch("src.apply.field_resolver.call_llm_text")
    def test_skill_path_passes_skill_instructions(self, mock_text):
        mock_text.return_value = "draft text"
        draft_short_essay(
            question_text="Tell us about yourself",
            company="Co",
            title="Role",
            jd_context="context",
            use_skill=True,
        )
        user_msg = mock_text.call_args.kwargs.get("user_message") or mock_text.call_args[0][1]
        assert "free-response/SKILL.md" in user_msg
        assert "Co" in user_msg
        assert "Role" in user_msg

    @patch("src.apply.field_resolver.call_llm_text")
    def test_skill_path_uses_sonnet(self, mock_text):
        mock_text.return_value = "draft"
        draft_short_essay(
            question_text="q", company="C", title="T", jd_context="", use_skill=True,
        )
        model = mock_text.call_args.kwargs.get("model") or mock_text.call_args[0][2]
        assert model == "sonnet"

    @patch("src.apply.field_resolver.call_llm_text")
    @patch("src.apply.field_resolver.call_llm")
    def test_skill_fallback_on_error(self, mock_llm, mock_text):
        """If call_llm_text fails, should fall back to inline prompt."""
        mock_text.side_effect = ValueError("LLM text call failed")
        mock_llm.return_value = {"draft": "fallback", "source": "original", "category": "motivation"}
        result = draft_short_essay(
            question_text="q", company="C", title="T", jd_context="", use_skill=True,
        )
        assert result["draft"] == "fallback"
        assert result["source"] == "original"

    @patch("src.apply.field_resolver.call_llm_text")
    def test_default_is_skill_path(self, mock_text):
        """draft_short_essay defaults to use_skill=True."""
        mock_text.return_value = "skill draft"
        result = draft_short_essay(
            question_text="q", company="C", title="T", jd_context="",
        )
        assert result["source"] == "free_response_skill"
        mock_text.assert_called_once()


# ---------------------------------------------------------------------------
# _load_essay_bank tests
# ---------------------------------------------------------------------------

class TestLoadEssayBank:

    def test_returns_string(self):
        """Should return a non-empty string (essay files exist in this repo)."""
        result = _load_essay_bank()
        assert isinstance(result, str)
        assert len(result) > 0

    def test_contains_essay_file_names(self):
        """Should include at least one known essay file name."""
        result = _load_essay_bank()
        # At least one of the known essay files should appear
        assert "essay_" in result
