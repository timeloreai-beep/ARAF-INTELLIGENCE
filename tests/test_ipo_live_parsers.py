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
    assert rows[0]["verifiedSource"] == "Economic Times"
