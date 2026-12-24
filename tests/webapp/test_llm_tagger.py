import os
from unittest.mock import MagicMock, patch

import pytest

from webapp.llm_tagger import (
    LLMError,
    LLMRequestError,
    LLMResponseError,
    LLMUnavailableError,
    is_available,
    suggest_for,
)


def _mock_anthropic(mock_client):
    """Return a fake anthropic module whose Anthropic() returns mock_client."""
    mod = MagicMock()
    mod.Anthropic.return_value = mock_client
    return mod


def _make_mock_response(tool_input: dict) -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.input = tool_input
    response = MagicMock()
    response.content = [block]
    return response


class TestIsAvailable:
    def test_false_when_package_missing(self):
        with patch.dict("sys.modules", {"anthropic": None}):
            assert is_available() is False

    def test_false_when_key_missing(self):
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        with patch.dict("sys.modules", {"anthropic": MagicMock()}), \
             patch.dict("os.environ", env, clear=True):
            assert is_available() is False

    def test_true_when_available(self):
        with patch.dict("sys.modules", {"anthropic": MagicMock()}), \
             patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            assert is_available() is True


def _ask(names, tags=(), reply=None, response=None):
    """(rows, the arguments the API was called with)"""
    client = MagicMock()
    client.messages.create.return_value = response or _make_mock_response(reply)
    with patch.dict("sys.modules", {"anthropic": _mock_anthropic(client)}), \
         patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
        rows = suggest_for(names, list(tags))
    return rows, client.messages.create.call_args[1]


def _row(name, kind, tag=None, new_name=None):
    return {"name": name, "kind": kind, "tag": tag, "new_name": new_name}


class TestSuggestFor:
    TAGS = [{"name": "guitar", "videos": 5}]

    def test_each_kind_of_answer(self):
        rows, _ = _ask(["riffs", "sourdough", "hd", "misc"], self.TAGS, {
            "assignments": [{"canonical": "Guitar", "members": ["riffs"], "confidence": "high"},
                            {"canonical": "baking", "members": ["Sourdough "], "confidence": "low"}],
            "noise": ["hd"], "unassigned": ["misc"]})
        assert rows == [_row("riffs", "tag", tag="guitar"), _row("sourdough", "new", new_name="baking"),
                        _row("hd", "ignore")]

    def test_one_answer_per_name_and_only_names_it_was_asked(self):
        rows, _ = _ask(["riffs"], self.TAGS, {
            "assignments": [{"canonical": "guitar", "members": ["riffs", "invented"]},
                            {"canonical": "music", "members": ["riffs"]}],
            "noise": ["riffs"], "unassigned": []})
        assert rows == [_row("riffs", "tag", tag="guitar")]

    @pytest.mark.parametrize("reply", [
        {}, {"assignments": None, "noise": None}, {"assignments": "x", "noise": [3]},
        {"assignments": [{"canonical": " ", "members": ["riffs"]}, {"members": ["riffs"]}, "x",
                         {"canonical": "guitar", "members": None}]}])
    def test_malformed_answers_are_skipped(self, reply):
        assert _ask(["riffs"], self.TAGS, reply)[0] == []

    def test_what_is_sent(self):
        _, sent = _ask(["riffs"], self.TAGS, {})
        message = sent["messages"][0]["content"]
        assert "guitar (5 videos)" in message and "riffs" in message
        assert sent["tool_choice"] == {"type": "tool", "name": "categorize_tags"}

    def test_an_answer_cut_short_is_an_error(self):
        """Otherwise every name after the cut would be stored as "the AI had no idea"."""
        response = _make_mock_response({"assignments": [], "noise": []})
        response.stop_reason = "max_tokens"
        with pytest.raises(LLMResponseError):
            _ask(["riffs"], response=response)

    def test_no_tool_call(self):
        block = MagicMock()
        block.type = "text"
        with pytest.raises(LLMResponseError, match="categorize_tags"):
            _ask(["riffs"], response=MagicMock(content=[block]))

    def test_no_key(self):
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        with patch.dict("sys.modules", {"anthropic": MagicMock()}), \
             patch.dict("os.environ", env, clear=True):
            with pytest.raises(LLMUnavailableError, match="ANTHROPIC_API_KEY"):
                suggest_for(["riffs"], [])

    def test_no_package(self):
        with patch.dict("sys.modules", {"anthropic": None}):
            with pytest.raises(LLMUnavailableError, match="anthropic"):
                suggest_for(["riffs"], [])


class TestErrorHierarchy:
    """Routes catch the single base class, so both leaves must subclass it."""

    def test_all_subclass_llm_error(self):
        assert issubclass(LLMUnavailableError, LLMError)
        assert issubclass(LLMResponseError, LLMError)
        assert issubclass(LLMRequestError, LLMError)

    def test_llm_error_is_not_an_oserror(self):
        # The old code raised EnvironmentError, which is an alias of OSError — so
        # `except OSError` anywhere upstream would have swallowed a missing API key.
        assert not issubclass(LLMError, OSError)


class TestApiFailuresBecomeLLMRequestError:
    """Review finding: only three failures were LLMError — package missing, key
    missing, and "didn't call the tool". Everything the Anthropic SDK actually
    raises in production (timeout, rate limit, 429/529, a *wrong* key) subclasses
    its own APIError, so it propagated past the routes' `except LLMError` and became
    a bare 500 page. That is the recurring failure, not the one-time setup ones."""

    def _client_raising(self, exc):
        mock_client = MagicMock()
        mock_client.messages.create.side_effect = exc
        return mock_client

    def test_a_transport_failure_is_an_llm_request_error(self):
        # Stands in for anthropic.APIConnectionError / APITimeoutError / RateLimitError,
        # none of which can be imported here — anthropic is an optional dependency.
        mock_client = self._client_raising(RuntimeError("Connection error."))
        with patch.dict("sys.modules", {"anthropic": _mock_anthropic(mock_client)}), \
             patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with pytest.raises(LLMRequestError, match="Connection error"):
                suggest_for([], [])

    def test_the_original_exception_is_chained_not_discarded(self):
        original = RuntimeError("rate limited")
        mock_client = self._client_raising(original)
        with patch.dict("sys.modules", {"anthropic": _mock_anthropic(mock_client)}), \
             patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with pytest.raises(LLMRequestError) as exc_info:
                suggest_for([], [])
        assert exc_info.value.__cause__ is original

    def test_group_assignments_takes_the_same_path(self):
        from webapp.llm_tagger import suggest_group_assignments

        mock_client = self._client_raising(RuntimeError("boom"))
        with patch.dict("sys.modules", {"anthropic": _mock_anthropic(mock_client)}), \
             patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with pytest.raises(LLMRequestError):
                suggest_group_assignments([], [])

    @pytest.mark.parametrize("assignments", [None, "text", [1, None, {"canonical": 5}, {}]])
    def test_a_malformed_group_answer_assigns_nothing(self, assignments):
        from webapp import llm_tagger
        with patch.object(llm_tagger, "_call_tool", return_value={"assignments": assignments}):
            assert llm_tagger.suggest_group_assignments([{"id": 1, "name": "a", "video_count": 1, "aliases": []}],
                                                        [{"id": 1, "name": "g"}]) == []
