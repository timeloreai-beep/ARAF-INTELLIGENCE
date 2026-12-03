import logging
import asyncio
import hashlib
import html
import math
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlsplit
import xml.etree.ElementTree as ET

import httpx
from fastapi import APIRouter, HTTPException, Request, Query

from ..config import get_settings
from ..services.gemini import GeminiAPIError, configured_gemini_api_keys

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ipo", tags=["ipo"])
api_router = APIRouter(prefix="/api", tags=["ipo"])

# Data source endpoints
NSE_IPO_URL = "https://www.nseindia.com/api/ipo-current-issue"
NSE_HOME_URL = "https://www.nseindia.com/"
CHITTORGARH_IPO_URL = "https://www.chittorgarh.com/report/ipo-in-india-list-main-board-sme/82/mainboard/"
INVESTORGAIN_GMP_URL = "https://www.investorgain.com/report/live-ipo-gmp/331/ipo/"
GOOGLE_NEWS_IPO_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus("IPO India")
    + "&hl=en-IN&gl=IN&ceid=IN:en"
)
ECONOMIC_TIMES_IPO_RSS = "https://economictimes.indiatimes.com/markets/ipos/rssfeeds/1468151.cms"
ECONOMIC_TIMES_MARKETS_RSS = "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"
MONEYCONTROL_NEWS_RSS = "https://www.moneycontrol.com/rss/latestnews.xml"
LIVEMINT_MARKETS_RSS = "https://www.livemint.com/rss/markets"

# Source priority for fallback
SOURCE_PRIORITY = [
    ("nse_official", "NSE Official", NSE_IPO_URL),
    ("chittorgarh", "Chittorgarh", CHITTORGARH_IPO_URL),
]

NEWS_SOURCES = [
    ("Google News", GOOGLE_NEWS_IPO_RSS, False),
    ("Economic Times IPO", ECONOMIC_TIMES_IPO_RSS, True),
    ("Economic Times Markets", ECONOMIC_TIMES_MARKETS_RSS, True),
    ("Moneycontrol", MONEYCONTROL_NEWS_RSS, True),
    ("Livemint", LIVEMINT_MARKETS_RSS, True),
]

# Cache TTLs (seconds)
CACHE_TTL_LIVE = 120      # 2 min for live GMP
CACHE_TTL_UPCOMING = 300  # 5 min for upcoming IPOs
CACHE_TTL_SUBSCRIPTION = 300  # 5 min for subscription
CACHE_TTL_NEWS = 300      # 5 min for news

# Request headers
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}

# Enhanced headers for Indian financial sites that require additional headers
NSE_HEADERS = {
    **DEFAULT_HEADERS,
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.nseindia.com/",
    "Origin": "https://www.nseindia.com",
    "X-Requested-With": "XMLHttpRequest",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}

CHITTORGARH_HEADERS = {
    **DEFAULT_HEADERS,
    "Referer": "https://www.chittorgarh.com/",
    "Origin": "https://www.chittorgarh.com",
}

INVESTORGAIN_HEADERS = {
    **DEFAULT_HEADERS,
    "Referer": "https://www.chittorgarh.com/",
}

RSS_HEADERS = {
    **DEFAULT_HEADERS,
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

# Retry config
MAX_RETRIES = 3
RETRY_BASE_DELAY = 1.0


class _MetaDescriptionParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.descriptions: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "meta":
            return
        values = {key.lower(): value for key, value in attrs if value}
        name = (values.get("name") or values.get("property") or "").lower()
        content = values.get("content")
        if name in {"description", "og:description", "twitter:description"} and content:
            cleaned = " ".join(html.unescape(content).split())
            if cleaned and cleaned not in self.descriptions:
                self.descriptions.append(cleaned)


class _HTMLTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._table: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table" and self._table is None:
            self._table = []
            self.tables.append(self._table)
        elif tag == "tr" and self._table is not None:
            self._row = []
            self._table.append(self._row)
        elif tag in {"td", "th"} and self._row is not None:
            self._cell_parts = []

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            text = " ".join(data.split())
            if text:
                self._cell_parts.append(text)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell_parts is not None:
            if self._row is not None:
                self._row.append(" ".join(self._cell_parts).strip())
            self._cell_parts = None
        elif tag == "table":
            self._table = None
            self._row = None


class _LinkHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href:
            text = " ".join(data.split())
            if text:
                self._text.append(text)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href:
            self.links.append((self._href, " ".join(self._text).strip()))
            self._href = None
            self._text = []


def _parse_chittorgarh_ipo_html(payload: str) -> list[dict]:
    parser = _LinkHTMLParser()
    parser.feed(payload)
    rows = []
    seen = set()
    for href, title in parser.links:
        if not re.match(r"^https?://www\.chittorgarh\.com/ipo/[^/]+-ipo/\d+/?$", href, re.I):
            continue
        company = re.sub(r"\s+(?:NSE|BSE)\s+SME\b.*$", "", title, flags=re.I).strip()
        company = re.sub(r"\s+IPO$", "", company, flags=re.I).strip()
        key = company.casefold()
        if not company or key in seen:
            continue
        seen.add(key)
        rows.append({
            "companyName": company,
            "issueType": "mainboard",
            "exchange": "NSE/BSE",
            "source": "Chittorgarh",
        })
    return rows


def _parse_investorgain_gmp_html(payload: str) -> list[dict]:
    parser = _HTMLTableParser()
    parser.feed(payload)
    results = []
    seen = set()
    for table in parser.tables:
        if not table:
            continue
        headers = [re.sub(r"\s+", " ", cell).lower() for cell in table[0]]
        name_index = next((i for i, value in enumerate(headers) if value.startswith("name")), 0)
        gmp_index = next((i for i, value in enumerate(headers) if "gmp" in value), 1)
        open_index = next((i for i, value in enumerate(headers) if value.startswith("open")), None)
        close_index = next((i for i, value in enumerate(headers) if value.startswith("close")), None)
        listing_index = next((i for i, value in enumerate(headers) if "listing" in value), None)
        price_index = next((i for i, value in enumerate(headers) if "price" in value), None)
        for row in table[1:]:
            if max(name_index, gmp_index) >= len(row):
                continue
            company = row[name_index].strip()
            company = re.sub(r"\s+(?:NSE|BSE)\s+SME\b.*$", "", company, flags=re.I).strip()
            company = re.sub(r"\s+IPO(?:\s+[A-Z])?$", "", company, flags=re.I).strip()
            gmp_text = row[gmp_index]
            gmp_match = re.search(r"(?:₹|Rs\.?)\s*(-?\d[\d,]*(?:\.\d+)?)", gmp_text, re.I)
            if not company or not gmp_match:
                continue
            key = company.casefold()
            if key in seen:
                continue
            seen.add(key)
            gmp = float(gmp_match.group(1).replace(",", ""))
            percent_match = re.search(r"\((-?\d+(?:\.\d+)?)%\)", gmp_text)
            def value_at(index: int | None) -> str | None:
                return row[index].strip() or None if index is not None and index < len(row) else None
            results.append({
                "companyName": company,
                "gmp": gmp,
                "gmpPercent": float(percent_match.group(1)) if percent_match else None,
                "gmpVerified": False,
                "gmpSources": ["investorgain"],
                "openDate": value_at(open_index),
                "closeDate": value_at(close_index),
                "listingDate": value_at(listing_index),
                "issuePrice": value_at(price_index),
                "source": "InvestorGain",
            })
    return results


def _parse_rss_items(payload: bytes, source: str, filter_ipo: bool) -> list[dict]:
    root = ET.fromstring(payload)
    items = []
    terms = ("ipo", "public issue", "listing", "allotment", "grey market", "gmp")
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() != "item":
            continue
        fields = {
            child.tag.rsplit("}", 1)[-1].lower(): html.unescape(child.text or "").strip()
            for child in list(element)
        }
        title = fields.get("title", "")
        description = re.sub(
            r"<[^>]*>", " ", fields.get("description") or fields.get("encoded") or fields.get("content:encoded", "")
        )
        description = re.sub(r"\s+", " ", html.unescape(description)).strip()
        if not title or (filter_ipo and not any(term in f"{title} {description}".lower() for term in terms)):
            continue
        link = fields.get("link") or fields.get("guid")
        if not link:
            continue
        items.append({
            "title": title,
            "link": link,
            "description": description,
            "summary": description,
            "pubDate": fields.get("pubdate") or fields.get("published"),
            "verifiedSource": source,
            "newsSource": source,
            "trustTier": "NEWS",
        })
    return items


def _has_multiple_sentences(text: str) -> bool:
    return len(re.findall(r"[.!?](?:\s|$)", text.strip())) >= 2


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


class IPODataService:
    """Centralized IPO data fetching with multi-source fallback and caching."""

    def __init__(self, redis_client=None, *, transport: httpx.AsyncBaseTransport | None = None):
        self.redis = redis_client
        self.transport = transport
        self._session: Optional[httpx.AsyncClient] = None

    async def _get_session(self) -> httpx.AsyncClient:
        if self._session is None or self._session.is_closed:
            self._session = httpx.AsyncClient(
                timeout=httpx.Timeout(20),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                follow_redirects=True,
                transport=self.transport,
            )
        return self._session

    async def close(self):
        if self._session and not self._session.is_closed:
            await self._session.aclose()

    def _cache_key(self, prefix: str, *parts: str) -> str:
        return f"ipo:{prefix}:{':'.join(parts)}"

    async def _get_cached(self, key: str) -> Optional[Any]:
        if not self.redis or not self.redis.enabled:
            return None
        try:
            return await self.redis.get_json(key)
        except Exception:
            return None

    async def _set_cached(self, key: str, value: Any, ttl: int) -> bool:
        if not self.redis or not self.redis.enabled:
            return False
        try:
            return await self.redis.set_json(key, value, ttl_seconds=ttl)
        except Exception:
            return False

    async def _enrich_headline_only_ipo_items(self, items: list[dict]) -> None:
        allowed_hosts = (
            "moneycontrol.com",
            "economictimes.indiatimes.com",
            "livemint.com",
            "chittorgarh.com",
        )
        candidates = []
        for item in items:
            title = str(item.get("title") or "").strip()
            summary = str(item.get("summary") or "").strip()
            normalized_title = re.sub(r"\W+", "", title).casefold()
            normalized_summary = re.sub(r"\W+", "", summary).casefold()
            if not title or (
                normalized_summary != normalized_title
                and _has_multiple_sentences(summary)
            ):
                continue
            host = (urlsplit(str(item.get("link") or "")).hostname or "").lower()
            if any(host == domain or host.endswith(f".{domain}") for domain in allowed_hosts):
                candidates.append(item)

        if candidates[:10]:
            session = await self._get_session()
            semaphore = asyncio.Semaphore(4)

            async def fetch_description(item: dict) -> None:
                async with semaphore:
                    try:
                        response = await session.get(
                            item["link"],
                            headers=DEFAULT_HEADERS,
                            timeout=httpx.Timeout(5),
                            follow_redirects=False,
                        )
                        if response.status_code != 200:
                            return
                        parser = _MetaDescriptionParser()
                        parser.feed(response.text[:500_000])
                        title = str(item.get("title") or "").strip()
                        normalized_title = re.sub(r"\W+", "", title).casefold()
                        descriptions = [
                            text for text in parser.descriptions
                            if re.sub(r"\W+", "", text).casefold() != normalized_title
                        ]
                        existing = str(item.get("summary") or "").strip()
                        additions = [
                            text for text in descriptions
                            if text.casefold() not in existing.casefold()
                        ]
                        summary_parts = [existing] if existing and existing.casefold() != title.casefold() else []
                        summary_parts.extend(additions)
                        summary = " ".join(summary_parts).strip()
                        if summary:
                            if not _has_multiple_sentences(summary):
                                summary = f"{title}. {summary}"
                            item["description"] = summary
                            item["summary"] = summary
                    except (httpx.HTTPError, ValueError, UnicodeError) as exc:
                        logger.warning(
                            "IPO article summary unavailable from %s: %s",
                            item.get("newsSource", "publisher"),
                            type(exc).__name__,
                        )

            await asyncio.gather(*(fetch_description(item) for item in candidates[:10]))

        for item in items:
            title = str(item.get("title") or "").strip()
            summary = str(item.get("summary") or "").strip()
            normalized_title = re.sub(r"\W+", "", title).casefold()
            normalized_summary = re.sub(r"\W+", "", summary).casefold()
            if not summary or normalized_summary == normalized_title:
                source = str(item.get("newsSource") or "Publisher")
                summary = (
                    f"{title}. {source} did not provide a detailed feed summary; "
                    "open the publisher link for the full report."
                )
            elif not _has_multiple_sentences(summary):
                summary = f"{title}. {summary}"
            item["summary"] = summary
            item["description"] = summary

    async def _fetch_with_retry(
        self,
        url: str,
        headers: Optional[Dict] = None,
        params: Optional[Dict] = None,
        max_retries: int = MAX_RETRIES,
    ) -> Optional[httpx.Response]:
        """Fetch URL with exponential backoff retry."""
        session = await self._get_session()
        h = {**DEFAULT_HEADERS, **(headers or {})}

        for attempt in range(MAX_RETRIES):
            try:
                resp = await session.get(url, headers=h, params=params, timeout=20)
                if resp.status_code == 200:
                    return resp
                elif resp.status_code == 429:
                    # Rate limited - wait longer
                    await asyncio.sleep(RETRY_BASE_DELAY * (2 ** attempt) * 2)
                    continue
                elif 500 <= resp.status_code < 600:
                    await asyncio.sleep(RETRY_BASE_DELAY * (2 ** attempt))
                    continue
                else:
                    # Client error - don't retry
                    logger.warning("HTTP %d for %s", resp.status_code, url)
                    return resp
            except httpx.TimeoutException:
                logger.warning("Timeout fetching %s (attempt %d/%d)", url, attempt + 1, MAX_RETRIES)
            except Exception as e:
                logger.warning("Error fetching %s: %s", url, e)

            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(RETRY_BASE_DELAY * (2 ** attempt))

        return None

    # ===== IPO LIST FETCHING =====

    async def fetch_upcoming_ipos(self) -> Tuple[List[Dict], str]:
        """Fetch upcoming IPOs with multi-source fallback."""
        cache_key = self._cache_key("upcoming", "list")
        cached = await self._get_cached(cache_key)
        if cached:
            return cached, "cached"

        # Try sources in priority order
        for source_id, _, _ in SOURCE_PRIORITY:
            try:
                if source_id == "nse_official":
                    data = await self._fetch_nse_ipos()
                else:
                    data = await self._fetch_chittorgarh_ipos()

                if data:
                    await self._set_cached(cache_key, data, CACHE_TTL_UPCOMING)
                    return data, source_id
            except Exception as e:
                logger.warning("Failed to fetch from %s: %s", source_id, e)
                continue

        return [], "unavailable"

    async def _fetch_nse_ipos(self) -> List[Dict]:
        """Fetch IPOs from NSE official API."""
        session = await self._get_session()
        try:
            await session.get(
                NSE_HOME_URL,
                headers={**DEFAULT_HEADERS, "Accept": "text/html,application/xhtml+xml"},
                timeout=20,
            )
        except httpx.HTTPError as exc:
            logger.warning("NSE homepage session bootstrap failed: %s", type(exc).__name__)

        resp = await self._fetch_with_retry(NSE_IPO_URL, headers=NSE_HEADERS)
        if not resp or resp.status_code != 200:
            return []
        try:
            data = resp.json()
        except ValueError:
            logger.warning("NSE IPO endpoint returned invalid JSON")
            return []
        rows = data.get("data", data) if isinstance(data, dict) else data
        return self._normalize_nse_ipos(rows if isinstance(rows, list) else [])

    def _normalize_nse_ipos(self, items: List[Dict]) -> List[Dict]:
        """Normalize NSE IPO format to our standard format."""
        normalized = []
        for item in items:
            if not isinstance(item, dict):
                continue
            segment = str(item.get("segment") or item.get("series") or "").upper()
            shares_bid = _number(item.get("noOfsharesBid", item.get("noOfSharesBid")))
            shares_offered = _number(item.get("noOfSharesOffered"))
            subscription_pct = (
                round(shares_bid / shares_offered * 100, 2)
                if shares_bid is not None and shares_offered and shares_offered > 0
                else None
            )
            normalized.append({
                "companyName": item.get("companyName", item.get("company", "Unknown")),
                "issueType": item.get("issueType", "sme" if "SME" in segment else "mainboard"),
                "issuePrice": item.get("issuePrice", item.get("priceBand", "N/A")),
                "priceBand": item.get("priceBand", "N/A"),
                "lotSize": item.get("lotSize", item.get("marketLot", 0)),
                "openDate": item.get("openDate", item.get("issueOpenDate", item.get("issueStartDate"))),
                "closeDate": item.get("closeDate", item.get("issueCloseDate", item.get("issueEndDate"))),
                "listingDate": item.get("listingDate", item.get("dateOfListing")),
                "subscriptionPercent": subscription_pct,
                "status": item.get("status"),
                "exchange": "NSE",
                "source": "NSE Official",
            })
        return normalized

    async def _fetch_chittorgarh_ipos(self) -> List[Dict]:
        """Parse IPO links from Chittorgarh when the NSE API is unavailable."""
        response = await self._fetch_with_retry(
            CHITTORGARH_IPO_URL,
            headers=CHITTORGARH_HEADERS,
        )
        if not response or response.status_code != 200:
            return []
        return _parse_chittorgarh_ipo_html(response.text)

    # ===== GMP FETCHING WITH MULTI-SOURCE =====

    async def fetch_gmp_data(self) -> Tuple[List[Dict], str]:
        """Fetch live GMP rows and clearly label their single-source status."""
        cache_key = self._cache_key("gmp", "live")
        cached = await self._get_cached(cache_key)
        if cached:
            return cached, "cached"

        try:
            response = await self._fetch_with_retry(
                INVESTORGAIN_GMP_URL,
                headers=INVESTORGAIN_HEADERS,
            )
            data = (
                _parse_investorgain_gmp_html(response.text)
                if response and response.status_code == 200
                else []
            )
        except (httpx.HTTPError, ValueError, UnicodeError) as exc:
            logger.warning("InvestorGain GMP fetch failed: %s", type(exc).__name__)
            data = []
        status = "single_source" if data else "no_data"
        await self._set_cached(cache_key, data, CACHE_TTL_LIVE)
        return data, status

    def _make_gmp_key(self, item: Dict) -> str:
        """Create unique key for GMP deduplication."""
        name = item.get("companyName", item.get("company", item.get("name", "")))
        normalized = re.sub(r"\b(?:limited|ltd|private|pvt|ipo)\b", " ", name.lower())
        normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
        return hashlib.md5(normalized.encode()).hexdigest()[:16]

    # ===== SUBSCRIPTION STATUS =====

    async def fetch_subscription_status(self) -> List[Dict]:
        """Expose subscription ratios included in the live NSE IPO response."""
        cache_key = self._cache_key("subscription", "status")
        cached = await self._get_cached(cache_key)
        if cached:
            return cached

        ipos, _ = await self.fetch_upcoming_ipos()
        subscriptions = [
            {
                "companyName": item["companyName"],
                "subscriptionPercent": item["subscriptionPercent"],
                "status": item.get("status"),
                "source": item.get("source", "NSE Official"),
            }
            for item in ipos
            if item.get("subscriptionPercent") is not None
        ]
        await self._set_cached(cache_key, subscriptions, CACHE_TTL_SUBSCRIPTION)
        return subscriptions

    # ===== IPO NEWS =====

    async def fetch_ipo_news(self, lang: str = "en") -> List[Dict]:
        """Fetch IPO RSS stories with Google News and Economic Times fallbacks."""
        cache_key = self._cache_key("news", lang)
        cached = await self._get_cached(cache_key)
        if cached:
            await self._enrich_headline_only_ipo_items(cached)
            return cached

        responses = await asyncio.gather(
            *(
                self._fetch_with_retry(url, headers=RSS_HEADERS)
                for _, url, _ in NEWS_SOURCES
            ),
            return_exceptions=True,
        )
        items = []
        for (source, _, filter_ipo), response in zip(NEWS_SOURCES, responses):
            if isinstance(response, Exception):
                logger.warning("IPO news fetch failed for %s: %s", source, type(response).__name__)
                continue
            if not response or response.status_code != 200:
                continue
            try:
                items.extend(_parse_rss_items(response.content, source, filter_ipo))
            except ET.ParseError:
                logger.warning("Invalid IPO RSS XML from %s", source)

        # Deduplicate by title similarity
        seen_titles = set()
        unique_items = []
        for item in items:
            title = item.get("title", "").strip().lower()
            if title and title not in seen_titles:
                seen_titles.add(title)
                unique_items.append(item)

        await self._enrich_headline_only_ipo_items(unique_items)
        await self._set_cached(self._cache_key("news", lang), unique_items, CACHE_TTL_NEWS)
        return unique_items

    # ===== FULL AGGREGATION =====

    async def get_full_feed(self) -> Dict:
        """Get complete IPO feed with all data merged."""
        # Fetch all data in parallel
        ipos_task = self.fetch_upcoming_ipos()
        gmp_task = self.fetch_gmp_data()
        subs_task = self.fetch_subscription_status()

        (ipos, ipo_source), (gmp_data, gmp_status), subs = await asyncio.gather(
            ipos_task, gmp_task, subs_task, return_exceptions=True
        )

        if isinstance(ipos, Exception):
            ipos, ipo_source = [], "error"
        if isinstance(gmp_data, Exception):
            gmp_data, gmp_status = [], "error"
        if isinstance(subs, Exception):
            subs = []

        # Build GMP lookup
        gmp_lookup = {}
        for g in gmp_data:
            key = self._make_gmp_key(g)
            gmp_lookup[key] = g

        # Build subscription lookup
        sub_lookup = {}
        for s in subs:
            key = s.get("companyName", "").strip().lower()
            sub_lookup[key] = s

        # Merge all data
        now = datetime.now()
        formatted_items = []

        for item in ipos:
            try:
                name = item.get("companyName", "Unknown")
                key = hashlib.md5(name.lower().strip().encode()).hexdigest()[:16]

                # GMP data
                gmp_item = gmp_lookup.get(key, {})
                gmp_val = gmp_item.get("gmp", item.get("gmp", 0))

                # Subscription data
                sub_key = item.get("companyName", "").strip().lower()
                sub = sub_lookup.get(sub_key, {})
                sub_pct = sub.get("subscriptionPercent", sub.get("subscription", 0)) or 0
                issue_status = str(item.get("status") or "").lower()
                if issue_status == "active":
                    sub_status = "Open"
                elif issue_status in {"closed", "completed", "listed"}:
                    sub_status = "Closed"
                else:
                    sub_status = (
                        "Open" if sub_pct > 0 and sub_pct < 100
                        else "Closed" if sub_pct >= 100 else "Not subscribed"
                    )

                # Format price band
                band = item.get("issuePrice", item.get("priceBand", item.get("priceBand", "N/A")))
                if isinstance(band, (int, float)):
                    band = f"₹{band:,.0f}"

                formatted_items.append({
                    "name": item.get("companyName", "Unknown"),
                    "type": "mainboard" if item.get("issueType", "").lower() in ("public", "mainboard") else "sme",
                    "gmp": gmp_val if gmp_val else 0,
                    "band": band,
                    "sub": item.get("lotSize", item.get("marketLot", 0)),
                    "gmpHistory": item.get("gmpHistory", []),
                    "source": item.get("source", "Aggregated"),
                    "lastUpdatedAt": datetime.now().isoformat(),
                    "status": sub_status,
                    "subscriptionPct": sub_pct,
                    "gmpVerified": gmp_item.get("gmpVerified", False),
                    "gmpSources": gmp_item.get("gmpSources", []),
                    "openDate": item.get("openDate"),
                    "closeDate": item.get("closeDate"),
                    "listingDate": item.get("listingDate"),
                    "exchange": item.get("exchange"),
                })
            except Exception as e:
                logger.warning("Failed to format IPO item: %s", e)

        # Determine overall GMP status
        gmp_verified_count = sum(1 for g in gmp_data if g.get("gmpVerified"))
        if gmp_status == "healthy" and gmp_verified_count > 0:
            gmp_status = "verified"
        elif gmp_status == "healthy":
            gmp_status = "single_source"

        return {
            "success": True,
            "items": formatted_items[:30],
            "gmpFeed": gmp_status,
            "gmpVerifiedCount": gmp_verified_count,
            "gmpTotalCount": len(gmp_data),
            "ipoSource": ipo_source if not isinstance(ipos, Exception) else "error",
            "message": self._get_status_message(gmp_status),
            "lastUpdated": datetime.now().isoformat(),
        }

    def _get_status_message(self, gmp_status: str) -> str:
        messages = {
            "healthy": "Live GMP data available",
            "verified": "Live GMP data available (multi-source verified)",
            "single_source": "GMP data available (single source)",
            "no_data": "No GMP data available",
            "unavailable": "GMP feed temporarily unavailable",
            "error": "GMP feed error",
            "cached": "Using cached GMP data",
        }
        return messages.get(gmp_status, "GMP status unknown")


# ===== API ENDPOINTS =====

# Global service instance
_ipo_service: Optional[IPODataService] = None


def get_ipo_service(request: Request) -> IPODataService:
    global _ipo_service
    if _ipo_service is None:
        _ipo_service = IPODataService(request.app.state.redis)
    return _ipo_service


@router.get("/feed", response_model=dict)
async def ipo_feed(request: Request) -> dict:
    """Fetch complete IPO feed with live GMP, subscription status."""
    service = get_ipo_service(request)
    return await service.get_full_feed()


@api_router.get("/ipo", response_model=dict)
async def api_ipo_feed(request: Request) -> dict:
    return await ipo_feed(request)


@router.get("/gmp", response_model=dict)
async def ipo_gmp(request: Request) -> dict:
    """Get live GMP data only."""
    service = get_ipo_service(request)
    gmp_data, status = await service.fetch_gmp_data()
    return {
        "success": True,
        "items": gmp_data,
        "gmpFeed": status,
        "timestamp": datetime.now().isoformat(),
    }


@router.get("/subscription", response_model=dict)
async def ipo_subscription(request: Request) -> dict:
    """Get subscription status for all IPOs."""
    service = get_ipo_service(request)
    subs = await service.fetch_subscription_status()
    return {
        "success": True,
        "items": subs,
        "timestamp": datetime.now().isoformat(),
    }


@router.get("/news_feed", response_model=dict)
@router.get("/news", response_model=dict)
async def ipo_news_feed(request: Request, tl: str = Query("en")) -> dict:
    """Fetch IPO news feed in specified language."""
    language = tl.strip().lower()
    if language not in {"en", "bn", "hi", "gu", "mr", "ta"}:
        raise HTTPException(status_code=422, detail="Unsupported IPO news language")
    service = get_ipo_service(request)
    items = await service.fetch_ipo_news("en")
    engine = getattr(request.app.state, "news_engine", None)
    translated_count = 0
    translation_errors = []
    if language != "en" and engine and configured_gemini_api_keys(engine.settings):
        semaphore = asyncio.Semaphore(3)
        batch_size = 8

        async def translate_batch(
            start: int,
            source_items: list[dict],
        ) -> tuple[int, list[dict[str, str]] | None]:
            fields = [
                {
                    "title": str(item.get("title") or "").strip(),
                    "summary": str(item.get("summary") or item.get("description") or "").strip(),
                }
                for item in source_items
            ]
            async with semaphore:
                try:
                    translations = await engine._gemini_translate_batch_async(fields, language)
                except GeminiAPIError as exc:
                    error = {
                        "item_index": start,
                        "item_count": len(source_items),
                        "language": language,
                        "status_code": exc.status_code,
                        "message": exc.message,
                        "model": exc.model,
                        "attempts": exc.attempts,
                    }
                    translation_errors.append(error)
                    logger.error("IPO news batch translation failed: %s", error)
                    return start, None
            return start, translations

        batches = await asyncio.gather(*(
            translate_batch(start, items[start:start + batch_size])
            for start in range(0, len(items), batch_size)
        ))
        for start, translations in batches:
            if translations is None:
                continue
            for offset, translation in enumerate(translations):
                item = items[start + offset]
                for field, translated in translation.items():
                    if not translated:
                        continue
                    item[f"{field}_{language}"] = translated
                    translated_count += 1
                    if field == "summary":
                        item[f"description_{language}"] = translated
    elif language != "en":
        translation_errors.append({
            "status_code": 503,
            "message": "Gemini API key not configured",
        })
    return {
        "success": True,
        "items": items,
        "serverTranslated": language == "en" or translated_count > 0,
        "translationErrors": translation_errors,
        "timestamp": datetime.now().isoformat(),
    }


@router.get("/health", response_model=dict)
async def ipo_health(request: Request) -> dict:
    """Health check for IPO data sources."""
    service = get_ipo_service(request)
    results = {}

    # Check each source
    checks = [
        ("nse", NSE_IPO_URL),
        ("chittorgarh_fallback", CHITTORGARH_IPO_URL),
        ("investorgain_gmp", INVESTORGAIN_GMP_URL),
        ("google_news_rss", GOOGLE_NEWS_IPO_RSS),
        ("economic_times_ipo_rss", ECONOMIC_TIMES_IPO_RSS),
        ("economic_times_rss", ECONOMIC_TIMES_MARKETS_RSS),
    ]

    for name, url in checks:
        try:
            session = await service._get_session()
            is_nse = name == "nse"
            headers = NSE_HEADERS if is_nse else (
                INVESTORGAIN_HEADERS
                if name == "investorgain_gmp"
                else CHITTORGARH_HEADERS
                if name == "chittorgarh_fallback"
                else RSS_HEADERS
            )
            if is_nse:
                await session.get(
                    NSE_HOME_URL,
                    headers={**DEFAULT_HEADERS, "Accept": "text/html,application/xhtml+xml"},
                    timeout=10,
                )
            resp = await session.get(url, headers=headers, timeout=10)
            valid = resp.status_code == 200
            if is_nse and valid:
                try:
                    body = resp.json()
                    valid = isinstance(body, list) or isinstance(body, dict) and isinstance(body.get("data"), list)
                except ValueError:
                    valid = False
            elif name.endswith("_rss") and valid:
                try:
                    ET.fromstring(resp.content)
                except ET.ParseError:
                    valid = False
            results[name] = {
                "status": "ok" if valid else "degraded",
                "code": resp.status_code,
            }
        except Exception as e:
            results[name] = {"status": "down", "error": str(e)}

    all_ok = all(r.get("status") == "ok" for r in results.values())
    return {
        "success": True,
        "status": "healthy" if all_ok else "degraded",
        "sources": results,
        "timestamp": datetime.now().isoformat(),
    }