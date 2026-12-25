"""What a website says about who runs it, read from its own pages.

A domain's homepage and the pages it links to that hold contacts (contact, about, imprint,
legal, privacy, terms, support, and checkout / pricing / donate pages for how it is paid),
also found through its sitemap: at most ``MAX_PAGES``. From them:

- emails (also behind "mailto:", Cloudflare's email protection and "name [at] site [dot] com"),
  phones ("tel:" links, international numbers in the text, WhatsApp links);
- the accounts it links to: social networks (``SOCIAL``, and any profile link username
  search knows), Telegram;
- the company: its name, address, VAT and register numbers (schema.org data, an imprint);
- how it is paid: payment links (services/payment_links.py reads the quiet ones), a Stripe
  key (the account it belongs to and, from Stripe, the business name and country),
  crypto addresses, PayPal.me;
- IDs that tie sites to one owner (``site_id``): the Stripe account, Google Analytics, Tag
  Manager, AdSense, a Meta pixel, Yandex Metrica. These are also read in the site's own
  scripts (up to ``MAX_SCRIPTS``), where keys are usually kept.

Then the accounts it links to are read as username search reads a found profile
(``read_account``: socid_extractor, then the page's own profile data), for the name,
picture, bio and the identifiers on them.

``read_page`` is the reading (no network); ``crawl`` fetches the pages; ``lookup`` is the
whole lookup, as saved: the site, the accounts, the Stripe accounts and the merchants.
"""
import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import phonenumbers
from bs4 import BeautifulSoup

from services.entities import (EMAIL_RE, NOISE_DOMAINS, PAYMENT_LINK_RE, PHONE_TEXT_RE, extract_entities,
                               norm_email, norm_payment_link, norm_site_id)
from services.username_clues import SiteLinks
from utils.browser_client import BrowserClient, RequestError

MAX_PAGES = 12
MAX_SCRIPTS = 12
MAX_PROFILES = 12          # linked accounts whose pages are read
MAX_SITEMAP_URLS = 2000

# Pages worth reading, best first: where contacts are, then where money is taken
PAGE_WORDS = [
    r"contact|kontakt|контакт|contatt|contacto|impressum|imprint|mentions[-_]?legales|legal[-_]?notice|aviso[-_]?legal",
    r"about|ueber[-_]?uns|uber[-_]?uns|o[-_]?nas|о[-_]?нас|про[-_]?нас|qui[-_]?sommes|chi[-_]?siamo|quienes|team\b|imprint",
    r"support|help\b|faq|customer[-_]?service",
    r"purchase|pricing|plans?\b|checkout|donat|payment|pay\b|billing|order\b|cart\b|shop\b|store\b|buy\b",
    r"privacy|terms|tos\b|conditions|agb\b|datenschutz|legal",
]
# a word at the start of a word ("team", not "steam")
PAGE_WORD_RES = [re.compile(rf"(?<![^\W_])(?:{words})", re.I) for words in PAGE_WORDS]
MAX_PAGE_DEPTH = 2          # /contact, /en/about: contact pages are near the top, articles deeper
# folders of articles: a post about privacy is not the privacy page
ARTICLE_DIRS = {"blog", "blogs", "news", "article", "articles", "post", "posts", "guide", "guides", "docs", "doc",
                "wiki", "tag", "tags", "category", "categories", "topics", "stories", "press", "insights", "learn",
                "academy", "resources", "products", "product", "item", "items", "p", "c", "collections"}
SKIP_EXTENSIONS = re.compile(r"\.(?:jpe?g|png|gif|webp|svg|ico|pdf|zip|rar|mp4|mp3|woff2?|ttf|css|xml|json)(?:$|\?)", re.I)

# Social networks: host -> (site name, the profile's path pattern, the identifier the name is)
SOCIAL = {
    "x.com": ("X (Twitter)", r"/@?([A-Za-z0-9_]{1,15})", "username"),
    "twitter.com": ("X (Twitter)", r"/@?([A-Za-z0-9_]{1,15})", "username"),
    "instagram.com": ("Instagram", r"/([A-Za-z0-9_.]{1,30})", "username"),
    "facebook.com": ("Facebook", r"/(?:pages/[^/]+/)?([A-Za-z0-9.]{3,60})", "username"),
    "fb.com": ("Facebook", r"/([A-Za-z0-9.]{3,60})", "username"),
    "tiktok.com": ("TikTok", r"/@([A-Za-z0-9_.]{2,24})", "username"),
    "youtube.com": ("YouTube", r"/(?:@|c/|user/)([A-Za-z0-9_.-]{3,40})", "username"),
    "linkedin.com": ("LinkedIn", r"/(?:company|in|school)/([A-Za-z0-9_-]{2,100})", "username"),
    "github.com": ("GitHub", r"/([A-Za-z0-9-]{1,39})", "username"),
    "t.me": ("Telegram", r"/(?:s/)?([A-Za-z0-9_]{4,32})", "telegram_username"),
    "telegram.me": ("Telegram", r"/([A-Za-z0-9_]{4,32})", "telegram_username"),
    "vk.com": ("VK", r"/([A-Za-z0-9_.]{2,40})", "vk"),
    "pinterest.com": ("Pinterest", r"/([A-Za-z0-9_]{3,30})", "username"),
    "reddit.com": ("Reddit", r"/(?:u|user|r)/([A-Za-z0-9_-]{3,30})", "username"),
    "threads.net": ("Threads", r"/@([A-Za-z0-9_.]{1,30})", "username"),
    "twitch.tv": ("Twitch", r"/([A-Za-z0-9_]{4,25})", "username"),
    "discord.gg": ("Discord invite", r"/([A-Za-z0-9-]{2,32})", None),
    "discord.com": ("Discord invite", r"/invite/([A-Za-z0-9-]{2,32})", None),
    "medium.com": ("Medium", r"/@([A-Za-z0-9_.]{1,40})", "username"),
    "snapchat.com": ("Snapchat", r"/add/([A-Za-z0-9_.-]{3,15})", "username"),
}
# Paths on those hosts that are the site's own pages, not someone's profile
NOT_PROFILES = {"share", "sharer", "sharer.php", "intent", "home", "login", "signup", "explore", "hashtag", "search",
                "privacy", "policies", "legal", "help", "about", "settings", "watch", "embed", "plugins", "dialog",
                "tr", "joinchat", "addstickers", "iv", "features", "pricing", "business", "developers", "terms",
                "i", "p", "reel", "reels", "stories", "status", "channel", "playlist", "results", "feed"}

# Owners' IDs in pages and scripts
SITE_ID_PATTERNS = [
    re.compile(r"\b(UA-\d{4,10})-\d{1,4}\b"),
    re.compile(r"(?:gtag/js\?id=|['\"]config['\"]\s*,\s*['\"])(G-[A-Z0-9]{6,12})\b"),
    re.compile(r"\b(GTM-[A-Z0-9]{4,9})\b"),
    re.compile(r"\b(ca-pub-\d{10,20})\b"),
]
PIXEL_RE = re.compile(r"fbq\(\s*['\"]init['\"]\s*,\s*['\"]?(\d{10,20})")
METRICA_RE = re.compile(r"(?:\bym\(\s*(\d{5,10})\s*,\s*['\"]init|mc\.yandex\.ru/watch/(\d{5,10}))")
STRIPE_KEY_RE = re.compile(r"\bpk_live_[A-Za-z0-9]{20,}")
ETH_TEXT_RE = re.compile(r"\b0x[a-fA-F0-9]{40}\b")
BTC_TEXT_RE = re.compile(r"\b(?:bc1[a-z0-9]{25,62}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b")
PAYPAL_ME_RE = re.compile(r"(?:https?://)?(?:www\.)?paypal\.me/[A-Za-z0-9_.-]+", re.I)
# (tried only where a run of spaces starts: a long one is read once)
OBFUSCATED_AT = re.compile(r"(?<!\s)(?:\s*[\[({]\s*(?:at|@|собака)\s*[\])}]\s*|\s+(?:at|AT)\s+(?=[\w-]{1,63}\s*[\[({]?\s*(?:dot|DOT|\.)\b))", re.I)
OBFUSCATED_DOT = re.compile(r"(?<!\s)(?:\s*[\[({]\s*(?:dot|точка|\.)\s*[\])}]\s*|\s+(?:dot|DOT)\s+)", re.I)
# Company numbers in an imprint or a footer: (label, pattern of the number)
COMPANY_IDS = [
    ("VAT", re.compile(r"\b(?:(?i:vat)(?:\s*(?i:id|no\.?|number|reg\.?\s*no\.?))?|USt[.-]?\s?Id(?:Nr)?\.?|UID|TVA|P\.?\s?IVA|"
                       r"BTW|NIP|CIF|NIF)(?![A-Za-z])\s*[:#.]?\s*((?:[A-Z]{2}\s?)?\d[\d .]{6,13}\d|[A-Z]{2}\s?\d[0-9A-Z]{7,11})\b")),
    ("Commercial register", re.compile(r"\b(HR[AB]\s?\d{3,7}(?:\s?[A-Z])?)\b")),
    ("Company number", re.compile(r"Company\s+(?:No\.?|number|registration(?:\s+number)?)\s*[:#.]?\s*([A-Z]{0,2}\d{6,8})", re.I)),
    ("SIREN / SIRET", re.compile(r"SIRE[NT]\s*[:#.]?\s*(\d{3}\s?\d{3}\s?\d{3}(?:\s?\d{5})?)", re.I)),
    ("KvK", re.compile(r"KvK(?:[- ]?(?:nummer|nr\.?))?\s*[:#.]?\s*(\d{8})", re.I)),
    ("ЄДРПОУ", re.compile(r"(?:ЄДРПОУ|ЕГРПОУ)\s*[:#.]?\s*(\d{8})", re.I)),
    ("ИНН / ІПН", re.compile(r"(?:ИНН|ІПН|РНОКПП)\s*[:#.]?\s*(\d{10,12})", re.I)),
    ("ОГРН", re.compile(r"ОГРНИП?\s*[:#.]?\s*(\d{13,15})", re.I)),
]
PLATFORMS = [("Shopify", re.compile(r"cdn\.shopify\.com|Shopify\.theme", re.I)),
             ("WooCommerce", re.compile(r"woocommerce", re.I)),
             ("WordPress", re.compile(r"/wp-content/|/wp-includes/", re.I)),
             ("Wix", re.compile(r"static\.wixstatic\.com|wix-code", re.I)),
             ("Squarespace", re.compile(r"squarespace\.com|static1\.squarespace", re.I)),
             ("Webflow", re.compile(r"webflow\.(?:js|com)", re.I)),
             ("Tilda", re.compile(r"tildacdn|tilda\.ws", re.I)),
             ("Ecwid", re.compile(r"ecwid\.com", re.I)),
             ("BigCommerce", re.compile(r"bigcommerce", re.I)),
             ("PrestaShop", re.compile(r"prestashop", re.I)),
             ("Magento", re.compile(r"Magento_|/static/frontend/|mage/cookies")),
             ("OpenCart", re.compile(r"catalog/view/theme", re.I)),
             ("Ghost", re.compile(r"ghost\.(?:io|org)|content=\"Ghost", re.I)),
             ("Next.js", re.compile(r"/_next/static/", re.I))]
# Addresses that are never a site's own contact
# Addresses written as examples ("test@gmail.com", "you@company.com")
EMAIL_PLACEHOLDERS = {"test", "example", "your", "yourname", "your.name", "name", "email", "user", "username",
                      "someone", "somebody", "john", "jane", "johndoe", "john.doe", "jane.doe", "jdoe", "foo", "bar",
                      "me", "you", "mail", "address", "firstname.lastname", "first.last", "name.surname"}
EMAIL_VENDOR_DOMAINS = {"mailinator.com", "guerrillamail.com", "yopmail.com", "tempmail.com", "10minutemail.com","sentry.io", "wixpress.com", "sentry-next.wixpress.com", "example.com", "domain.com",
                        "email.com", "yourdomain.com", "yoursite.com", "company.com", "mysite.com", "test.com",
                        "shopify.com", "godaddy.com", "squarespace.com", "webflow.com", "tilda.cc"}


_known_profiles: Optional[SiteLinks] = None


def known_profiles() -> SiteLinks:
    """Profile links of the sites username search checks (its local WhatsMyName list)."""
    global _known_profiles
    if _known_profiles is None:
        try:
            sites = json.loads(Path("assets/wmn-data.json").read_text(encoding="utf-8")).get("sites") or []
        except (OSError, ValueError, AttributeError):
            sites = []
        _known_profiles = SiteLinks(sites)
    return _known_profiles


@dataclass
class Found:
    """What the pages say, gathered over all of them."""
    emails: dict[str, str] = field(default_factory=dict)            # email -> the page it is on
    phones: dict[str, str] = field(default_factory=dict)            # +E164 -> the page it is on
    whatsapp: list[str] = field(default_factory=list)
    accounts: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)   # (site, name) -> account
    payment_links: list[str] = field(default_factory=list)
    paypal: list[str] = field(default_factory=list)
    stripe_keys: list[str] = field(default_factory=list)
    site_ids: list[str] = field(default_factory=list)
    crypto: dict[str, str] = field(default_factory=dict)           # address -> crypto_btc / crypto_eth
    company: dict[str, list[str]] = field(default_factory=dict)    # label -> values
    addresses: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)                  # the company's or the person's
    titles: list[str] = field(default_factory=list)
    description: Optional[str] = None
    image: Optional[str] = None
    platforms: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)                   # same-site pages to read next
    scripts: list[str] = field(default_factory=list)                 # same-site scripts

    def add(self, attr: str, value: Optional[str]):
        values = getattr(self, attr)
        if value and value not in values:
            values.append(value)

    def company_id(self, label: str, value: str):
        value = re.sub(r"\s+", " ", value).strip(" .")
        values = self.company.setdefault(label, [])
        if value not in values:
            values.append(value)


def same_site(url: str, domain: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def _region(domain: str) -> Optional[str]:
    """The country a site's local phone numbers are in, by its country domain (.de -> DE)."""
    tld = domain.rsplit(".", 1)[-1].upper()
    tld = {"UK": "GB"}.get(tld, tld)
    return tld if len(tld) == 2 and phonenumbers.country_code_for_region(tld) else None


def _phone(raw: str, region: Optional[str]) -> Optional[str]:
    text = unquote(raw).strip()
    try:
        number = phonenumbers.parse(text, None if text.startswith("+") else region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


PLACEHOLDER_DOMAIN_RE = re.compile(r"(?:^|\.)(?:john|jane)\.doe$|(?:^|\.)(?:example|yourdomain|yoursite|mydomain|domain|"
                                   r"email|company|website|site|test|sample)\.[a-z]{2,6}$")


def _email(raw: str) -> Optional[str]:
    email = norm_email(unquote(raw).split("?")[0], typed=True)
    if not email:
        return None
    local, _, domain = email.partition("@")
    if domain in NOISE_DOMAINS or domain in EMAIL_VENDOR_DOMAINS or re.search(r"\.(png|jpe?g|gif|webp|svg)$", email) \
            or re.fullmatch(r"[0-9a-f]{24,}", local) or local in EMAIL_PLACEHOLDERS or PLACEHOLDER_DOMAIN_RE.search(domain):
        return None
    return email


def _cloudflare_email(encoded: str) -> Optional[str]:
    """Cloudflare's email protection: hex, every byte XOR the first."""
    try:
        data = bytes.fromhex(encoded)
        return bytes(b ^ data[0] for b in data[1:]).decode("utf-8")
    except (ValueError, IndexError, UnicodeDecodeError):
        return None


def profile(url: str, site_links=None) -> Optional[dict[str, Any]]:
    """{site, name, type, url} when a link is someone's profile or channel."""
    parts = urlsplit(url if "//" in url else f"https://{url}")
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.").removeprefix("mobile.")
    if host in SOCIAL:
        site, pattern, kind = SOCIAL[host]
        match = re.fullmatch(pattern + r"/?", parts.path)
        if not match or match.group(1).lower() in NOT_PROFILES:
            return None
        return {"site": site, "name": match.group(1), "type": kind, "url": f"https://{host}{parts.path.rstrip('/')}"}
    if site_links is not None:
        found = site_links.match(url)
        if found:
            return {"site": found[0], "name": found[1], "type": "username", "url": url.split("?")[0].split("#")[0]}
    return None


def scan_ids(text: str, found: Found):
    """Keys and owners' IDs, in a page or a script."""
    for pattern in SITE_ID_PATTERNS:
        for m in pattern.finditer(text):
            found.add("site_ids", norm_site_id(m.group(1)))
    for m in PIXEL_RE.finditer(text):
        found.add("site_ids", norm_site_id(f"fb-pixel-{m.group(1)}"))
    for m in METRICA_RE.finditer(text):
        found.add("site_ids", norm_site_id(f"ym-{m.group(1) or m.group(2)}"))
    for m in STRIPE_KEY_RE.finditer(text):
        found.add("stripe_keys", m.group(0))
    for m in PAYMENT_LINK_RE.finditer(text):
        found.add("payment_links", norm_payment_link(m.group(0)))


def read_page(html: str, url: str, domain: str, found: Found, site_links=None) -> None:
    """Everything a page says about who runs the site, added to ``found``."""
    soup = BeautifulSoup(html, "html.parser")
    region = _region(domain)

    # what the site calls itself
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for meta in soup.find_all("meta"):
        key = str(meta.get("property") or meta.get("name") or "").lower()
        content = str(meta.get("content") or "").strip()
        if not content:
            continue
        if key == "og:site_name":
            found.add("titles", content[:120])
        elif key in ("description", "og:description") and not found.description:
            found.description = content[:300]
        elif key == "og:image" and not found.image:
            found.image = urljoin(url, content)[:2000]
        elif key == "generator":
            found.add("platforms", content[:60])
        elif key == "author" and len(content) < 80:
            found.add("names", content)
    if title:
        found.add("titles", title[:120])

    # schema.org data: the organisation, its contacts and its accounts
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (ValueError, TypeError):
            continue
        _read_schema(data, url, domain, found, site_links, region)

    # links: mail, phone, WhatsApp, accounts, payments, the site's own pages
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        low = href.lower()
        if low.startswith("mailto:"):
            found.emails.setdefault(_email(href[7:]) or "", url)
        elif low.startswith(("tel:", "callto:")):
            phone = _phone(href.split(":", 1)[1], region)
            if phone:
                found.phones.setdefault(phone, url)
        elif "/cdn-cgi/l/email-protection#" in low:
            found.emails.setdefault(_email(_cloudflare_email(href.rsplit("#", 1)[1]) or "") or "", url)
        else:
            _read_link(urljoin(url, href), a.get_text(" ", strip=True), domain, found, site_links, url)
    for tag in soup.find_all(attrs={"data-cfemail": True}):
        found.emails.setdefault(_email(_cloudflare_email(str(tag["data-cfemail"])) or "") or "", url)
    for script in soup.find_all("script", src=True):
        src = urljoin(url, str(script["src"]))
        if same_site(src, domain):
            found.add("scripts", src)
    for address in soup.find_all("address"):
        found.add("addresses", re.sub(r"\s+", " ", address.get_text(" ", strip=True))[:200] or None)

    # keys and IDs anywhere in the page (inline scripts too)
    scan_ids(html, found)
    for platform, pattern in PLATFORMS:
        if pattern.search(html):
            found.add("platforms", platform)

    # the text people read
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    readable = OBFUSCATED_DOT.sub(".", OBFUSCATED_AT.sub("@", text))
    for m in EMAIL_RE.finditer(readable):
        found.emails.setdefault(_email(m.group(0)) or "", url)
    for m in PHONE_TEXT_RE.finditer(text):
        phone = _phone(m.group(0), None)
        if phone:
            found.phones.setdefault(phone, url)
    for m in ETH_TEXT_RE.finditer(text):
        found.crypto.setdefault(m.group(0).lower(), "crypto_eth")
    if re.search(r"bitcoin|\bbtc\b", text, re.I):
        for m in BTC_TEXT_RE.finditer(text):
            found.crypto.setdefault(m.group(0), "crypto_btc")
    for m in PAYPAL_ME_RE.finditer(text):
        found.add("paypal", "https://" + re.sub(r"^(?:https?://)?(?:www\.)?", "", m.group(0), flags=re.I))
    for label, pattern in COMPANY_IDS:
        for m in pattern.finditer(text):
            found.company_id(label, m.group(1))
    found.emails.pop("", None)


def _read_link(url: str, text: str, domain: str, found: Found, site_links, page: str = "") -> None:
    """A link on ``page``: a WhatsApp number, a payment link, the site's own page to read, an account."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    if host in ("wa.me", "api.whatsapp.com", "web.whatsapp.com", "whatsapp.com"):
        number = parts.path.strip("/") if host == "wa.me" else (parse_qs(parts.query).get("phone") or [""])[0]
        phone = _phone("+" + re.sub(r"\D", "", number), None) if re.sub(r"\D", "", number) else None
        if phone:
            found.phones.setdefault(phone, page)
            found.add("whatsapp", phone)
        return
    link = norm_payment_link(url)
    if link:
        found.add("payment_links", link)
        return
    if host == "paypal.me":
        found.add("paypal", f"https://paypal.me{parts.path.rstrip('/')}")
        return
    if parts.scheme not in ("http", "https"):
        return
    if same_site(url, domain):
        # the link's words count when they are few ("Contact us"), not an article's title
        words = text if len(text.split()) <= 4 else ""
        if contact_page(parts.path) or (contact_page(parts.path, any_name=True)
                                        and any(r.search(words) for r in PAGE_WORD_RES)):
            found.add("links", page_key(url))
        return
    account = profile(url, site_links)
    if account and (account["site"], account["name"].lower()) not in found.accounts:
        found.accounts[(account["site"], account["name"].lower())] = account


def _read_schema(data: Any, url: str, domain: str, found: Found, site_links, region, depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(data, list):
        for item in data:
            _read_schema(item, url, domain, found, site_links, region, depth + 1)
        return
    if not isinstance(data, dict):
        return
    kinds = data.get("@type")
    kinds = {str(k) for k in (kinds if isinstance(kinds, list) else [kinds])}
    if kinds & {"Organization", "Corporation", "LocalBusiness", "Store", "OnlineStore", "OnlineBusiness",
                "Person", "NGO", "EducationalOrganization", "ProfessionalService"}:
        for key in ("legalName", "name"):
            if isinstance(data.get(key), str) and len(data[key]) < 120:
                found.add("names", data[key].strip())
        if isinstance(data.get("email"), str):
            found.emails.setdefault(_email(data["email"]) or "", url)
        if isinstance(data.get("telephone"), str):
            phone = _phone(data["telephone"], region)
            if phone:
                found.phones.setdefault(phone, url)
        for key, label in (("vatID", "VAT"), ("taxID", "Tax ID"), ("duns", "DUNS"), ("leiCode", "LEI")):
            if isinstance(data.get(key), (str, int)):
                found.company_id(label, str(data[key]))
        same = data.get("sameAs")
        for link in same if isinstance(same, list) else [same] if isinstance(same, str) else []:
            if isinstance(link, str):
                _read_link(link, "", domain, found, site_links, url)
    address = data.get("address")
    if isinstance(address, dict):
        parts = [address.get(k) for k in ("streetAddress", "postalCode", "addressLocality", "addressRegion",
                                          "addressCountry")]
        line = ", ".join(str(p.get("name") if isinstance(p, dict) else p).strip() for p in parts if p)
        found.add("addresses", line[:200] or None)
    elif isinstance(address, str):
        found.add("addresses", address.strip()[:200] or None)
    for key, value in data.items():
        if key not in ("address", "sameAs") and isinstance(value, (dict, list)):
            _read_schema(value, url, domain, found, site_links, region, depth + 1)


def contact_page(path: str, any_name: bool = False) -> bool:
    """A page near the top, outside the articles, named like one that holds contacts or
    payments (``any_name``: whatever its name, when the link's words say so)."""
    segments = [p for p in unquote(path).split("/") if p]
    if SKIP_EXTENSIONS.search(path) or len(segments) > MAX_PAGE_DEPTH \
            or any(s.lower() in ARTICLE_DIRS for s in segments[:-1]):
        return False
    return any_name or any(r.search(" ".join(segments)) for r in PAGE_WORD_RES)


def page_key(url: str) -> str:
    """A page once, whatever its query or #part: scheme, host and path."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{(parts.hostname or '').lower()}{parts.path.rstrip('/') or '/'}"


def page_rank(url: str) -> tuple:
    """Contacts first, then payments, then policies; the shallowest first."""
    path = unquote(urlsplit(url).path)
    group = next((i for i, r in enumerate(PAGE_WORD_RES) if r.search(path)), len(PAGE_WORD_RES))
    return group, path.count("/"), len(path)


def sitemap_pages(xml: str, domain: str) -> list[str]:
    urls = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml or "")[:MAX_SITEMAP_URLS]
    return [page_key(u) for u in urls if same_site(u, domain) and contact_page(urlsplit(u).path)]


@dataclass
class Crawl:
    found: Found
    start: str                 # where the site answered
    pages: list[str]           # the pages read
    problems: list[str]
    server: Optional[str] = None   # the homepage's server header


async def crawl(domain: str, client: BrowserClient, site_links=None) -> Crawl:
    """Reads the homepage, then the pages most likely to hold contacts and payments."""
    domain = domain.lower().removeprefix("www.")
    found, pages, problems = Found(), [], []
    home = None
    for start in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        try:
            response = await client.get(start)
        except RequestError as e:
            problems.append(f"{start}: {e}")
            continue
        if response.status_code < 400 and "html" in response.headers.get("content-type", "html"):
            home = response
            break
        problems.append(f"{start}: HTTP {response.status_code}")
    if home is None:
        return Crawl(found, "", [], problems)
    start = str(home.url or start)
    # the site may live on another domain (a redirect): read that one's pages
    landed = (urlsplit(start).hostname or domain).lower().removeprefix("www.")
    read_page(home.text, start, landed, found, site_links)
    pages.append(start)
    server = home.headers.get("server")
    if server and len(server) < 40:
        found.add("platforms", f"Server: {server}")

    try:
        sitemap = await client.get(urljoin(start, "/sitemap.xml"))
        if sitemap.status_code == 200:
            for url in sitemap_pages(sitemap.text, landed):
                found.add("links", url)
    except RequestError:
        pass

    seen = {page_key(start)}
    queue = sorted((u for u in found.links if u not in seen), key=page_rank)
    while queue and len(pages) < MAX_PAGES:
        batch, queue = queue[:4], queue[4:]
        responses = await asyncio.gather(*(client.get(u) for u in batch), return_exceptions=True)
        for url, response in zip(batch, responses, strict=True):
            seen.add(url)
            if isinstance(response, BaseException) or response.status_code >= 400 \
                    or "html" not in response.headers.get("content-type", "html"):
                continue
            read_page(response.text, url, landed, found, site_links)
            pages.append(url)
        # pages linked from the pages just read
        queue = sorted({u for u in found.links if u not in seen} | set(queue), key=page_rank)

    # the site's own scripts, for keys and IDs only
    scripts = found.scripts[:MAX_SCRIPTS]
    responses = await asyncio.gather(*(client.get(u) for u in scripts), return_exceptions=True)
    for response in responses:
        if not isinstance(response, BaseException) and response.status_code == 200:
            scan_ids(response.text, found)
    return Crawl(found, start, pages, problems, server)


async def read_account(account: dict[str, Any], client: BrowserClient) -> Optional[dict[str, Any]]:
    """A linked account's page read as username search reads a found profile: its fields
    ({label: text}), picture, and the identifiers on it (by type), with what the page says
    about the site itself left out, as for a username search (entities.username_site_noise).
    None when the page didn't open or says nothing."""
    from services.investigations.graph import profile_picture
    from services.username_service import read_profile    # (heavy: only when accounts are read)
    try:
        response = await client.get(account["url"])
    except RequestError:
        return None
    if response.status_code != 200:
        return None
    profile, _ = await read_profile(response.text, account["url"], response.headers.get("content-type", ""),
                                    account["name"])
    if not profile:
        return None
    site = {"site_name": account["site"], "url": account["url"], "profile_data": profile}
    entities: dict[str, list[str]] = {}
    for entity, _ in extract_entities({"username": account["name"], "results": [site]}, "username"):
        # the account itself is the card already
        if entity.value.lower().lstrip("@") == account["name"].lower() or entity.value == account["url"]:
            continue
        values = entities.setdefault(entity.type, [])
        if entity.value not in values:
            values.append(entity.value)
    return {"profile": {k: v for k, v in profile.items() if k != "extracted_from"},
            "picture": profile_picture(site), "entities": entities}


async def read_accounts(accounts: list[dict[str, Any]], client: BrowserClient) -> list[Optional[dict[str, Any]]]:
    """``read_account`` for the first ``MAX_PROFILES`` accounts, four at a time."""
    out: list[Optional[dict[str, Any]]] = []
    for i in range(0, min(len(accounts), MAX_PROFILES), 4):
        batch = accounts[i:min(i + 4, MAX_PROFILES)]
        out += await asyncio.gather(*(read_account(a, client) for a in batch))
    return out + [None] * (len(accounts) - len(out))


# Payment links read straight away when found on a site: what any visitor's browser asks
QUIET_PAYMENTS = ("buy.stripe.com", "donate.stripe.com", "book.stripe.com", "revolut.me", "pots.lydia.me")


async def lookup(domain: str, client: BrowserClient) -> Optional[dict[str, Any]]:
    """A site's contacts, accounts, company, payments and owner IDs, as a saved result:
    {domain, host, url, site: {..., entities}, accounts: [...], stripe_accounts: [...],
    merchants: [...], pages, problems}. Each part lists its identifiers (``entities``) for
    the case and the graph. None when the site did not open (``problems`` say why)."""
    from services import github_pages, payment_links    # (payment_links imports entities too)
    from utils.config import get_setting

    result = await crawl(domain, client, known_profiles())
    found = result.found
    start = urlsplit(result.start) if result.start else None
    if not result.pages or start is None:
        return {"domain": domain, "problems": result.problems, "pages": []}
    host = (start.hostname or domain).lower().removeprefix("www.")

    # On GitHub Pages: the GitHub account that runs it, first among the accounts
    pages = None
    if github_pages.on_pages(host, result.server):
        found.add("platforms", "GitHub Pages")
        pages = await github_pages.find(host, client, result.start, found.scripts, get_setting("GITHUB_TOKEN"))
        result.problems += pages.pop("problems")
        linked = [key for key in found.accounts if key[0] == "GitHub"]
        owners = {}
        for owner in pages["owners"]:
            key = ("GitHub", owner["username"].lower())
            account = found.accounts.pop(key, None) or {
                "site": "GitHub", "name": owner["username"], "type": "username",
                "url": f"https://github.com/{owner['username']}"}
            owners[key] = {**account, "runs_site": owner["how"], "sure": owner["sure"],
                           **({"repo": owner["repo"]} if owner.get("repo") else {})}
        # a Pages site's only link to a GitHub account: most likely its owner's
        if len(linked) == 1 and (linked[0] in owners or not any(o["sure"] for o in owners.values())):
            owner = owners.get(linked[0]) or {**found.accounts.pop(linked[0]), "sure": False, "runs_site": []}
            owners[linked[0]] = {**owner, "runs_site": [*owner["runs_site"], "The only GitHub account the site links to"]}
        found.accounts = {**owners, **found.accounts}
        for clue in pages["clues"]:
            if clue["type"] == "email" and _email(clue["value"]):
                found.emails.setdefault(_email(clue["value"]), clue["file"])

    stripe_accounts = []
    for key in found.stripe_keys[:3]:
        account = await payment_links.stripe_account(key, client, origin=f"{start.scheme}://{start.hostname}")
        account_id = (account or {}).get("account_id") or payment_links.stripe_account_id(key)
        if account_id and account_id not in [a["account_id"] for a in stripe_accounts]:
            stripe_accounts.append({**(account or {"provider": "Stripe"}), "account_id": account_id,
                                    "entities": {"site_id": [account_id]}})

    accounts = []
    socials = list(found.accounts.values())
    for account, read in zip(socials, await read_accounts(socials, client), strict=True):
        entities = {k: list(v) for k, v in ((read or {}).get("entities") or {}).items()}
        if account["type"]:
            entities[account["type"]] = [account["name"], *[v for v in entities.get(account["type"], [])
                                                            if v != account["name"]]]
        accounts.append({**account, "profile": (read or {}).get("profile"), "picture": (read or {}).get("picture"),
                         "entities": entities})

    merchants = []
    for link in [link for link in found.payment_links if urlsplit(link).hostname in QUIET_PAYMENTS][:5]:
        try:
            merchants.append(await payment_links.lookup(link, client))
        except payment_links.PaymentLinkError as e:
            result.problems.append(f"{link}: {e}")

    crypto = {kind: [a for a, k in found.crypto.items() if k == kind] for kind in ("crypto_btc", "crypto_eth")}
    site = {
        "name": (found.names or found.titles or [host])[0],
        "title": found.titles[0] if found.titles else None,
        "description": found.description, "image": found.image,
        "company": found.names[:3], "company_ids": found.company, "addresses": found.addresses[:3],
        "emails": [{"email": e, "page": urlsplit(p).path or "/"} for e, p in sorted(found.emails.items())],
        "phones": [{"phone": n, "page": urlsplit(p).path or "/" if p else None, "whatsapp": n in found.whatsapp}
                   for n, p in found.phones.items()],
        "payment_links": found.payment_links, "paypal": found.paypal, **{k: v for k, v in crypto.items() if v},
        "site_ids": found.site_ids, "platforms": found.platforms[:6],
        "entities": {"email": sorted(found.emails), "phone": list(found.phones), "domain": [host],
                     "payment_link": found.payment_links, "url": found.paypal,
                     "site_id": [a["account_id"] for a in stripe_accounts] + found.site_ids,
                     **{k: v for k, v in crypto.items() if v}},
    }
    site["entities"] = {k: v for k, v in site["entities"].items() if v}
    return {"domain": domain, "host": host, "url": result.start, "site": site, "accounts": accounts,
            "stripe_accounts": stripe_accounts, "merchants": merchants,
            "pages": [urlsplit(p).path or "/" for p in result.pages], "problems": result.problems,
            **({"github_pages": pages} if pages is not None else {})}
