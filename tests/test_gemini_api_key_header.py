import asyncio
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.routers import ai_guardian
from backend.app.services import news
from backend.app.services import gemini
from backend.app.services.gemini import GEMINI_MODEL_PRIORITY, GeminiAPIError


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
    _AsyncClient.calls = []
    monkeypatch.setattr(gemini.httpx, "AsyncClient", _AsyncClient)
    engine = news.NewsEngine.__new__(news.NewsEngine)
    engine.settings = SimpleNamespace(gemini_api_key="AQ.test-key")

    result = asyncio.run(engine._llm_generate_impact("Title", "Description", "IPO", []))

    assert result == "News. Impact: NEUTRAL. Reason: Stable."
    _assert_key_is_header_not_query(_AsyncClient.calls[0])


def test_ai_guardian_falls_through_gemini_model_priority_on_api_errors(monkeypatch):
    class StatusResponse:
        def __init__(self, status_code):
            self.status_code = status_code

        def json(self):
            if self.status_code != 200:
                return {"error": {"message": f"Google error {self.status_code}"}}
            return {
                "candidates": [{
                    "content": {"parts": [{"text": "Live model answer"}]}
                }]
            }

    class FallbackClient:
        calls = []

        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] == 15

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            assert kwargs["timeout"] == 15
            status_codes = [404, 429, 503, 200]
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
    assert attempted_models == list(GEMINI_MODEL_PRIORITY)
    for url, options in FallbackClient.calls:
        _assert_key_is_header_not_query((url, options))


def test_bengali_translation_uses_clean_payload_and_retries_non_bengali_reply(monkeypatch):
    class TranslationResponse:
        status_code = 200

        def __init__(self, text):
            self.text = text

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}

    class TranslationClient:
        calls = []

        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] == 15

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return TranslationResponse(
                "English only" if len(self.calls) == 1 else "বাংলা অনুবাদ"
            )

    TranslationClient.calls = []
    monkeypatch.setattr(gemini.httpx, "AsyncClient", TranslationClient)
    engine = news.NewsEngine.__new__(news.NewsEngine)
    engine.settings = SimpleNamespace(gemini_api_key="AQ.test-key")

    translated = asyncio.run(engine._gemini_translate_async("Market update", "bn"))

    assert translated == "বাংলা অনুবাদ"
    assert len(TranslationClient.calls) == 2
    for _, options in TranslationClient.calls:
        _assert_key_is_header_not_query((_, options))
        assert set(options["json"]) == {"contents"}
        assert options["json"]["contents"][0]["role"] == "user"
        assert "thinkingConfig" not in options["json"]
        assert "systemInstruction" not in options["json"]


def test_gemini_batch_translates_titles_and_summaries_together(monkeypatch):
    class BatchResponse:
        status_code = 200

        def json(self):
            return {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "text": (
                                '{"items":['
                                '{"id":0,"title":"বাংলা শিরোনাম","summary":"আজ বাজারে ইতিবাচক গতি দেখা গেছে।"},'
                                '{"id":1,"title":"বাংলা খবর","summary":"বিনিয়োগকারীরা নতুন তথ্য পর্যালোচনা করেছেন।"}'
                                ']}'
                            )
                        }]
                    }
                }]
            }

    class BatchClient:
        calls = []

        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] == 15

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return BatchResponse()

    BatchClient.calls = []
    monkeypatch.setattr(gemini.httpx, "AsyncClient", BatchClient)
    engine = news.NewsEngine.__new__(news.NewsEngine)
    engine.settings = SimpleNamespace(gemini_api_key="AQ.test-key")

    result = asyncio.run(engine._gemini_translate_batch_async(
        [
            {"title": "Market headline", "summary": "Market summary one."},
            {"title": "IPO headline", "summary": "IPO summary two."},
        ],
        "bn",
    ))

    assert result == [
        {"title": "বাংলা শিরোনাম", "summary": "আজ বাজারে ইতিবাচক গতি দেখা গেছে।"},
        {"title": "বাংলা খবর", "summary": "বিনিয়োগকারীরা নতুন তথ্য পর্যালোচনা করেছেন।"},
    ]
    assert len(BatchClient.calls) == 1
    _, options = BatchClient.calls[0]
    _assert_key_is_header_not_query(BatchClient.calls[0])
    assert set(options["json"]) == {"contents"}
    prompt = options["json"]["contents"][0]["parts"][0]["text"]
    assert "Market headline" in prompt
    assert "Market summary one." in prompt
    assert "IPO headline" in prompt
    assert "IPO summary two." in prompt


def test_gemini_reports_google_status_and_message_without_api_key(monkeypatch):
    class ErrorResponse:
        status_code = 429
        text = '{"error":{"message":"Quota exceeded: AQ.test-key"}}'

        def json(self):
            return {"error": {"message": "Quota exceeded: AQ.test-key"}}

    class ErrorClient:
        calls = []

        def __init__(self, *args, **kwargs):
            assert kwargs["timeout"] == 15

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return ErrorResponse()

    ErrorClient.calls = []
    monkeypatch.setattr(gemini.httpx, "AsyncClient", ErrorClient)

    try:
        asyncio.run(gemini.generate_content_async("AQ.test-key", "prompt"))
    except GeminiAPIError as exc:
        assert exc.status_code == 429
        assert "gemini-flash-lite-latest: 429" in exc.message
        assert "gemini-3-flash-preview: 429" in exc.message
        assert "gemini-3.5-flash: 429" in exc.message
        assert "gemini-3.8-flash: 429" in exc.message
        assert "Last error: Quota exceeded: [REDACTED]" in exc.message
        assert exc.attempts[-1]["status_code"] == 429
    else:
        raise AssertionError("Gemini API failure was not surfaced")

    assert len(ErrorClient.calls) == len(GEMINI_MODEL_PRIORITY)
    for _, options in ErrorClient.calls:
        assert options["headers"]["x-goog-api-key"] == "AQ.test-key"
        assert set(options["json"]) == {"contents"}


def test_gemini_rotates_multiple_keys_before_fallback_models(monkeypatch, caplog):
    class StatusResponse:
        def __init__(self, status_code, message=""):
            self.status_code = status_code
            self.message = message

        def json(self):
            if self.status_code != 200:
                return {"error": {"message": self.message}}
            return {"candidates": [{"content": {"parts": [{"text": "Answer"}]}}]}

    class MultiKeyClient:
        calls = []

        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if len(self.calls) == 1:
                return StatusResponse(400, "Invalid AQ.primary-key and AQ.secondary-key")
            return StatusResponse(200)

    MultiKeyClient.calls = []
    monkeypatch.setattr(gemini.httpx, "AsyncClient", MultiKeyClient)
    reply = asyncio.run(gemini.generate_content_async(
        "AQ.primary-key",
        "prompt",
        api_keys=["AQ.secondary-key"],
    ))

    assert reply == "Answer"
    assert len(MultiKeyClient.calls) == 2
    first_url, first_options = MultiKeyClient.calls[0]
    second_url, second_options = MultiKeyClient.calls[1]
    assert first_url == second_url
    assert first_options["headers"]["x-goog-api-key"] != second_options["headers"]["x-goog-api-key"]
    assert {
        first_options["headers"]["x-goog-api-key"],
        second_options["headers"]["x-goog-api-key"],
    } == {"AQ.primary-key", "AQ.secondary-key"}
    assert "AQ.primary-key" not in caplog.text
    assert "AQ.secondary-key" not in caplog.text


def test_ai_guardian_accepts_user_keys_and_returns_success_after_rotation(monkeypatch):
    class StatusResponse:
        status_code = 200

        def __init__(self, text):
            self.text = text

        def json(self):
            if self.text:
                return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}
            return {"error": {"message": "Quota exceeded"}}

    class UserKeyClient:
        calls = []

        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if len(self.calls) == 1:
                response = StatusResponse("")
                response.status_code = 429
                return response
            return StatusResponse("Guardian response")

    UserKeyClient.calls = []
    monkeypatch.setattr(
        ai_guardian,
        "get_settings",
        lambda: SimpleNamespace(gemini_api_key="", gemini_api_keys=""),
    )
    monkeypatch.setattr(ai_guardian.httpx, "AsyncClient", UserKeyClient)
    app = FastAPI()
    app.include_router(ai_guardian.router)

    with TestClient(app) as client:
        response = client.post(
            "/ai_guardian",
            headers={"X-Gemini-API-Key": "AQ.user-one,AQ.user-two"},
            json={"query": "Explain the market"},
        )

    assert response.status_code == 200
    assert response.json() == {"success": True, "reply": "Guardian response"}
    assert len(UserKeyClient.calls) == 2
    assert UserKeyClient.calls[0][1]["headers"]["x-goog-api-key"] != (
        UserKeyClient.calls[1][1]["headers"]["x-goog-api-key"]
    )
    assert all("key=" not in call[0] for call in UserKeyClient.calls)


def test_settings_accept_comma_and_semicolon_separated_gemini_keys():
    from backend.app.config import Settings
    from backend.app.services.gemini import configured_gemini_api_keys

    settings = Settings(
        _env_file=None,
        gemini_api_key="AQ.primary",
        gemini_api_keys="AQ.secondary; AQ.third, AQ.primary",
    )

    assert configured_gemini_api_keys(settings) == [
        "AQ.primary",
        "AQ.secondary",
        "AQ.third",
    ]


def test_ai_guardian_returns_exact_gemini_http_failure(monkeypatch):
    async def fail_request(*args, **kwargs):
        raise GeminiAPIError(
            429,
            "Quota exceeded",
            "gemini-flash-lite-latest",
            [{"model": "gemini-flash-lite-latest", "status_code": 429, "message": "Quota exceeded"}],
        )

    monkeypatch.setattr(ai_guardian, "get_settings", lambda: SimpleNamespace(gemini_api_key="test-key"))
    monkeypatch.setattr(ai_guardian, "_call_gemini_with_bengali", fail_request)
    app = FastAPI()
    app.include_router(ai_guardian.router)

    with TestClient(app) as client:
        response = client.post("/ai_guardian", json={"query": "Explain the market"})

    assert response.status_code == 429
    assert response.json()["detail"] == "Quota exceeded"
    assert response.json()["attempts"][0]["status_code"] == 429
