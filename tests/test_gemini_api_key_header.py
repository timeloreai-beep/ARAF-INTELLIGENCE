import asyncio
from types import SimpleNamespace

from backend.app.routers import ai_guardian
from backend.app.services import news
from backend.app.services import gemini
from backend.app.services.gemini import GEMINI_MODEL_PRIORITY


class _Response:
    status_code = 200

    def json(self):
        return {
            "candidates": [{
                "content": {
                    "parts": [{"text": "SUMMARY: News\nIMPACT: NEUTRAL\nREASON: Stable"}]
                }
            }]
        }


class _AsyncClient:
    calls = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Response()


class _SyncClient:
    calls = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Response()


def _assert_key_is_header_not_query(call):
    url, options = call
    assert "key=" not in url
    assert options["headers"]["x-goog-api-key"] == "AQ.test-key"


def test_ai_guardian_sends_gemini_key_in_header(monkeypatch):
    _AsyncClient.calls = []
    monkeypatch.setattr(ai_guardian.httpx, "AsyncClient", _AsyncClient)

    reply = asyncio.run(ai_guardian._call_gemini_with_bengali(
        SimpleNamespace(gemini_api_key="AQ.test-key"),
        "prompt",
        "English",
    ))

    assert reply == "SUMMARY: News\nIMPACT: NEUTRAL\nREASON: Stable"
    _assert_key_is_header_not_query(_AsyncClient.calls[0])


def test_news_translation_sends_gemini_key_in_header(monkeypatch):
    _AsyncClient.calls = []
    monkeypatch.setattr(gemini.httpx, "AsyncClient", _AsyncClient)
    engine = news.NewsEngine.__new__(news.NewsEngine)
    engine.settings = SimpleNamespace(gemini_api_key="AQ.test-key")

    translated = asyncio.run(engine._gemini_translate_async("News", "hi"))

    assert translated == "SUMMARY: News\nIMPACT: NEUTRAL\nREASON: Stable"
    _assert_key_is_header_not_query(_AsyncClient.calls[0])


def test_news_impact_generation_sends_gemini_key_in_header(monkeypatch):
    _SyncClient.calls = []
    monkeypatch.setattr(gemini.httpx, "Client", _SyncClient)
    engine = news.NewsEngine.__new__(news.NewsEngine)
    engine.settings = SimpleNamespace(gemini_api_key="AQ.test-key")

    result = engine._llm_generate_impact("Title", "Description", "IPO", [])

    assert result == "News. Impact: NEUTRAL. Reason: Stable."
    _assert_key_is_header_not_query(_SyncClient.calls[0])


def test_ai_guardian_falls_through_gemini_model_priority_on_api_errors(monkeypatch):
    class StatusResponse:
        def __init__(self, status_code):
            self.status_code = status_code

        def json(self):
            return {
                "candidates": [{
                    "content": {"parts": [{"text": "Live model answer"}]}
                }]
            }

    class FallbackClient:
        calls = []

        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] == 8

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            assert kwargs["timeout"] == 8
            status_codes = [404, 429, 500, 503, 200]
            return StatusResponse(status_codes[len(self.calls) - 1])

    FallbackClient.calls = []
    monkeypatch.setattr(ai_guardian.httpx, "AsyncClient", FallbackClient)

    reply = asyncio.run(ai_guardian._call_gemini_with_bengali(
        SimpleNamespace(gemini_api_key="AQ.test-key"),
        "prompt",
        "English",
    ))

    attempted_models = [
        call[0].split("/models/")[1].split(":generateContent")[0]
        for call in FallbackClient.calls
    ]
    assert reply == "Live model answer"
    assert attempted_models == list(GEMINI_MODEL_PRIORITY[:5])
    for url, options in FallbackClient.calls:
        _assert_key_is_header_not_query((url, options))
