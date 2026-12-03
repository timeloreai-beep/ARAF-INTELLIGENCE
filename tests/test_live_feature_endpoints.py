import asyncio
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.dependencies import current_subject
from backend.app.routers import auth, automation, ipo, news, terminal
from backend.app.services.automation import OpportunityHub
from backend.app.services.catalogue import InstrumentCatalogue
from backend.app.services.news import NewsEngine
from backend.app.services.risk import RiskGuardian
from backend.app.services.gemini import GeminiAPIError
from backend.app import security


class _DisabledRedis:
    enabled = False


class _DisabledDatabase:
    enabled = False


def test_crypto_tickers_uses_binance_vision_rest_host(monkeypatch):
    requested_urls = []

    async def fake_get(_client, url, **_kwargs):
        requested_urls.append(url)
        return httpx.Response(
            200,
            json=[{"symbol": "BTCUSDT", "quoteVolume": "1000"}],
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(terminal, "_get", fake_get)
    app = FastAPI()
    app.include_router(terminal.router)
    app.dependency_overrides[current_subject] = lambda: "market-test-user"

    response = TestClient(app).get("/api/market/crypto/tickers")

    assert response.status_code == 200
    assert requested_urls == [
        "https://data-api.binance.vision/api/v3/ticker/24hr"
    ]


def test_market_news_translation_failure_preserves_items_and_google_error():
    class NewsEngine:
        settings = SimpleNamespace(gemini_api_key="test-key")

        async def _gemini_translate_batch_async(self, items, target_lang):
            raise GeminiAPIError(
                429,
                "Quota exceeded",
                "gemini-flash-lite-latest",
                [{"model": "gemini-flash-lite-latest", "status_code": 429, "message": "Quota exceeded"}],
            )

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(news_engine=NewsEngine()))
    )
    payload = news.TranslateRequest(
        items=[{"title": "Headline one"}, {"title": "Headline two"}],
        target_langs=["bn"],
        fields=["title"],
    )

    response = asyncio.run(news.translate_news(payload, request, _subject="translation-user"))

    assert response.success is False
    assert [item["title"] for item in response.items] == ["Headline one", "Headline two"]
    assert response.errors[0]["status_code"] == 429
    assert response.errors[0]["message"] == "Quota exceeded"


def test_market_translation_endpoint_translates_every_item_and_full_summary():
    translated_batches = []

    class NewsEngine:
        settings = SimpleNamespace(gemini_api_key="test-key")

        async def _gemini_translate_batch_async(self, items, target_lang):
            assert target_lang == "bn"
            translated_batches.append(items)
            return [
                {field: f"বাংলা: {text}" for field, text in item.items()}
                for item in items
            ]

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(news_engine=NewsEngine()))
    )
    source_items = [
        {"title": f"Headline {index}", "summary": f"Complete summary for item {index}."}
        for index in range(20)
    ]
    payload = news.TranslateRequest(
        items=source_items,
        target_langs=["bn"],
        fields=["title", "summary"],
    )

    response = asyncio.run(news.translate_news(payload, request, _subject="translation-user"))

    assert response.success is True
    assert len(response.items) == len(source_items)
    assert len(translated_batches) == 3
    assert [len(batch) for batch in translated_batches] == [8, 8, 4]
    assert all("বাংলা:" in item["title_bn"] for item in response.items)
    assert all("বাংলা:" in item["summary_bn"] for item in response.items)


def _rss_response(title: str, url: str, description: str, published: str) -> bytes:
    return (
        "<rss><channel><item>"
        f"<title>{title}</title><link>{url}</link>"
        f"<description>{description}</description><pubDate>{published}</pubDate>"
        "</item></channel></rss>"
    ).encode()


def test_master_password_routes_cover_news_search_and_paper_automation(monkeypatch):
    settings = Settings(
        _env_file=None,
        app_env="development",
        master_password="test-master-password",
        app_secret="test-application-secret",
        jwt_secret="test-jwt-secret",
        gemini_api_key="test-gemini-key",
        news_google_rss_enabled=True,
        live_trading_enabled=False,
    )
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(security, "get_settings", lambda: settings)

    published = format_datetime(datetime.now(timezone.utc), usegmt=True)
    rss_by_host = {
        "www.moneycontrol.com": (
            "Nifty gains as bank shares advance",
            "https://news.test/india",
            "Nifty advanced as banks led the session. Broader market participation improved.",
        ),
        "www.coindesk.com": (
            "Bitcoin market update",
            "https://news.test/crypto",
            "Bitcoin trading activity increased during the session. Market participants tracked spot flows.",
        ),
        "feeds.bbci.co.uk": (
            "Central banks signal an interest rate decision",
            "https://news.test/macro",
            "Officials discussed the inflation outlook. Investors assessed the likely policy impact.",
        ),
        "news.google.com": (
            "Global markets assess inflation and policy outlook",
            "https://news.test/global-macro",
            "New data shifted expectations for central bank policy. Equity and currency markets responded.",
        ),
        "economictimes.indiatimes.com": (
            "Indian shares close higher",
            "https://news.test/et",
            "Indian equities ended higher. Financial and technology shares supported the advance.",
        ),
    }

    async def news_handler(request):
        if request.url.host == "api.coinpaprika.com":
            return httpx.Response(200, json=[], request=request)
        title, url, description = rss_by_host[request.url.host]
        return httpx.Response(
            200,
            content=_rss_response(title, url, description, published),
            request=request,
        )

    news_engine = NewsEngine(
        settings,
        transport=httpx.MockTransport(news_handler),
    )

    async def translate(text, language):
        assert language == "bn"
        return f"বাংলা অনুবাদ: {text}"

    async def translate_batch(items, language):
        return [
            {
                field: await translate(text, language)
                for field, text in item.items()
            }
            for item in items
        ]

    news_engine._gemini_translate_batch_async = translate_batch

    class FakeIpoService:
        async def fetch_ipo_news(self, language):
            assert language == "en"
            return [{
                "title": "Example IPO opens for applications",
                "summary": (
                    "The company opened its public issue today. Investors can apply "
                    "through the published closing date."
                ),
                "description": (
                    "The company opened its public issue today. Investors can apply "
                    "through the published closing date."
                ),
                "link": "https://news.test/ipo",
                "verifiedSource": "Economic Times",
                "newsSource": "Economic Times",
                "pubDate": published,
            }]

    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(automation.router)
    app.include_router(terminal.router)
    app.include_router(news.router)
    app.include_router(ipo.router)
    app.state.redis = _DisabledRedis()
    app.state.database = _DisabledDatabase()
    app.state.risk_guardian = RiskGuardian()
    app.state.opportunity_hub = OpportunityHub()
    app.state.news_engine = news_engine
    app.state.paper_lifecycle_ready = False

    catalogue = InstrumentCatalogue()
    monkeypatch.setattr(catalogue, "start_background_refresh", lambda: None)
    monkeypatch.setattr(terminal, "instrument_catalogue", catalogue)
    monkeypatch.setattr(ipo, "get_ipo_service", lambda _request: FakeIpoService())

    with TestClient(app) as client:
        login = client.post(
            "/auth/master-login",
            json={"password": "test-master-password"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        market_news = client.get("/news", headers=headers)
        translated_market_news = client.post(
            "/news/translate",
            headers=headers,
            json={
                "items": market_news.json()["items"],
                "target_langs": ["bn"],
                "fields": ["title", "summary"],
            },
        )
        ipo_news = client.get("/ipo/news?tl=bn", headers=headers)

        search_results = {
            symbol: client.get(
                f"/api/market/search?q={symbol}&exchange=ALL&page=1&pageSize=20",
                headers=headers,
            )
            for symbol in ("MRF", "SBIN", "SOL")
        }
        crypto_on = client.put(
            "/automation/status",
            headers=headers,
            json={"crypto_enabled": True},
        )
        india_on = client.put(
            "/automation/status",
            headers=headers,
            json={"india_enabled": True},
        )
        automation_status = client.get("/automation/status", headers=headers)

    assert market_news.status_code == 200
    market_items = market_news.json()["items"]
    assert len(market_items) >= 3
    assert {"MACRO", "MARKET"} <= {item["eventCategory"] for item in market_items}
    assert all(item["summary"].count(".") >= 2 for item in market_items)
    translated_items = translated_market_news.json()["items"]
    assert len(translated_items) == len(market_items)
    assert all("বাংলা" in item.get("title_bn", "") for item in translated_items)
    assert all("বাংলা" in item.get("summary_bn", "") for item in translated_items)

    assert ipo_news.status_code == 200
    ipo_item = ipo_news.json()["items"][0]
    assert ipo_item["summary"].count(".") >= 2
    assert "বাংলা" in ipo_item["title_bn"]
    assert "বাংলা" in ipo_item["summary_bn"]

    expected_orders = {"MRF": "MRF", "SBIN": "SBIN", "SOL": "SOLUSDT"}
    for query, response in search_results.items():
        assert response.status_code == 200
        assert response.json()["items"][0]["orderKey"] == expected_orders[query]

    assert crypto_on.status_code == india_on.status_code == 200
    assert crypto_on.json()["automation"]["crypto_enabled"] is True
    assert india_on.json()["automation"]["india_enabled"] is True
    assert automation_status.json()["status"]["crypto_enabled"] is True
    assert automation_status.json()["status"]["india_enabled"] is True
    assert automation_status.json()["automation"]["liveTradingEnabled"] is False
