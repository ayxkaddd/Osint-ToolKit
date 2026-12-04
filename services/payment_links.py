"""Who a payment link pays: the merchant's name and the contacts the payment page shows.

The method is the one ShopOSINT (github.com/redsecurityfr/ShopOSINT, roso.info/shoposint)
showed: ask each provider's own API what its payment page asks it, without paying.

- Stripe: a checkout link (checkout.stripe.com/c/pay/cs_...#..., also /g/pay/...) carries the merchant's
  publishable key in its #... part (base64, each byte XOR 5); the page then asks
  ``POST /v1/payment_pages/<session>/init``, whose answer has the business name, support
  email and phone, website and country. When a platform takes the payment for another
  business (Stripe Connect), the key is the platform's and the #... part also names the
  business's account, sent along as ``_stripe_account``. A payment link (buy.stripe.com/...) makes a new
  session for each visitor: its page names the key and the link, and
  ``POST /v1/payment_pages/for_plink`` opens the session. Sessions end within a day.
- SumUp: the payment page (pay.sumup.com/b2c/...) names the merchant and the amount. The
  merchant's email is only in the answer to starting a card payment, which leaves a failed
  payment attempt the merchant sees and uses up one of the link's few attempts: only when
  asked (``sumup_email``).
- Revolut (revolut.me/<tag>) and Lydia (pots.lydia.me/collect/<pot>): the public profile
  and the pot's page data: the name, country, the pot's IBAN.

A Stripe publishable key on a site's pages (pk_live_...) names the account it belongs to;
``stripe_account`` asks what Stripe's payment form asks when it loads (no payment, no
session): the business name, country, currency and kind of business, not the contacts.

Requests go through utils.browser_client: Stripe and SumUp refuse clients that don't look
like a browser.
"""
import base64
import json
import re
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlsplit

from services.entities import norm_payment_link
from utils.browser_client import BrowserClient, RequestError

STRIPE_API = "https://api.stripe.com/v1"
STRIPE_KEY_RE = re.compile(r"pk_live_[A-Za-z0-9]{20,}")
STRIPE_SESSION_RE = re.compile(r"cs_(?:live|test)_[A-Za-z0-9]+")
STRIPE_PLINK_RE = re.compile(r"plink_[A-Za-z0-9]+")
STRIPE_ACCOUNT_RE = re.compile(r"acct_[A-Za-z0-9]{16}")
SUMUP_CHECKOUT_RE = re.compile(r'"checkout_id"\s*:\s*"([0-9a-f-]{36})"', re.I)
PROVIDERS = {"checkout.stripe.com": "Stripe", "buy.stripe.com": "Stripe", "donate.stripe.com": "Stripe",
             "book.stripe.com": "Stripe", "pay.sumup.com": "SumUp", "revolut.me": "Revolut",
             "pots.lydia.me": "Lydia"}
# Merchant category codes Stripe answers with, the ones shops behind fraud reports use most
MCC = {"5734": "Computer software stores", "5817": "Digital goods: software and apps",
       "5815": "Digital goods: media", "5816": "Digital goods: games", "5818": "Digital goods: large merchant",
       "5999": "Miscellaneous retail", "5691": "Clothing stores", "5699": "Apparel and accessories",
       "5945": "Toys and games", "5732": "Electronics stores", "5965": "Mail and phone order",
       "5969": "Direct marketing", "7372": "Computer programming and data processing",
       "7399": "Business services", "8398": "Charities", "8299": "Schools and education",
       "7299": "Personal services", "4816": "Computer network services", "6051": "Crypto and quasi-cash",
       "7995": "Gambling", "5122": "Drugs and pharmaceuticals", "5912": "Pharmacies",
       "5411": "Grocery stores", "5814": "Fast food", "7011": "Hotels and lodging", "4722": "Travel agencies"}


class PaymentLinkError(Exception):
    """The link could not be read; the message says why, in a few words."""


def provider(link: str) -> Optional[str]:
    return PROVIDERS.get((urlsplit(link).hostname or "").lower())


def stripe_account_id(key: str) -> Optional[str]:
    """The account a publishable key belongs to: pk_live_51<account id, 16 characters>..."""
    match = re.match(r"pk_(?:live|test)_5(1[A-Za-z0-9]{15})", key or "")
    return f"acct_{match.group(1)}" if match else None


def _clean(value: Any) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text or None


def _json(response) -> Any:
    try:
        return json.loads(response.text)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Stripe
# ---------------------------------------------------------------------------
def stripe_fragment(fragment: str) -> dict[str, Any]:
    """What a checkout link's #... part holds (URL-encoded base64, XOR 5): the publishable key
    (``apiKey``) and, when a platform takes the payment for another business (Stripe Connect),
    that business's account (``stripeAccount``)."""
    text = unquote(fragment.lstrip("#"))
    if not text:
        return {}
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4))
        data = json.loads(bytes(b ^ 5 for b in raw).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def stripe_key_from_fragment(fragment: str) -> Optional[str]:
    """The publishable key in a checkout link's #... part."""
    return stripe_fragment(fragment).get("apiKey")


def _stripe_merchant(page: dict, session: Optional[str]) -> dict[str, Any]:
    account = page.get("account_settings") or {}
    products: list[str] = []

    def items(value: Any):
        if isinstance(value, dict):
            lines = value.get("line_items")
            for line in lines if isinstance(lines, list) else [lines] if isinstance(lines, dict) else []:
                name = _clean((line or {}).get("name"))
                if name and name not in products:
                    products.append(name)
            for v in value.values():
                items(v)
        elif isinstance(value, list):
            for v in value:
                items(v)

    items(page)
    return {
        "provider": "Stripe",
        "name": _clean(account.get("display_name")) or _clean(account.get("merchant_of_record_display_name")),
        "email": _clean(account.get("support_email")),
        "phone": _clean(account.get("support_phone")),
        "website": _clean(account.get("business_url")),
        "country": _clean(account.get("country")) or _clean(account.get("merchant_of_record_country")),
        "statement_descriptor": _clean(account.get("statement_descriptor")) or _clean(page.get("statement_descriptor")),
        "support_url": _clean(account.get("support_url")),
        "privacy_url": _clean(account.get("privacy_policy_url")),
        "terms_url": _clean(account.get("terms_of_service_url")),
        "account_id": _clean(account.get("account_id")),
        "product": ", ".join(products[:5]) or None,
        "currency": (_clean(page.get("currency")) or "").upper() or None,
        "session": session,
        "test": page.get("livemode") is False,
    }


async def _stripe_post(client: BrowserClient, path: str, data: dict) -> dict:
    try:
        response = await client.request("POST", f"{STRIPE_API}/{path}", data=data,
                                        headers={"Origin": "https://checkout.stripe.com",
                                                 "Referer": "https://checkout.stripe.com/"})
    except RequestError as e:
        raise PaymentLinkError(f"Stripe did not answer ({e})") from None
    body = _json(response)
    if response.status_code != 200 or not isinstance(body, dict):
        message = str(((body or {}).get("error") or {}).get("message") or "") if isinstance(body, dict) else ""
        low = message.lower()
        if response.status_code == 410 or "expired" in low or "no longer" in low or "completed" in low:
            raise PaymentLinkError("This checkout has ended (Stripe checkouts last at most a day): open the "
                                   "shop's payment again and copy the new link")
        if response.status_code == 404 or "no such" in low:
            raise PaymentLinkError("Stripe doesn't know this checkout or link")
        raise PaymentLinkError(f"Stripe answered HTTP {response.status_code}{f': {message[:160]}' if message else ''}")
    return body


INIT = {"eid": "NA", "browser_locale": "en-US", "browser_timezone": "UTC", "redirect_type": "stripe_js"}


async def _stripe_checkout(link: str, client: BrowserClient) -> dict[str, Any]:
    parts = urlsplit(link)
    session = STRIPE_SESSION_RE.search(parts.path)
    if not session:
        raise PaymentLinkError("No Stripe checkout in this link")
    data = stripe_fragment(parts.fragment) if parts.fragment else {}
    key = data.get("apiKey")
    if not key:
        raise PaymentLinkError("The link has lost its #... part, which holds the shop's key: copy the whole "
                               "address from the browser's address bar")
    # a platform's key: the session belongs to the business it charges for, which Stripe only
    # finds when told, as Stripe.js does
    account = data.get("stripeAccount")
    connected = {"_stripe_account": account} if isinstance(account, str) and STRIPE_ACCOUNT_RE.fullmatch(account) else {}
    page = await _stripe_post(client, f"payment_pages/{session.group(0)}/init", {"key": key, **INIT, **connected})
    merchant = _stripe_merchant(page, session.group(0))
    merchant["account_id"] = merchant["account_id"] or connected.get("_stripe_account")
    return merchant


async def _stripe_payment_link(link: str, client: BrowserClient) -> dict[str, Any]:
    """buy.stripe.com/...: its page names the key and the link (plink_...); a session is
    opened for it as for any visitor."""
    try:
        response = await client.get(link)
    except RequestError as e:
        raise PaymentLinkError(f"The payment link did not open ({e})") from None
    if response.status_code == 404:
        raise PaymentLinkError("Stripe has no such payment link (deactivated or mistyped)")
    # sometimes the visitor is sent straight on to a checkout
    final = str(response.url or "")
    if STRIPE_SESSION_RE.search(final) and urlsplit(final).fragment:
        return await _stripe_checkout(final, client)
    key = STRIPE_KEY_RE.search(response.text)
    plink = STRIPE_PLINK_RE.search(response.text)
    if not key or not plink:
        raise PaymentLinkError("The payment link's page has changed: its key or link ID wasn't found")
    page = await _stripe_post(client, "payment_pages/for_plink",
                              {"key": key.group(0), "payment_link": plink.group(0), **INIT})
    session = page.get("session_id") or (page.get("id") if str(page.get("id", "")).startswith("cs_") else None)
    if not page.get("account_settings") and session:
        page = await _stripe_post(client, f"payment_pages/{session}/init", {"key": key.group(0), **INIT})
    if not page.get("account_settings"):
        raise PaymentLinkError("Stripe answered without the merchant's details")
    merchant = _stripe_merchant(page, session)
    merchant["account_id"] = merchant["account_id"] or stripe_account_id(key.group(0))
    return merchant


async def stripe_account(key: str, client: BrowserClient, origin: Optional[str] = None) -> Optional[dict[str, Any]]:
    """What Stripe's payment form learns when it loads with a site's publishable key: the
    business name, country, currency and kind of business (no contacts). None when Stripe
    doesn't answer it."""
    params = {"key": key, "type": "deferred_intent", "locale": "en-US", "deferred_intent[mode]": "payment",
              "deferred_intent[amount]": "500", "deferred_intent[currency]": "eur",
              "deferred_intent[payment_method_types][0]": "card"}
    query = "&".join(f"{k}={v}" for k, v in params.items())
    headers = {"Origin": origin, "Referer": f"{origin}/"} if origin else None
    try:
        response = await client.get(f"{STRIPE_API}/elements/sessions?{query}", headers=headers)
    except RequestError:
        return None
    body = _json(response)
    if response.status_code != 200 or not isinstance(body, dict):
        return None
    code = _clean(body.get("merchant_category_code"))
    return {
        "provider": "Stripe",
        "account_id": _clean(body.get("account_id")) or _clean(body.get("merchant_id")) or stripe_account_id(key),
        "name": _clean(body.get("business_name")),
        "country": _clean(body.get("merchant_country")),
        "currency": (_clean(body.get("merchant_currency")) or "").upper() or None,
        "category": f"{MCC.get(code, 'Category')} ({code})" if code else None,
        "logo": _clean(body.get("merchant_logo_url")),
    }


# ---------------------------------------------------------------------------
# SumUp, Revolut, Lydia
# ---------------------------------------------------------------------------
async def _sumup(link: str, client: BrowserClient, email: bool) -> dict[str, Any]:
    code = link.rstrip("/").rsplit("/", 1)[-1]
    try:
        page = await client.get(f"https://pay.sumup.com/b2c/{code}")
    except RequestError as e:
        raise PaymentLinkError(f"The SumUp page did not open ({e})") from None
    if page.status_code != 200:
        raise PaymentLinkError(f"SumUp has no such payment page (HTTP {page.status_code})")
    text = page.text

    def field(name: str) -> Optional[str]:
        found = re.search(rf'"{name}"\s*:\s*"([^"]+)"', text)
        return _clean(found.group(1)) if found else None

    amount = re.search(r'"amount"\s*:\s*([0-9]+(?:\.[0-9]+)?)', text)
    merchant = {"provider": "SumUp", "name": field("merchant_name"), "merchant_code": field("merchant_code"),
                "amount": amount.group(1) if amount else None, "currency": field("currency"),
                "product": field("description"), "email": None,
                "note": "The merchant's email is only read when allowed in Settings (Payment link): reading it "
                        "leaves a failed payment attempt the merchant can see"}
    checkout = SUMUP_CHECKOUT_RE.search(text)
    if not email or not checkout:
        if not checkout:
            merchant["note"] = "This payment page has no open checkout (paid, expired or cancelled)"
        return merchant
    try:
        response = await client.request("PUT", f"https://api.sumup.com/v0.1/checkouts/{checkout.group(1)}",
                                        json={"payment_type": "card"},
                                        headers={"Origin": "https://pay.sumup.com",
                                                 "Referer": f"https://pay.sumup.com/b2c/{code}"})
    except RequestError as e:
        merchant["note"] = f"SumUp did not answer for the email ({e})"
        return merchant
    body = _json(response)
    if response.status_code == 200 and isinstance(body, dict):
        merchant.update(email=_clean(body.get("pay_to_email")), country=_clean(body.get("merchant_country")),
                        name=_clean(body.get("merchant_name")) or merchant["name"],
                        product=_clean(body.get("description")) or merchant["product"], note=None)
    else:
        code_ = (body or {}).get("error_code") if isinstance(body, dict) else None
        merchant["note"] = {"CHECKOUT_ATTEMPTS_EXCEEDED": "SumUp won't say the email any more: this link's attempts are used up",
                            "CHECKOUT_NOT_FOUND": "The checkout has ended"}.get(code_ or "", f"SumUp answered HTTP {response.status_code}")
    return merchant


async def _revolut(link: str, client: BrowserClient) -> dict[str, Any]:
    tag = urlsplit(link).path.strip("/").lstrip("@")
    try:
        response = await client.get(f"https://revolut.me/api/web-profile/{tag}",
                                    headers={"Accept": "application/json", "Referer": f"https://revolut.me/{tag}"})
    except RequestError as e:
        raise PaymentLinkError(f"Revolut did not answer ({e})") from None
    body = _json(response)
    if response.status_code == 404:
        raise PaymentLinkError("No Revolut profile with this name")
    if response.status_code != 200 or not isinstance(body, dict):
        raise PaymentLinkError(f"Revolut answered HTTP {response.status_code}")
    name = " ".join(x for x in (_clean(body.get("firstName")), _clean(body.get("lastName"))) if x)
    return {"provider": "Revolut", "name": name or None, "username": tag, "country": _clean(body.get("country")),
            "currency": _clean(body.get("baseCurrency")),
            "payment_methods": ", ".join(str(m) for m in body.get("paymentMethods") or []) or None}


async def _lydia(link: str, client: BrowserClient) -> dict[str, Any]:
    parts = urlsplit(link)
    slug = (parse_qs(parts.query).get("id") or [parts.path.rstrip("/").rsplit("/", 1)[-1]])[0]
    try:
        response = await client.get(f"https://pots.lydia.me/collect/moneypotdata?slug={slug}",
                                    headers={"Accept": "application/json"})
    except RequestError as e:
        raise PaymentLinkError(f"Lydia did not answer ({e})") from None
    body = _json(response)
    if response.status_code != 200 or not isinstance(body, dict) or not body:
        raise PaymentLinkError("No Lydia pot with this link")
    iban = (_clean(body.get("collectIban")) or "").replace(" ", "") or None
    total = body.get("total_collected")
    return {"provider": "Lydia", "name": _clean(body.get("collector_name")), "product": _clean(body.get("title")),
            "iban": iban, "bic": _clean(body.get("collectBic")),
            "country": iban[:2].upper() if iban and iban[:2].isalpha() else None,
            "amount": str(total) if total else None, "currency": "EUR" if total else None,
            "description": (_clean(body.get("description")) or "")[:300] or None,
            "closed": bool(body.get("archived")), "account_type": _clean(body.get("owner_type"))}


# Kinds of merchant: a person (Revolut, a Lydia pot's organiser), else a business
PEOPLE = ("Revolut", "Lydia")


def merchant_entities(m: dict[str, Any]) -> dict[str, list[str]]:
    """The identifiers a merchant's details hold, by type (as a saved result lists them)."""
    website = m.get("website")
    host = urlsplit(website if "//" in str(website) else f"https://{website}").hostname if website else None
    found = {"email": m.get("email"), "phone": m.get("phone"), "url": website, "domain": host,
             "payment_link": m.get("link"), "site_id": m.get("account_id"), "username": m.get("username"),
             "name": m.get("name") if m.get("provider") in PEOPLE else None}
    return {kind: [value] for kind, value in found.items() if value}


async def lookup(link: str, client: BrowserClient, sumup_email: bool = False) -> dict[str, Any]:
    """The saved result of a lookup: the merchant (``resolve``) and its identifiers."""
    merchant = await resolve(link, client, sumup_email)
    return {**merchant, "kind": "person" if merchant.get("provider") in PEOPLE else "business",
            "entities": merchant_entities(merchant)}


async def resolve(link: str, client: BrowserClient, sumup_email: bool = False) -> dict[str, Any]:
    """The merchant behind a payment link (see the module's notes). Raises PaymentLinkError."""
    link = norm_payment_link(link) or ""
    host = (urlsplit(link).hostname or "").lower()
    if host == "checkout.stripe.com":
        merchant = await _stripe_checkout(link, client)
    elif host.endswith("stripe.com"):
        merchant = await _stripe_payment_link(link, client)
    elif host == "pay.sumup.com":
        merchant = await _sumup(link, client, sumup_email)
    elif host == "revolut.me":
        merchant = await _revolut(link, client)
    elif host == "pots.lydia.me":
        merchant = await _lydia(link, client)
    else:
        raise PaymentLinkError("Not a payment link this can read (Stripe, SumUp, Revolut or Lydia)")
    return {"link": link, **{k: v for k, v in merchant.items() if v not in (None, "", False)}}
