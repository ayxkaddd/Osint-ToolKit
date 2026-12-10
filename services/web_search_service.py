"""
OSINT Search Service
Search-engine dorks run through a provider: Google and Yandex through SerpAPI (paid,
needs SERPAPI_KEY), DuckDuckGo through its HTML page (free, no key), asked as username
search asks it: a GET with Chrome's fingerprint (utils.browser_client).
"""

from dataclasses import dataclass
from typing import Any, Optional
from enum import Enum
import asyncio
import httpx
from abc import ABC, abstractmethod
import re
import logging
from urllib.parse import parse_qs, urlencode, urlparse

from bs4 import BeautifulSoup

from utils.browser_client import BrowserClient, RequestError, RequestTimeout
from utils.errors import describe

logger = logging.getLogger(__name__)


class SearchEngine(Enum):
    """Supported search engines"""
    GOOGLE = "google"
    YANDEX = "yandex"
    DUCKDUCKGO = "duckduckgo"


class InputType(Enum):
    """Supported input data types"""
    USERNAME = "username"
    FULL_NAME = "full_name"
    PHONE = "phone"
    EMAIL = "email"
    CUSTOM = "custom"  # For user-provided dorks


@dataclass
class SearchResult:
    """Normalized search result structure"""
    dork: str
    engine: str
    title: str
    url: str
    snippet: str
    position: int
    raw_data: Optional[dict[str, Any]] = None


class DorkGenerator(ABC):
    """Base class for dork generators"""

    @abstractmethod
    def generate(self, value: str, engine: SearchEngine) -> list[str]:
        """Generate search dorks for given value and engine"""
        pass


class UsernameDorkGenerator(DorkGenerator):
    """Generate dorks for username searches"""

    def generate(self, value: str, engine: SearchEngine) -> list[str]:
        username = value.strip()

        if engine == SearchEngine.GOOGLE:
            return [
                f'"{username}"',
                f'"{username}" site:github.com',
                f'"{username}" site:linkedin.com',
                f'"{username}" site:twitter.com OR site:x.com',
                f'"{username}" site:instagram.com',
                f'"{username}" site:facebook.com',
                f'inurl:"{username}" site:reddit.com',
                f'"{username}" (site:pastebin.com OR site:ghostbin.com)',
                f'"{username}" site:stackoverflow.com',
                f'"{username}" site:medium.com',
                f'intitle:"{username}" filetype:pdf',
                f'"{username}" inurl:profile',
                f'"{username}" "contact" OR "about" OR "bio"',
            ]
        elif engine == SearchEngine.DUCKDUCKGO:
            return [
                f'"{username}"',
                f'"{username}" site:github.com',
                f'"{username}" site:linkedin.com',
                f'"{username}" site:twitter.com',
                f'"{username}" site:x.com',
                f'"{username}" site:instagram.com',
                f'"{username}" site:facebook.com',
                f'inurl:"{username}" site:reddit.com',
                f'"{username}" site:pastebin.com',
                f'"{username}" site:stackoverflow.com',
                f'"{username}" site:medium.com',
                f'intitle:"{username}" filetype:pdf',
                f'"{username}" inurl:profile',
            ]
        else:  # Yandex
            return [
                f'"{username}"',
                f'"{username}" site:github.com',
                f'"{username}" site:linkedin.com',
                f'"{username}" site:vk.com',
                f'"{username}" site:ok.ru',
                f'"{username}" site:habr.com',
                f'url:"{username}" site:reddit.com',
                f'"{username}" site:instagram.com',
                f'"{username}" (site:pastebin.com | site:ghostbin.com)',
                f'"{username}" url:profile',
            ]


class FullNameDorkGenerator(DorkGenerator):
    """Generate dorks for full name searches"""

    def generate(self, value: str, engine: SearchEngine) -> list[str]:
        full_name = value.strip()

        if engine == SearchEngine.GOOGLE:
            return [
                f'"{full_name}"',
                f'"{full_name}" site:linkedin.com',
                f'"{full_name}" site:facebook.com',
                f'"{full_name}" (resume OR CV) filetype:pdf',
                f'"{full_name}" intitle:"about" OR intitle:"profile"',
                f'"{full_name}" site:twitter.com OR site:x.com',
                f'"{full_name}" "email" OR "contact"',
                f'"{full_name}" site:*.edu',
                f'"{full_name}" (site:crunchbase.com OR site:bloomberg.com)',
                f'"{full_name}" inurl:directory',
                f'"{full_name}" "phone" OR "mobile" OR "cell"',
                f'"{full_name}" site:github.com',
            ]
        elif engine == SearchEngine.DUCKDUCKGO:
            return [
                f'"{full_name}"',
                f'"{full_name}" site:linkedin.com',
                f'"{full_name}" site:facebook.com',
                f'"{full_name}" resume filetype:pdf',
                f'"{full_name}" CV filetype:pdf',
                f'"{full_name}" site:twitter.com',
                f'"{full_name}" site:x.com',
                f'"{full_name}" email',
                f'"{full_name}" site:edu',
                f'"{full_name}" site:crunchbase.com',
                f'"{full_name}" phone',
                f'"{full_name}" site:github.com',
            ]
        else:  # Yandex
            return [
                f'"{full_name}"',
                f'"{full_name}" site:linkedin.com',
                f'"{full_name}" site:vk.com',
                f'"{full_name}" (резюме | CV) mime:pdf',
                f'"{full_name}" title:"профиль"',
                f'"{full_name}" site:ok.ru',
                f'"{full_name}" "email" | "контакт"',
                f'"{full_name}" site:habr.com',
            ]


class PhoneDorkGenerator(DorkGenerator):
    """Generate dorks for phone number searches"""

    def _normalize_phone(self, phone: str) -> list[str]:
        """Generate different phone number formats"""
        from services.phone_service import PhoneParseError, search_formats
        try:
            formats = search_formats(phone) or []
            if formats:
                return formats[:4]
        except PhoneParseError:
            pass  # not parseable as an international number - fall back to digit patterns
        digits = re.sub(r'\D', '', phone)
        variants = [digits]

        if len(digits) >= 10:
            # Add formatted versions
            if len(digits) == 10:
                variants.append(f"({digits[:3]}) {digits[3:6]}-{digits[6:]}")
                variants.append(f"{digits[:3]}-{digits[3:6]}-{digits[6:]}")
            elif len(digits) == 11:
                variants.append(f"+{digits[0]} ({digits[1:4]}) {digits[4:7]}-{digits[7:]}")
                variants.append(f"+{digits}")

        return list(set(variants))

    def generate(self, value: str, engine: SearchEngine) -> list[str]:
        phone_variants = self._normalize_phone(value)
        dorks = []

        if engine == SearchEngine.GOOGLE:
            for variant in phone_variants:
                dorks.extend([
                    f'"{variant}"',
                    f'"{variant}" site:truecaller.com',
                    f'"{variant}" site:whitepages.com',
                    f'"{variant}" (site:facebook.com OR site:linkedin.com)',
                    f'"{variant}" "contact" OR "owner"',
                ])

            # Add general patterns
            dorks.append(f'{phone_variants[0]} inurl:contact')
            dorks.append(f'{phone_variants[0]} filetype:xlsx OR filetype:csv')

        elif engine == SearchEngine.DUCKDUCKGO:
            for variant in phone_variants:
                dorks.extend([
                    f'"{variant}"',
                    f'"{variant}" site:truecaller.com',
                    f'"{variant}" site:facebook.com',
                ])
            dorks.append(f'"{phone_variants[0]}" filetype:xlsx')
            dorks.append(f'"{phone_variants[0]}" filetype:csv')

        else:  # Yandex
            for variant in phone_variants:
                dorks.extend([
                    f'"{variant}"',
                    f'"{variant}" site:vk.com',
                    f'"{variant}" site:avito.ru',
                    f'"{variant}" "контакт" | "владелец"',
                ])

        return dorks[:15]  # Limit to avoid too many queries


class EmailDorkGenerator(DorkGenerator):
    """Generate dorks for email address searches"""

    def generate(self, value: str, engine: SearchEngine) -> list[str]:
        email = value.strip()
        username = email.split('@')[0] if '@' in email else email
        domain = email.split('@')[1] if '@' in email else ""

        if engine == SearchEngine.GOOGLE:
            dorks = [
                f'"{email}"',
                f'"{email}" site:linkedin.com',
                f'"{email}" site:github.com',
                f'"{email}" (site:pastebin.com OR site:ghostbin.com)',
                f'"{email}" "password" OR "breach"',
                f'"{email}" site:twitter.com OR site:x.com',
                f'"{email}" filetype:pdf',
                f'"{email}" filetype:xlsx OR filetype:csv',
                f'inurl:"{username}"',
            ]

            if domain:
                dorks.extend([
                    f'"{username}" site:{domain}',
                    f'site:{domain} "contact" OR "team" OR "about"',
                ])

            return dorks

        elif engine == SearchEngine.DUCKDUCKGO:
            dorks = [
                f'"{email}"',
                f'"{email}" site:linkedin.com',
                f'"{email}" site:github.com',
                f'"{email}" site:pastebin.com',
                f'"{email}" password',
                f'"{email}" filetype:pdf',
                f'"{email}" filetype:xlsx',
                f'"{email}" filetype:csv',
                f'inurl:"{username}"',
            ]

            if domain:
                dorks.append(f'"{username}" site:{domain}')

            return dorks

        else:  # Yandex
            dorks = [
                f'"{email}"',
                f'"{email}" site:vk.com',
                f'"{email}" site:habr.com',
                f'"{email}" (site:pastebin.com | site:ghostbin.com)',
                f'"{email}" mime:pdf',
            ]

            if domain:
                dorks.append(f'site:{domain} "контакт" | "команда"')

            return dorks


class CustomDorkGenerator(DorkGenerator):
    """Generator for custom user-provided dorks"""

    def generate(self, value: str, engine: SearchEngine) -> list[str]:
        """
        For custom dorks, value is already a dork string.
        Just return it as-is.
        """
        return [value.strip()]


class DorkGeneratorFactory:
    """Factory for creating appropriate dork generators"""

    _generators = {
        InputType.USERNAME: UsernameDorkGenerator(),
        InputType.FULL_NAME: FullNameDorkGenerator(),
        InputType.PHONE: PhoneDorkGenerator(),
        InputType.EMAIL: EmailDorkGenerator(),
        InputType.CUSTOM: CustomDorkGenerator(),
    }

    @classmethod
    def get_generator(cls, input_type: InputType) -> DorkGenerator:
        """Get appropriate dork generator for input type"""
        return cls._generators[input_type]


class SearchError(Exception):
    """A search failed for a reason that can be shown as it is (no key or URL in it)."""


class SerpApiError(SearchError):
    """SerpAPI said why it refused ("Your account has run out of searches"): that text
    has no key in it, unlike httpx's errors, so it can be shown."""

    def __init__(self, response: httpx.Response):
        try:
            reason = response.json().get("error")
        except (ValueError, AttributeError):
            reason = None
        super().__init__(f"SerpAPI: {str(reason)[:200]}" if reason else f"SerpAPI answered HTTP {response.status_code}")


class SearchProvider(ABC):
    """Runs one dork and returns its results as {title, url, snippet, position}."""

    # Seconds to wait between two dorks at the least, whatever the request asks
    min_delay = 0.0

    @abstractmethod
    def client(self) -> Any:
        """The client one engine's dorks share (an async context manager)."""

    @abstractmethod
    async def search(self, dork: str, max_results: int, client: Any) -> list[dict[str, Any]]:
        """Results of one dork; raises SearchError with a reason to show."""


class SerpApiProvider(SearchProvider):
    """Google or Yandex through SerpAPI: one paid search per dork."""

    URL = "https://serpapi.com/search"

    def __init__(self, api_key: str, engine: SearchEngine):
        self.api_key = api_key
        self.engine = engine

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=60)

    async def search(self, dork, max_results, client):
        params = {"api_key": self.api_key, "q": dork, "num": max_results, "engine": self.engine.value}
        response = await client.get(self.URL, params=params)
        if response.status_code != 200:
            logger.error("SerpAPI error %s: %s", response.status_code, response.text)
            raise SerpApiError(response)
        organic = response.json().get("organic_results", [])
        return [{"title": r.get("title", ""), "url": r.get("link", ""), "snippet": r.get("snippet", ""),
                 "position": r.get("position", i)} for i, r in enumerate(organic, 1)]


class DuckDuckGoProvider(SearchProvider):
    """DuckDuckGo's HTML page (the one without JavaScript): free, no key.

    Asked as username search asks it, a GET with Chrome's fingerprint: plain httpx, and a
    POST even with the fingerprint, get its bot check (HTTP 202, an "anomaly" page), which
    it also shows after a few quick searches from one address. So dorks are spaced out
    and go through the proxy pool when it is on."""

    URL = "https://duckduckgo.com/html/"
    RATE_LIMITED = "DuckDuckGo is rate-limiting this address (it asked for a bot check): try again in a few minutes, or turn on proxies in Settings"
    min_delay = 2.0

    def client(self) -> BrowserClient:
        return BrowserClient(timeout=20)

    async def search(self, dork, max_results, client):
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        offset = 0
        while len(results) < max_results:
            query = {"q": dork}
            if offset:
                query.update(s=str(offset), dc=str(offset + 1))  # as the page's "Next" form
            try:
                response = await client.get(f"{self.URL}?{urlencode(query)}")
            except RequestTimeout as e:
                raise SearchError("DuckDuckGo didn't answer in time") from e
            except RequestError as e:
                raise SearchError(f"DuckDuckGo: {e}") from e
            if response.status_code in (202, 403, 429) or "anomaly.js" in response.text:
                raise SearchError(self.RATE_LIMITED)
            if response.status_code != 200:
                raise SearchError(f"DuckDuckGo answered HTTP {response.status_code}")
            page = [r for r in parse_duckduckgo(response.text) if r["url"] not in seen]
            if not page:
                break
            for result in page:
                seen.add(result["url"])
                results.append({**result, "position": len(results) + 1})
            # the next pages start at 10, then every 15
            offset = offset + 15 if offset else 10
            if len(results) < max_results:
                await asyncio.sleep(self.min_delay)
        return results[:max_results]


def _duckduckgo_target(href: str) -> Optional[str]:
    """A result's own URL: DuckDuckGo's /l/?uddg= redirect undone, its ads (y.js) dropped."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.hostname and parsed.hostname.endswith("duckduckgo.com"):
        if parsed.path.startswith("/l/"):
            return parse_qs(parsed.query).get("uddg", [None])[0]
        return None
    return href if parsed.scheme in ("http", "https") else None


def parse_duckduckgo(html: str) -> list[dict[str, Any]]:
    """The results on one page of html.duckduckgo.com, ads left out."""
    results = []
    for link in BeautifulSoup(html, "html.parser").select("a.result__a[href]"):
        box = link.find_parent(class_="result") or link.parent
        if "result--ad" in (box.get("class") or []):
            continue
        url = _duckduckgo_target(link["href"])
        if not url:
            continue
        snippet = box.select_one(".result__snippet")
        results.append({"title": " ".join(link.get_text().split()), "url": url,
                        "snippet": " ".join(snippet.get_text().split()) if snippet else "",
                        "position": len(results) + 1})
    return results


class OSINTSearchService:
    """Main OSINT search service"""

    def __init__(self, serpapi_key: Optional[str] = None):
        self.serpapi_key = serpapi_key
        self.providers: dict[SearchEngine, SearchProvider] = {SearchEngine.DUCKDUCKGO: DuckDuckGoProvider()}
        if serpapi_key:
            for engine in (SearchEngine.GOOGLE, SearchEngine.YANDEX):
                self.providers[engine] = SerpApiProvider(serpapi_key, engine)

    async def _run_engine(self, engine: SearchEngine, dorks: list[str], max_results: int,
                          delay: float) -> list[dict[str, Any]]:
        """{dork, engine, results} or {dork, engine, error} for each dork."""
        provider = self.providers[engine]
        delay = max(delay, provider.min_delay)
        done = []
        async with provider.client() as client:
            for i, dork in enumerate(dorks):
                if i:
                    await asyncio.sleep(delay)  # Rate limiting
                try:
                    found = await provider.search(dork, max_results, client)
                    done.append({"dork": dork, "engine": engine.value, "results": found})
                    logger.info('Search completed for dork: %s...', dork[:50])
                except Exception as e:
                    # httpx's error text has the request URL, with the SerpAPI key in it
                    logger.warning("Search failed for dork '%s'", dork, exc_info=not isinstance(e, SearchError))
                    reason = str(e) if isinstance(e, SearchError) else describe(e)
                    done.append({"dork": dork, "engine": engine.value, "error": reason})
        return done

    async def _run(self, dorks_by_engine: dict[SearchEngine, list[str]], query: dict[str, Any],
                   max_results_per_dork: int, rate_limit_delay: float) -> dict[str, Any]:
        runs, errors = [], []
        for engine, dorks in dorks_by_engine.items():
            if engine not in self.providers:
                # Google and Yandex without a key: say so once, and still run the others
                errors.append({"dork": None, "engine": engine.value,
                               "error": f"{engine.value.capitalize()} needs a SerpAPI key (Settings)"})
                continue
            logger.info('Searching %s dorks on %s', len(dorks), engine.value)
            runs += await self._run_engine(engine, dorks, max_results_per_dork, rate_limit_delay)

        # Deduplicate results by URL
        unique: dict[str, dict[str, Any]] = {}
        for run in runs:
            for r in run.get("results", []):
                if r["url"] and r["url"] not in unique:
                    unique[r["url"]] = {"dork": run["dork"], "engine": run["engine"], **r}

        # Dorks that failed (quota exhausted, bad key, rate limited...) - otherwise the
        # user only sees "0 results" with no reason
        errors += [{"dork": r["dork"], "engine": r["engine"], "error": r["error"]} for r in runs if r.get("error")]
        return {
            "errors": errors,
            "dorks_executed": len(runs),
            "query": query,
            "total_results": len(unique),
            "results": list(unique.values()),
        }

    async def search(
        self,
        value: str,
        input_type: InputType,
        engines: list[SearchEngine],
        max_results_per_dork: int = 10,
        rate_limit_delay: float = 1.0
    ) -> dict[str, Any]:
        """
        Perform OSINT search

        Args:
            value: The input value to search for (or custom dork)
            input_type: Type of input (username, email, etc.)
            engines: List of search engines to use
            max_results_per_dork: Maximum results per dork query
            rate_limit_delay: Delay between requests in seconds

        Returns:
            Dictionary containing all search results and metadata
        """
        generator = DorkGeneratorFactory.get_generator(input_type)
        dorks = {engine: generator.generate(value, engine) for engine in engines}
        query = {"value": value, "type": input_type.value, "engines": [e.value for e in engines]}
        return await self._run(dorks, query, max_results_per_dork, rate_limit_delay)

    async def search_custom_dorks(
        self,
        dorks: list[str],
        engines: list[SearchEngine],
        max_results_per_dork: int = 10,
        rate_limit_delay: float = 1.0
    ) -> dict[str, Any]:
        """
        Perform search with user-provided custom dorks

        Args:
            dorks: List of custom dork queries
            engines: List of search engines to use
            max_results_per_dork: Maximum results per dork query
            rate_limit_delay: Delay between requests in seconds

        Returns:
            Dictionary containing all search results and metadata
        """
        query = {"custom_dorks": dorks, "type": "custom", "engines": [e.value for e in engines]}
        return await self._run({engine: dorks for engine in engines}, query,
                               max_results_per_dork, rate_limit_delay)

    @staticmethod
    def get_available_dorks(
        value: str,
        input_type: InputType,
        engines: list[SearchEngine]
    ) -> dict[str, list[str]]:
        """
        Get available dorks without executing searches (needs no key)

        Args:
            value: The input value
            input_type: Type of input
            engines: List of search engines

        Returns:
            Dictionary mapping engine names to dork lists
        """
        generator = DorkGeneratorFactory.get_generator(input_type)
        return {engine.value: generator.generate(value, engine) for engine in engines}


# Export public API
__all__ = [
    'OSINTSearchService',
    'SearchEngine',
    'InputType',
    'SearchResult',
    'SearchError',
]
