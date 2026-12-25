"""Who a payment link pays: the merchant's name and the contacts the payment page shows.

The method is the one ShopOSINT (github.com/redsecurityfr/ShopOSINT, roso.info/shoposint)
showed: ask each provider's own API what its payment page asks it, without paying.

- Stripe checkout (checkout.stripe.com/c/pay/cs_...#..., also /g/pay/...): the #... part holds
  the merchant's publishable key (base64, each byte XOR 5); the page then asks
  ``POST /v1/payment_pages/<session>/init``, whose answer has the business name, support email
  and phone, website and country. When a platform takes the payment for another business
  (Stripe Connect), the key is the platform's and the #... part also names the business's
  account, sent along as ``_stripe_account``. Sessions end within a day.
- Stripe payment link (buy.stripe.com/<id>, also donate. and book.): the page asks
  merchant-ui-api.stripe.com for the link's key and account (``GET payment-links/<id>``),
  then opens a session for the visitor (``POST payment-links/<id>``), whose answer is a
  checkout's. Links don't expire.
- SumUp (pay.sumup.com/b2c/<code>, /r/<code>, /r/s/<code>): the page's own data names the
  merchant, its merchant code, country and currency.
- Revolut (revolut.me/<tag>, /<tag>/pocket/<code>, /p/<code>, /r/<code>, /splitbill/<code>):
  the profile (first and last name, country, plan, personal or business), the bank details
  it gives payers who choose a bank transfer (the account holder's name, IBAN), and who made
  a money request, a transfer link, a split bill or a pocket.
- Lydia (pots.lydia.me/collect/<pot>, /collect/pots?id=<pot>): the pot's organiser, its IBAN and what it collected.
- monobank jar (send.monobank.ua/jar/<id>): the owner's name, the jar's title, description,
  what it collected and its goal (``POST send.monobank.ua/api/handler``, then
  ``GET api.monobank.ua/bank/jar/<long id>``).
- Shop Pay / Shopify checkout: shop.app/checkout/<id>/cn/<token> carries the store's Shopify id, and
  a native store.x.com/checkouts/cn/<token> gives it through the store's Shopify metadata record
  (/meta.json: id, name, city/province/country, myshopify domain — not its web pages). Shop's own
  backend (server.shop.app/graphql, shopByShopifyId) then answers with the store Shop holds: its name,
  myshopify domain, website, social contacts, and the trader disclosure (legal name, email, phone,
  address) for merchants who gave one (EU DSA). Shop rate-limits one IP hard, so the lookup rotates
  through the proxy pool.

A Stripe publishable key on a site's pages (pk_live_...) names the account it belongs to;
``stripe_account`` asks what Stripe's payment form asks when it loads (no payment, no
session): the business name, country, currency and kind of business, not the contacts.

Requests go through utils.browser_client: Stripe and SumUp refuse clients that don't look
like a browser.
"""
import asyncio
import base64
import json
import re
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlsplit

from services.entities import norm_payment_link
from utils.browser_client import BrowserClient, RequestError

STRIPE_API = "https://api.stripe.com/v1"
STRIPE_UI_API = "https://merchant-ui-api.stripe.com"
STRIPE_KEY_RE = re.compile(r"pk_live_[A-Za-z0-9]{20,}")
STRIPE_SESSION_RE = re.compile(r"cs_(?:live|test)_[A-Za-z0-9]+")
STRIPE_ACCOUNT_RE = re.compile(r"acct_[A-Za-z0-9]{16}")
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
REVOLUT_API = "https://revolut.me/api"
PROVIDERS = {"checkout.stripe.com": "Stripe", "buy.stripe.com": "Stripe", "donate.stripe.com": "Stripe",
             "book.stripe.com": "Stripe", "pay.sumup.com": "SumUp", "revolut.me": "Revolut",
             "pots.lydia.me": "Lydia", "send.monobank.ua": "monobank", "shop.app": "Shop Pay"}
SHOP_PAY_HOSTS = {"shop.app", "pay.shop.app"}
# Shop (Shopify)'s own backend. A Shop Pay checkout URL carries the store's numeric Shopify id
# (/checkout/<id>/cn/<token>); server.shop.app answers shopByShopifyId with the store Shop holds:
# its name, domains, social contacts, and the trader disclosure (legal name, email, phone, address)
# for merchants who gave one. It rate-limits one IP hard ("Slow down there partner"), so the lookup
# rotates through the proxy pool. No auth, no checkout page (that is bot-walled); nothing is bought.
SHOP_GRAPHQL = "https://server.shop.app/graphql"
SHOP_CHECKOUT_RE = re.compile(r"/checkout/(\d+)/cn/[A-Za-z0-9]+")
# A native Shopify checkout hosted on the store's own domain (store.x.com/checkouts/cn/<token>).
# The URL has no store id, so the store's Shopify metadata record (/meta.json) gives it.
SHOPIFY_CHECKOUT_RE = re.compile(r"/checkouts/cn/[A-Za-z0-9]+")
SHOP_QUERY = ('{ shopByShopifyId(shopifyId:"%s"){ name shopifyId myshopifyDomain websiteUrl shareUrl '
              'contacts { method methodTarget } businessAddress { formatted company phone } '
              'traderInformation { legalName email phone address { formatted phone } } } }')
SHOP_RATE_LIMITED = "Slow down"
SHOP_TRIES = 6
# ISO 4217 numbers monobank answers with
CURRENCIES = {980: "UAH", 840: "USD", 978: "EUR", 826: "GBP", 985: "PLN", 203: "CZK", 348: "HUF"}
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
    return _stripe_answer(response)


def _stripe_answer(response) -> dict:
    """A Stripe answer, or the reason it isn't one in words."""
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
    """buy.stripe.com/<id> (also donate. and book.): what the link's page asks Stripe, a session
    opened for the visitor as for anyone who opens the link."""
    parts = urlsplit(link)
    exposed = parts.path.strip("/").rsplit("/", 1)[-1]
    origin = f"https://{parts.hostname}"
    headers = {"Origin": origin, "Referer": f"{origin}/"}
    try:
        response = await client.get(f"{STRIPE_UI_API}/payment-links/{exposed}", headers=headers)
    except RequestError as e:
        raise PaymentLinkError(f"Stripe did not answer ({e})") from None
    if response.status_code == 404:
        raise PaymentLinkError("Stripe has no such payment link (deactivated or mistyped)")
    info = _stripe_answer(response)
    try:
        response = await client.request("POST", f"{STRIPE_UI_API}/payment-links/{exposed}", headers=headers,
                                        data={"eid": "NA", "browser_locale": "en-US", "browser_timezone": "UTC",
                                              "referrer_origin": ""})
    except RequestError as e:
        raise PaymentLinkError(f"Stripe did not answer ({e})") from None
    page = _stripe_answer(response)
    if not page.get("account_settings"):
        raise PaymentLinkError("Stripe answered without the merchant's details")
    session = page.get("session_id") or (page.get("id") if str(page.get("id", "")).startswith("cs_") else None)
    merchant = _stripe_merchant(page, session)
    connected = info.get("stripe_account") if STRIPE_ACCOUNT_RE.fullmatch(str(info.get("stripe_account"))) else None
    merchant["account_id"] = merchant["account_id"] or connected or _clean(info.get("merchant")) \
        or stripe_account_id(str(info.get("key") or ""))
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
def _next_data(text: str) -> dict:
    """A Next.js page's own data (its props), or {}."""
    found = NEXT_DATA_RE.search(text)
    try:
        props = (json.loads(found.group(1)).get("props") or {}).get("pageProps") if found else None
    except ValueError:
        return {}
    return props if isinstance(props, dict) else {}


def _pick(sources: list, *keys: str) -> Optional[str]:
    for source in sources:
        for key in keys:
            value = _clean(source.get(key)) if isinstance(source, dict) else None
            if value:
                return value
    return None


SUMUP_LINK_TYPES = {"VARIABLE_AMOUNT": "reusable, any amount", "FIXED_AMOUNT": "reusable, fixed amount"}


async def _sumup(link: str, client: BrowserClient) -> dict[str, Any]:
    code = link.rstrip("/").rsplit("/", 1)[-1]
    try:
        page = await client.get(f"https://pay.sumup.com/b2c/{code}")
    except RequestError as e:
        raise PaymentLinkError(f"The SumUp page did not open ({e})") from None
    if page.status_code == 404:
        raise PaymentLinkError("SumUp has no such payment link")
    if page.status_code != 200:
        raise PaymentLinkError(f"SumUp answered HTTP {page.status_code}")
    props = _next_data(page.text)
    token = props.get("token") if isinstance(props.get("token"), dict) else {}
    checkout = props.get("checkout") if isinstance(props.get("checkout"), dict) else {}
    seller = props.get("merchant") if isinstance(props.get("merchant"), dict) else {}
    profile = props.get("businessProfile") if isinstance(props.get("businessProfile"), dict) else {}
    sources = [profile, token, seller, checkout]
    name = _pick(sources, "name", "merchantName", "merchant_name", "business_name", "businessName")
    if not (name or token or checkout):
        raise PaymentLinkError("The SumUp page has changed: the merchant wasn't found on it")
    amount = checkout.get("amount") if checkout else None
    if not checkout and token.get("type") == "FIXED_AMOUNT" and isinstance(token.get("amount"), (int, float)):
        amount = f"{token['amount'] / 100:.2f}"     # the page's amounts are in cents
    active = token.get("active") if token else None
    return {"provider": "SumUp", "name": name,
            "merchant_code": _pick(sources, "merchantCode", "merchant_code"),
            "country": _pick(sources, "country", "merchant_country"),
            "currency": _pick(sources, "currency"),
            "amount": str(amount) if amount not in (None, "") else None,
            "product": _pick([token, checkout], "description"),
            "website": _pick([profile], "website", "websiteUrl"),
            "email": _pick([profile], "email"), "phone": _pick([profile], "phone", "phoneNumber"),
            "link_type": SUMUP_LINK_TYPES.get(token.get("type")) if token else "one checkout",
            "closed": active is False or props.get("flow") == "inactive" or bool(props.get("expired"))}


# What a revolut.me link is, by its path
REVOLUT_PATHS = [
    (re.compile(r"r/([A-Za-z0-9_-]{1,200})"), "request"),
    (re.compile(r"p/([A-Za-z0-9_-]{1,200})"), "transfer"),
    (re.compile(r"splitbill/([A-Za-z0-9_-]{1,200})"), "splitbill"),
    (re.compile(r"@?([A-Za-z0-9_.-]{1,200})/pocket/([A-Za-z0-9_-]{1,200})"), "pocket"),
    (re.compile(r"@?([A-Za-z0-9_.-]{1,200})"), "profile"),
]
REVOLUT_KINDS = {"request": "money request", "transfer": "transfer link", "splitbill": "split bill",
                 "pocket": "pocket"}


def _revolut_money(value: Any) -> Optional[str]:
    """{amount, currency} in minor units (cents) -> "12.50 EUR"."""
    if not isinstance(value, dict) or not isinstance(value.get("amount"), (int, float)):
        return None
    return f"{value['amount'] / 100:.2f} {_clean(value.get('currency')) or ''}".strip()


def _person(first: Any, last: Any) -> Optional[str]:
    return " ".join(x for x in (_clean(first), _clean(last)) if x) or None


async def _revolut(link: str, client: BrowserClient) -> dict[str, Any]:
    path = urlsplit(link).path.strip("/")
    kind, groups = next(((kind, m.groups()) for pattern, kind in REVOLUT_PATHS
                         if (m := pattern.fullmatch(path))), (None, ()))
    if not kind:
        raise PaymentLinkError("Not a revolut.me link this can read")
    headers = {"Accept": "application/json", "Referer": link}

    async def get(api_path: str) -> Any:
        try:
            response = await client.get(f"{REVOLUT_API}/{api_path}", headers=headers)
        except RequestError as e:
            raise PaymentLinkError(f"Revolut did not answer ({e})") from None
        if response.status_code == 404:
            return None
        body = _json(response)
        if response.status_code != 200 or not isinstance(body, dict):
            raise PaymentLinkError(f"Revolut answered HTTP {response.status_code}")
        return body

    found: dict[str, Any] = {"provider": "Revolut"}
    tag = None
    if kind == "profile":
        tag = groups[0]
    elif kind == "pocket":
        tag = groups[0]
        pocket = await get(f"pocket-profile/{groups[0]}/{groups[1]}")
        if pocket is None:
            raise PaymentLinkError("No Revolut pocket with this link")
        found.update(product=_clean(pocket.get("title")), name=_person(pocket.get("firstName"), pocket.get("lastName")),
                     country=_clean(pocket.get("country")))
        tag = _clean(pocket.get("username")) or tag
    elif kind == "request":
        request = await get(f"money-request/{groups[0]}")
        if request is None:
            raise PaymentLinkError("No Revolut money request with this link (paid, cancelled or mistyped)")
        requester = request.get("requester") if isinstance(request.get("requester"), dict) else {}
        found.update(name=_person(requester.get("firstName"), requester.get("lastName")),
                     country=_clean(requester.get("country")), description=_clean(request.get("comment")),
                     amount=_revolut_money({"amount": request.get("amount"), "currency": request.get("currency")}),
                     status=(_clean(request.get("state")) or "").lower() or None)
    elif kind == "transfer":
        transfer = await get(f"transfer-link/{groups[0]}")
        if transfer is None:
            raise PaymentLinkError("No Revolut transfer link with this code")
        owner = transfer.get("owner") if isinstance(transfer.get("owner"), dict) else {}
        found.update(name=_person(owner.get("firstName"), owner.get("lastName")), country=_clean(owner.get("country")),
                     description=_clean(transfer.get("comment")),
                     amount=_revolut_money({"amount": transfer.get("amount"), "currency": transfer.get("currency")}),
                     status=(_clean(transfer.get("state")) or "").lower() or None)
        tag = _clean(owner.get("username"))
    elif kind == "splitbill":
        bill = await get(f"split-bill-links/{groups[0]}")
        if bill is None:
            raise PaymentLinkError("No Revolut split bill with this link")
        found.update(product=_clean(bill.get("title")), amount=_revolut_money(bill.get("totalAmount")),
                     paid=_revolut_money(bill.get("paidAmount")))
        tag = _clean(bill.get("username"))
    if kind != "profile":
        found["link_type"] = REVOLUT_KINDS[kind]

    if tag:
        tag = tag.lstrip("@")
        profile = await get(f"web-profile/{tag}")
        if profile is None and kind == "profile":
            raise PaymentLinkError("No Revolut profile with this name")
        if profile:
            found.update(username=tag, name=found.get("name") or _person(profile.get("firstName"), profile.get("lastName")),
                         country=found.get("country") or _clean(profile.get("country")),
                         currency=_clean(profile.get("baseCurrency")), plan=_clean(profile.get("plan")),
                         payment_methods=", ".join(str(m) for m in profile.get("paymentMethods") or []) or None)
            kind_of = await get(f"web-profile/{tag}/profile-type")
            if kind_of and kind_of.get("profileType") == "BUSINESS":
                found["account_type"] = "business"
            elif kind_of and kind_of.get("profileType") == "INDIVIDUAL":
                found["account_type"] = "personal"
            # what the page shows a payer who chooses a bank transfer
            if "bank_transfer" in (profile.get("paymentMethods") or []) and found.get("currency"):
                bank = await get(f"web-profile/{tag}/bank-transfer/details?currency={found['currency']}")
                if bank:
                    found.update(_revolut_bank(bank))
    return found


def _revolut_bank(bank: dict) -> dict[str, Any]:
    """The account holder and the account's fields, local and international."""
    accounts, out = [], {"account_holder": _clean(bank.get("beneficiaryName"))}
    for scope in ("local", "international"):
        details = bank.get(scope)
        if not isinstance(details, dict):
            continue
        fields = [[_clean(f.get("title")), _clean(f.get("value"))] for f in details.get("fields") or []
                  if isinstance(f, dict) and _clean(f.get("title")) and _clean(f.get("value"))]
        if fields:
            accounts.append({"type": scope, "currency": _clean(details.get("currency")), "fields": fields})
        for title, value in fields:
            low = title.lower()
            if "iban" in low and not out.get("iban"):
                out["iban"] = value.replace(" ", "")
            elif ("bic" in low or "swift" in low) and not out.get("bic"):
                out["bic"] = value
    out["bank_accounts"] = accounts or None
    return out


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
            "logo": _clean(body.get("image_src")),
            "iban": iban, "bic": _clean(body.get("collectBic")),
            "country": iban[:2].upper() if iban and iban[:2].isalpha() else None,
            "amount": str(total) if total else None, "currency": "EUR" if total else None,
            "description": (_clean(body.get("description")) or "")[:300] or None,
            "closed": bool(body.get("archived")),
            "account_type": {"p2p": "personal"}.get(body.get("owner_type"), _clean(body.get("owner_type")))}


async def _monobank(link: str, client: BrowserClient) -> dict[str, Any]:
    jar = urlsplit(link).path.strip("/").rsplit("/", 1)[-1]
    try:
        response = await client.request("POST", "https://send.monobank.ua/api/handler",
                                        json={"c": "hello", "clientId": jar, "Pc": "random"},
                                        headers={"Origin": "https://send.monobank.ua",
                                                 "Referer": f"https://send.monobank.ua/jar/{jar}",
                                                 "Accept": "application/json"})
    except RequestError as e:
        raise PaymentLinkError(f"monobank did not answer ({e})") from None
    body = _json(response)
    if response.status_code == 404 or (isinstance(body, dict) and body.get("errCode") and body.get("errText")):
        raise PaymentLinkError("monobank has no jar with this link")
    if response.status_code != 200 or not isinstance(body, dict):
        raise PaymentLinkError(f"monobank answered HTTP {response.status_code}")
    # the jar by its long id has the owner and whether it is closed (the first answer may not)
    long_id = _clean(body.get("extJarId")) or _clean(body.get("longJarId"))
    jar_info: dict = {}
    if long_id:
        try:
            response = await client.get(f"https://api.monobank.ua/bank/jar/{long_id}",
                                        headers={"Accept": "application/json"})
            jar_info = _json(response) if response.status_code == 200 else {}
        except RequestError:
            jar_info = {}
        jar_info = jar_info if isinstance(jar_info, dict) else {}
    try:
        currency = CURRENCIES.get(int(body.get("currency") or jar_info.get("currency") or 0))
    except (TypeError, ValueError):
        currency = None

    def money(value: Any) -> Optional[str]:
        return f"{value / 100:,.2f}".replace(",", " ") if isinstance(value, (int, float)) and value else None

    charity = bool(body.get("blago") or jar_info.get("blago"))
    return {"provider": "monobank", "name": _clean(body.get("ownerName")) or _clean(jar_info.get("ownerName")),
            "product": _clean(body.get("name")) or _clean(jar_info.get("title")),
            "description": (_clean(body.get("description")) or _clean(jar_info.get("description")) or "")[:500] or None,
            "amount": money(body.get("jarAmount") if body.get("jarAmount") is not None else jar_info.get("amount")),
            "goal": money(body.get("jarGoal") or jar_info.get("goal")), "currency": currency,
            "logo": _clean(body.get("avatar")) or _clean(jar_info.get("ownerIcon")),
            "account_type": "charity" if charity else None, "link_type": "jar",
            "closed": bool(jar_info.get("closed")) or (_clean(body.get("jarStatus")) or "ACTIVE") != "ACTIVE"}


# Kinds of merchant: a person (Revolut, a Lydia pot's organiser, a monobank jar's owner), else a
# business; a Revolut business profile and a charity's jar are businesses
PEOPLE = ("Revolut", "Lydia", "monobank")


async def _shop_graphql(client: BrowserClient, query: str) -> dict:
    """POST a query to Shop's backend, retrying through the proxy pool past its rate limit."""
    status = None
    for attempt in range(SHOP_TRIES):
        try:
            response = await client.request("POST", SHOP_GRAPHQL, content=json.dumps({"query": query}),
                                            headers={"Content-Type": "application/json", "Accept": "application/json"})
        except RequestError as e:
            raise PaymentLinkError(f"Shop could not be reached: {e}") from None
        status = response.status_code
        if status == 200 and SHOP_RATE_LIMITED not in response.text[:120]:
            data = _json(response)
            if not isinstance(data, dict):
                raise PaymentLinkError("Shop returned an unexpected answer")
            return data
        if status not in (200, 429):
            break
        await asyncio.sleep(0.3 * (attempt + 1))   # a fresh request rotates to another proxy
    raise PaymentLinkError("Shop is rate limiting this lookup (turn on proxies in Settings and retry)"
                           if status in (200, 429) else f"Shop answered HTTP {status}")


def _dedupe(values) -> list[str]:
    """Non-empty values, in order, without repeats."""
    out: list[str] = []
    for value in values:
        if value and value not in out:
            out.append(value)
    return out


def _shop_contacts(shop: dict) -> list[dict[str, str]]:
    """The merchant's own contact channels Shop lists (website, socials, contact page)."""
    out = []
    for contact in shop.get("contacts") or []:
        method, target = _clean(contact.get("method")), _clean(contact.get("methodTarget"))
        if target:
            out.append({"method": method or "link", "target": target})
    return out


async def _shop_merchant(client: BrowserClient, shopify_id: str, provider: str,
                         base: Optional[dict] = None) -> dict[str, Any]:
    """Build the merchant for a Shopify store id from Shop's backend. ``base`` fills in what Shop
    leaves blank (name, website, myshopify domain, country, a location) from the store's own
    Shopify metadata record."""
    base = base or {}
    data = await _shop_graphql(client, SHOP_QUERY % shopify_id)
    shop = (data.get("data") or {}).get("shopByShopifyId")
    if not isinstance(shop, dict):
        if not base.get("name"):
            raise PaymentLinkError("Shop has no store for this checkout (the id may be from a test or closed store)")
        shop = {}
    trader = shop.get("traderInformation") or {}
    address = trader.get("address") or {}
    business = shop.get("businessAddress") or {}
    website = (_clean(shop.get("websiteUrl")) or "").split("?")[0] or base.get("website")
    contacts = _shop_contacts(shop)
    # Shop lists the merchant's contact channels; some give a real email/phone here even when the
    # trader disclosure is empty. Trader info (a filed legal record) is preferred, then these.
    emails = _dedupe([_clean(trader.get("email")),
                      *(c["target"] for c in contacts if c["method"] == "email")])
    phones = _dedupe([_clean(trader.get("phone")) or _clean(business.get("phone")),
                      *(c["target"] for c in contacts if c["method"] == "phone")])
    links = _dedupe(c["target"] for c in contacts if c["target"].startswith("http"))
    merchant: dict[str, Any] = {
        "provider": provider, "account_type": "business", "link_type": "checkout",
        "name": _clean(shop.get("name")) or base.get("name"), "website": website,
        "myshopify_domain": _clean(shop.get("myshopifyDomain")) or base.get("myshopify_domain"),
        "shop_url": (_clean(shop.get("shareUrl")) or "").split("?")[0] or None,
        "email": emails[0] if emails else None,
        "phone": phones[0] if phones else None,
        "account_holder": _clean(trader.get("legalName")),
        "address": _clean(address.get("formatted")) or _clean(business.get("formatted")) or base.get("address"),
        "country": base.get("country"), "currency": base.get("currency"),
        "contacts": contacts,
    }
    host = urlsplit(merchant["website"] or "").hostname
    merchant["extra_entities"] = {k: v for k, v in {
        "email": emails,
        "phone": phones,
        "domain": [d for d in (host, merchant["myshopify_domain"]) if d],
        "url": _dedupe([website, merchant["shop_url"], *links]),
        "name": [merchant["account_holder"]] if merchant["account_holder"] else [],
    }.items() if v}
    return merchant


async def _shop_pay(link: str, client: BrowserClient) -> dict[str, Any]:
    """A Shop Pay checkout (shop.app/checkout/<id>/cn/<token>): the id is the store's Shopify id."""
    found = SHOP_CHECKOUT_RE.search(urlsplit(link).path)
    if not found:
        raise PaymentLinkError("Not a Shop Pay checkout link this can read")
    return await _shop_merchant(client, found.group(1), "Shop Pay")


async def _shopify_checkout(link: str, client: BrowserClient) -> dict[str, Any]:
    """A native Shopify checkout on the store's own domain (store.x.com/checkouts/cn/<token>).
    The URL has no store id, so the store's Shopify metadata record (/meta.json, not its web pages)
    gives the id, name and registered location; Shop's backend then adds the rest."""
    host = (urlsplit(link).hostname or "").lower()
    try:
        response = await client.get(f"https://{host}/meta.json")
    except RequestError as e:
        raise PaymentLinkError(f"{host} could not be reached: {e}") from None
    meta = _json(response) if response.status_code == 200 else None
    if not isinstance(meta, dict) or not meta.get("id"):
        raise PaymentLinkError(f"{host} doesn't look like a Shopify store")
    where = ", ".join(_clean(meta.get(k)) or "" for k in ("city", "province", "country") if _clean(meta.get(k)))
    base = {"name": _clean(meta.get("name")), "website": f"https://{host}",
            "myshopify_domain": _clean(meta.get("myshopify_domain")),
            "country": _clean(meta.get("country")), "currency": _clean(meta.get("currency")),
            "address": where or None}
    return await _shop_merchant(client, str(meta["id"]), "Shopify", base)


def is_person(m: dict[str, Any]) -> bool:
    return m.get("provider") in PEOPLE and m.get("account_type") not in ("business", "charity")


def merchant_entities(m: dict[str, Any]) -> dict[str, list[str]]:
    """The identifiers a merchant's details hold, by type (as a saved result lists them)."""
    website = m.get("website")
    host = urlsplit(website if "//" in str(website) else f"https://{website}").hostname if website else None
    found = {"email": m.get("email"), "phone": m.get("phone"), "url": website, "domain": host,
             "payment_link": m.get("link"), "site_id": m.get("account_id"), "username": m.get("username"),
             "name": m.get("name") if is_person(m) else None}
    entities = {kind: [value] for kind, value in found.items() if value}
    holder = m.get("account_holder")
    if holder and is_person(m) and holder not in entities.get("name", []):
        entities.setdefault("name", []).append(holder)
    # a reader (Shop Pay) that found several identifiers of one kind adds them all
    for kind, values in (m.get("extra_entities") or {}).items():
        bucket = entities.setdefault(kind, [])
        for value in values:
            if value and value not in bucket:
                bucket.append(value)
    return entities


async def lookup(link: str, client: BrowserClient) -> dict[str, Any]:
    """The saved result of a lookup: the merchant (``resolve``) and its identifiers."""
    merchant = await resolve(link, client)
    entities = merchant_entities(merchant)
    merchant.pop("extra_entities", None)   # its values are in entities now; don't save it raw
    return {**merchant, "kind": "person" if is_person(merchant) else "business", "entities": entities}


async def resolve(link: str, client: BrowserClient) -> dict[str, Any]:
    """The merchant behind a payment link (see the module's notes). Raises PaymentLinkError."""
    link = norm_payment_link(link) or ""
    host = (urlsplit(link).hostname or "").lower()
    if host == "checkout.stripe.com":
        merchant = await _stripe_checkout(link, client)
    elif host.endswith("stripe.com"):
        merchant = await _stripe_payment_link(link, client)
    elif host == "pay.sumup.com":
        merchant = await _sumup(link, client)
    elif host == "revolut.me":
        merchant = await _revolut(link, client)
    elif host == "pots.lydia.me":
        merchant = await _lydia(link, client)
    elif host == "send.monobank.ua":
        merchant = await _monobank(link, client)
    elif host in SHOP_PAY_HOSTS:
        merchant = await _shop_pay(link, client)
    elif SHOPIFY_CHECKOUT_RE.search(urlsplit(link).path):
        merchant = await _shopify_checkout(link, client)
    else:
        raise PaymentLinkError("Not a payment link this can read (Stripe, SumUp, Revolut, Lydia, "
                               "a monobank jar, or a Shop Pay or Shopify checkout)")
    extra = merchant.pop("extra_entities", None)
    merchant = {"link": link, **{k: v for k, v in merchant.items() if v not in (None, "", False)}}
    if extra:
        merchant["extra_entities"] = extra
    return merchant
