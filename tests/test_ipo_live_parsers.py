import asyncio
from types import SimpleNamespace
from email.utils import format_datetime
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

from backend.app.routers import ipo
from backend.app.routers.ipo import (
    IPODataService,
    _parse_chittorgarh_ipo_html,
    _parse_investorgain_gmp_html,
    _parse_rss_items,
)


def test_nse_issue_rows_use_current_endpoint_fields():
    service = IPODataService()
    rows = service._normalize_nse_ipos([
        {
            "companyName": "Example Industries Limited",
            "issuePrice": "Rs.99",
            "issueStartDate": "27-Nov-2026",
            "issueEndDate": "01-Dec-2026",
            "segment": "SME",
            "noOfsharesBid": "3697200",
            "noOfSharesOffered": "3600000",
        }
    ])

    assert rows == [{
        "companyName": "Example Industries Limited",
        "issueType": "sme",
        "issuePrice": "Rs.99",
        "priceBand": "N/A",
        "lotSize": 0,
        "openDate": "27-Nov-2026",
        "closeDate": "01-Dec-2026",
        "listingDate": None,
        "subscriptionPercent": 102.7,
        "status": None,
        "exchange": "NSE",
        "source": "NSE Official",
    }]


def test_investorgain_gmp_html_extracts_numeric_rows_and_ignores_dash_values():
    payload = """
    <table><tr><th>Name</th><th>GMP</th><th>Price (₹)</th><th>Open</th>
    <th>Close</th><th>Listing</th></tr>
    <tr><td>Example Tech IPO U</td><td>₹ 45 (9.51%) 45 ↓ / 45 ↑</td>
    <td>473</td><td>4-Dec</td><td>8-Dec</td><td>11-Dec</td></tr>
    <tr><td>Future IPO U</td><td>₹ -- (-%)</td><td>-</td>
    <td>9-Dec</td><td>10-Dec</td><td>15-Dec</td></tr></table>
    """

    assert _parse_investorgain_gmp_html(payload) == [{
        "companyName": "Example Tech",
        "gmp": 45.0,
        "gmpPercent": 9.51,
        "gmpVerified": False,
        "gmpSources": ["investorgain"],
        "openDate": "4-Dec",
        "closeDate": "8-Dec",
        "listingDate": "11-Dec",
        "issuePrice": "473",
        "source": "InvestorGain",
    }]


def test_chittorgarh_fallback_extracts_ipo_links():
    payload = """
    <a href="https://www.chittorgarh.com/ipo/example-industries-ipo/123/">
    Example Industries IPO</a>
    <a href="/ipo/ipo_dashboard.asp">IPO Dashboard</a>
    """

    assert _parse_chittorgarh_ipo_html(payload) == [{
        "companyName": "Example Industries",
        "issueType": "mainboard",
        "exchange": "NSE/BSE",
        "source": "Chittorgarh",
    }]


def test_ipo_rss_parser_filters_unrelated_economic_times_stories():
    payload = b"""<?xml version="1.0"?>
    <rss><channel>
      <item><title>India IPO allotment opens today</title>
        <link>https://example.com/ipo</link>
        <description>Investors check the allotment status.</description>
        <pubDate>Tue, 01 Dec 2026 08:00:00 GMT</pubDate>
      </item>
      <item><title>Market closes higher</title>
        <link>https://example.com/market</link>
      </item>
    </channel></rss>"""

    rows = _parse_rss_items(payload, "Economic Times", filter_ipo=True)

    assert len(rows) == 1
    assert rows[0]["title"] == "India IPO allotment opens today"
    assert rows[0]["summary"] == "Investors check the allotment status."
    assert rows[0]["verifiedSource"] == "Economic Times"


def test_ipo_news_route_translates_title_and_full_summary(monkeypatch):
    class FakeIpoService:
        async def fetch_ipo_news(self, lang):
            assert lang == "en"
            return [{
                "title": "India IPO opens",
                "description": "Investors can apply for shares through Friday.",
                "summary": "Investors can apply for shares through Friday.",
                "link": "https://example.com/ipo",
            }]

    class FakeNewsEngine:
        settings = SimpleNamespace(gemini_api_key="test-key")

        async def _gemini_translate_batch_async(self, items, target_lang):
            assert target_lang == "bn"
            return [
                {field: f"বাংলা: {text}" for field, text in item.items()}
                for item in items
            ]

    app = FastAPI()
    app.include_router(ipo.router)
    app.state.news_engine = FakeNewsEngine()
    monkeypatch.setattr(ipo, "get_ipo_service", lambda request: FakeIpoService())

    response = TestClient(app).get("/ipo/news?tl=bn")

    assert response.status_code == 200
    result = response.json()
    assert result["serverTranslated"] is True
    assert result["items"][0]["title_bn"] == "বাংলা: India IPO opens"
    assert result["items"][0]["summary_bn"] == (
        "বাংলা: Investors can apply for shares through Friday."
    )
    assert result["items"][0]["description_bn"] == result["items"][0]["summary_bn"]


def test_ipo_news_translation_failure_keeps_original_items_visible(monkeypatch):
    from backend.app.services.gemini import GeminiAPIError

    class FakeIpoService:
        async def fetch_ipo_news(self, lang):
            return [
                {"title": "IPO headline one", "summary": "First summary."},
                {"title": "IPO headline two", "summary": "Second summary."},
            ]

    class FakeNewsEngine:
        settings = SimpleNamespace(gemini_api_key="test-key")

        async def _gemini_translate_batch_async(self, items, target_lang):
            raise GeminiAPIError(
                429,
                "Quota exceeded",
                "gemini-flash-lite-latest",
                [{"model": "gemini-flash-lite-latest", "status_code": 429, "message": "Quota exceeded"}],
            )

    app = FastAPI()
    app.include_router(ipo.router)
    app.state.news_engine = FakeNewsEngine()
    monkeypatch.setattr(ipo, "get_ipo_service", lambda request: FakeIpoService())

    response = TestClient(app).get("/ipo/news?tl=bn")

    assert response.status_code == 200
    result = response.json()
    assert result["serverTranslated"] is False
    assert [item["title"] for item in result["items"]] == [
        "IPO headline one",
        "IPO headline two",
    ]
    assert result["translationErrors"][0]["status_code"] == 429
    assert result["translationErrors"][0]["message"] == "Quota exceeded"


def test_ipo_news_translation_covers_all_items_beyond_first_batch(monkeypatch):
    batches = []

    class FakeIpoService:
        async def fetch_ipo_news(self, lang):
            return [
                {"title": f"IPO headline {index}", "summary": f"Full IPO summary {index}."}
                for index in range(20)
            ]

    class FakeNewsEngine:
        settings = SimpleNamespace(gemini_api_key="test-key")

        async def _gemini_translate_batch_async(self, items, target_lang):
            assert target_lang == "bn"
            batches.append(items)
            return [
                {field: f"বাংলা: {text}" for field, text in item.items()}
                for item in items
            ]

    app = FastAPI()
    app.include_router(ipo.router)
    app.state.news_engine = FakeNewsEngine()
    monkeypatch.setattr(ipo, "get_ipo_service", lambda request: FakeIpoService())

    response = TestClient(app).get("/ipo/news?tl=bn")

    assert response.status_code == 200
    result = response.json()
    assert result["serverTranslated"] is True
    assert len(result["items"]) == 20
    assert len(batches) == 3
    assert [len(batch) for batch in batches] == [8, 8, 4]
    assert all("বাংলা:" in item["title_bn"] for item in result["items"])
    assert all("বাংলা:" in item["summary_bn"] for item in result["items"])


def test_ipo_news_enriches_short_rss_summary_from_publisher_metadata(monkeypatch):
    published = format_datetime(datetime.now(timezone.utc), usegmt=True)
    rss = (
        "<rss><channel><item><title>Example IPO opens today</title>"
        "<link>https://www.moneycontrol.com/news/ipo/example</link>"
        "<description>Investors can apply for shares through Friday.</description>"
        f"<pubDate>{published}</pubDate></item></channel></rss>"
    ).encode()

    async def handler(request):
        if request.url.path == "/rss":
            return httpx.Response(200, content=rss, request=request)
        return httpx.Response(
            200,
            text=(
                '<html><head><meta name="description" content="The issuer disclosed '
                'the price band and investor application details."></head></html>'
            ),
            request=request,
        )

    async def run():
        service = IPODataService(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(
            ipo,
            "NEWS_SOURCES",
            [("Moneycontrol", "https://www.moneycontrol.com/rss", True)],
        )
        try:
            return await service.fetch_ipo_news()
        finally:
            await service.close()

    items = asyncio.run(run())
    assert len(items) == 1
    summary = items[0]["summary"]
    assert "Investors can apply for shares through Friday." in summary
    assert "The issuer disclosed the price band" in summary
    assert summary.count(".") >= 2
