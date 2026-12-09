"""Tests for llm.py _parse_json — pure string-to-dict, no network."""

import json

import pytest

import mtg.llm as llm
from mtg.llm import _parse_json


class TestParseJson:
    def test_valid_json(self):
        result = _parse_json('{"foo": "bar", "num": 42}')
        assert result == {"foo": "bar", "num": 42}

    def test_empty_string_raises(self):
        with pytest.raises(ValueError, match="empty"):
            _parse_json("")

    def test_none_raises(self):
        with pytest.raises(ValueError, match="empty"):
            _parse_json(None)

    def test_strips_markdown_fences(self):
        result = _parse_json('```json\n{"key": "value"}\n```')
        assert result == {"key": "value"}

    def test_strips_markdown_fences_no_language(self):
        result = _parse_json('```\n{"key": "value"}\n```')
        assert result == {"key": "value"}

    def test_fixes_trailing_comma(self):
        result = _parse_json('{"key": "value",}')
        assert result == {"key": "value"}

    def test_fixes_trailing_comma_in_array(self):
        result = _parse_json('["a", "b",]')
        assert result == ["a", "b"]

    def test_missing_commas_between_strings(self):
        result = _parse_json('{"a": "1"\n"b": "2"}')
        assert result == {"a": "1", "b": "2"}

    def test_unescaped_newlines_in_strings(self):
        result = _parse_json('{"text": "line 1\nline 2"}')
        assert result == {"text": "line 1\nline 2"}

    def test_number_newline_quote_inside_string_is_not_comma_corrupted(self):
        # Regression for L-1: string repair must run before comma insertion, or
        # the "5\n\"" sequence gets a comma injected inside the string value.
        result = _parse_json('{"a": "cost 5\n\\"extra\\""}')
        assert result == {"a": 'cost 5\n"extra"'}

    def test_generate_rejects_non_object_json(self, monkeypatch):
        monkeypatch.setattr(llm, "_openai", lambda *args, **kwargs: ["not", "a", "dict"])
        with pytest.raises(ValueError, match="non-object"):
            llm.generate("system", "user", api_key="test-key")

    def test_generate_returns_dict(self, monkeypatch):
        monkeypatch.setattr(llm, "_openai", lambda *args, **kwargs: {"ok": True})
        assert llm.generate("system", "user", api_key="test-key") == {"ok": True}

    def test_redirect_strips_authorization_cross_host(self):
        import urllib.request

        handler = llm._SafeRedirectHandler()
        request = urllib.request.Request(
            "http://api.example/v1/models",
            headers={"Authorization": "Bearer secret"},
        )

        cross = handler.redirect_request(
            request, None, 302, "Found", {}, "http://evil.example/models"
        )
        same = handler.redirect_request(
            request, None, 302, "Found", {}, "http://api.example/other"
        )

        assert cross.get_header("Authorization") is None
        assert same.get_header("Authorization") == "Bearer secret"

    def test_invalid_json_raises(self):
        with pytest.raises(json.JSONDecodeError):
            _parse_json('not json at all')

    def test_realistic_commander_output(self):
        """Simulate a mildly-malformed LLM output for a commander eval."""
        text = (
            '{\n'
            '  "strengths": [\n'
            '    "Token generation is efficient"\n'
            '    "Strong late-game inevitability"\n'
            '  ],\n'
            '  "weaknesses": [\n'
            '    "Vulnerable to board wipes",\n'
            '    "Slow to set up"\n'
            '  ]\n'
            '}'
        )
        result = _parse_json(text)
        assert len(result["strengths"]) == 2
        assert len(result["weaknesses"]) == 2
        assert "Token generation is efficient" in result["strengths"]
        assert "Slow to set up" in result["weaknesses"]


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeOpener:
    def __init__(self, responses):
        self.responses = responses
        self.urls = []

    def open(self, req, timeout=10):
        url = req.full_url
        self.urls.append(url)
        if url not in self.responses:
            raise RuntimeError("404 for " + url)
        return _FakeResponse(self.responses[url])


def test_model_urls_include_v1_for_studio_root():
    urls = llm._model_urls("http://studio:8888")
    assert urls[0] == "http://studio:8888/v1/models"
    assert "http://studio:8888/models" in urls


def test_model_urls_respect_an_existing_v1_suffix():
    urls = llm._model_urls("http://studio:8888/v1/")
    assert urls[0] == "http://studio:8888/v1/models"
    assert "http://studio:8888/v1/api/tags" in urls


def test_models_from_payload_keeps_the_loaded_flag():
    models = llm._models_from_payload({
        "data": [
            {"id": "Qwen3-8B", "loaded": True},
            {"id": "Llama-3.1-8B", "loaded": False},
        ],
    })
    assert models == [
        {"id": "Llama-3.1-8B", "name": "Llama-3.1-8B", "loaded": False},
        {"id": "Qwen3-8B", "name": "Qwen3-8B", "loaded": True},
    ]


def test_fetch_models_tries_v1_when_the_base_is_a_studio_root(monkeypatch):
    opener = _FakeOpener({
        "http://studio:8888/v1/models": {
            "data": [{"id": "Qwen3-8B", "loaded": True}],
        },
    })
    monkeypatch.setattr(llm.urllib.request, "build_opener", lambda *a, **k: opener)
    models = llm.fetch_models("http://studio:8888", "key")
    assert models == [{"id": "Qwen3-8B", "name": "Qwen3-8B", "loaded": True}]
    assert opener.urls[0] == "http://studio:8888/v1/models"


def test_fetch_models_continues_past_an_empty_list(monkeypatch):
    opener = _FakeOpener({
        "http://x/v1/models": {"data": []},
        "http://x/models": {"data": []},
        "http://x/api/tags": {"models": [{"name": "llama3"}]},
    })
    monkeypatch.setattr(llm.urllib.request, "build_opener", lambda *a, **k: opener)
    assert llm.fetch_models("http://x", "") == [{"id": "llama3", "name": "llama3"}]


def test_fetch_models_returns_empty_when_the_endpoint_has_no_models(monkeypatch):
    opener = _FakeOpener({"http://x/v1/models": {"data": []}})
    monkeypatch.setattr(llm.urllib.request, "build_opener", lambda *a, **k: opener)
    assert llm.fetch_models("http://x", "") == []


def test_model_urls_include_studio_catalog_endpoints():
    urls = llm._model_urls("http://studio:8888/v1")
    assert "http://studio:8888/api/models/list" in urls
    assert "http://studio:8888/api/models/local" in urls
    assert "http://studio:8888/api/models/cached-models" in urls


def test_models_from_payload_reads_cached_repo_rows():
    assert llm._models_from_payload({
        "cached": [{"repo_id": "org/model", "size_bytes": 1}],
    }) == [{"id": "org/model", "name": "org/model"}]


def test_fetch_models_marks_v1_models_loaded(monkeypatch):
    opener = _FakeOpener({
        "http://studio:8888/v1/models": {
            "data": [{"id": "loaded-model"}],
        },
    })
    monkeypatch.setattr(llm.urllib.request, "build_opener", lambda *a, **k: opener)
    models = llm.fetch_models("http://studio:8888", "key")
    assert models == [{"id": "loaded-model", "name": "loaded-model", "loaded": True}]


def test_fetch_models_marks_studio_catalog_models_not_loaded(monkeypatch):
    opener = _FakeOpener({
        "http://studio:8888/v1/models": {"data": []},
        "http://studio:8888/api/models/local": {
            "models": [{"id": "downloaded-model"}],
        },
    })
    monkeypatch.setattr(llm.urllib.request, "build_opener", lambda *a, **k: opener)
    models = llm.fetch_models("http://studio:8888", "key")
    assert models == [
        {"id": "downloaded-model", "name": "downloaded-model", "loaded": False},
    ]


def test_normalize_openai_base_url_appends_v1_for_a_root():
    assert llm._normalize_openai_base_url("http://studio:8888") == "http://studio:8888/v1"
    assert llm._normalize_openai_base_url("https://api.openai.com") == "https://api.openai.com/v1"


def test_normalize_openai_base_url_keeps_v1_and_strips_a_full_endpoint():
    assert llm._normalize_openai_base_url("http://studio:8888/v1/") == "http://studio:8888/v1"
    assert (
        llm._normalize_openai_base_url("http://studio:8888/v1/chat/completions")
        == "http://studio:8888/v1"
    )


def test_normalize_openai_base_url_handles_studio_internal_paths():
    assert (
        llm._normalize_openai_base_url("http://studio:8888/api/inference")
        == "http://studio:8888/v1"
    )
    assert (
        llm._normalize_openai_base_url("http://studio:8888/api/inference/v1")
        == "http://studio:8888/v1"
    )
    assert (
        llm._normalize_openai_base_url("http://studio:8888/v1/models")
        == "http://studio:8888/v1"
    )


def test_model_urls_follow_a_studio_internal_base_to_v1_and_catalog():
    urls = llm._model_urls("http://studio:8888/api/inference")
    assert urls[0] == "http://studio:8888/v1/models"
    assert "http://studio:8888/api/models/local" in urls


def test_normalize_openai_base_url_handles_model_and_chat_routes():
    assert (
        llm._normalize_openai_base_url("http://studio:8888/api/models/list")
        == "http://studio:8888/v1"
    )
    assert (
        llm._normalize_openai_base_url("http://studio:8888/api/chat")
        == "http://studio:8888/v1"
    )
    assert (
        llm._normalize_openai_base_url("http://studio:8888/models")
        == "http://studio:8888/v1"
    )


def test_openai_base_candidates_try_origin_v1_after_a_studio_path():
    candidates = llm._openai_base_candidates("http://studio:8888/api/v1")
    assert candidates[0] == "http://studio:8888/api/v1"
    assert candidates[-1] == "http://studio:8888/v1"

    root = llm._openai_base_candidates("http://studio:8888")
    assert root[0] == "http://studio:8888"
    assert root[-1] == "http://studio:8888/v1"
