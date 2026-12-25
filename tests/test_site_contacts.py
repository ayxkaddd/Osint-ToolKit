"""Website contacts and payment links: what a site's pages say about who runs it, and who a
payment link pays. No network: pages are written here, the providers answered by a fake client."""
import asyncio
import base64
import json
from urllib.parse import quote
from uuid import UUID

import pytest

from services import payment_links, site_contacts
from services.entities import detect, extract_entities, norm_payment_link

SHOP = """<html><head><title>Jdoe Shop - handmade things</title>
<meta property="og:site_name" content="Jdoe Shop">
<meta name="generator" content="WordPress 6.4">
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Organization", "name": "Jdoe Trading GmbH",
 "email": "office@jdoe-shop.de", "telephone": "+49 30 901820",
 "address": {"@type": "PostalAddress", "streetAddress": "Hauptstr. 1", "postalCode": "10115", "addressLocality": "Berlin",
             "addressCountry": "DE"},
 "sameAs": ["https://www.instagram.com/jdoeshop/", "https://t.me/jdoe_shop"]}</script>
<script src="/static/app.js"></script>
<script async src="https://www.googletagmanager.com/gtag/js?id=G-AB12CD34EF"></script>
<script>gtag('config', 'G-AB12CD34EF'); fbq('init', '123456789012345'); ym(87654321, "init", {});</script>
</head><body>
<a href="mailto:hello@jdoe-shop.de?subject=Hi">Mail us</a>
<a href="/cdn-cgi/l/email-protection#{cf}">[email protected]</a>
<a href="tel:030 1234567">Call</a>
<a href="https://wa.me/4915123456789">WhatsApp</a>
<a href="https://twitter.com/intent/tweet?text=hi">Share</a>
<a href="https://www.facebook.com/sharer/sharer.php?u=x">Share</a>
<a href="https://www.tiktok.com/@jdoe.shop">TikTok</a>
<a href="https://buy.stripe.com/test_00g5kX1aB2cD">Pay now</a>
<a href="/kontakt">Kontakt</a> <a href="/impressum">Impressum</a> <a href="/blog/privacy-tips">Our privacy tips</a>
<a href="/steam-deck">Steam Deck</a> <a href="/shop/item/123">Item</a>
<p>Write to sales [at] jdoe-shop [dot] de, or test@gmail.com as in our example.</p>
<p>USt-IdNr.: DE 123456789 · Amtsgericht Berlin HRB 12345 B. We are private people.</p>
<p>Donate bitcoin: bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh</p>
</body></html>"""


def cloudflare(email: str, key: int = 0x42) -> str:
    return f"{key:02x}" + "".join(f"{ord(c) ^ key:02x}" for c in email)


def read(html: str = SHOP, url: str = "https://jdoe-shop.de/", domain: str = "jdoe-shop.de"):
    found = site_contacts.Found()
    site_contacts.read_page(html.replace("{cf}", cloudflare("orders@jdoe-shop.de")), url, domain, found)
    return found


def test_a_page_gives_its_contacts():
    found = read()
    assert set(found.emails) == {"hello@jdoe-shop.de", "orders@jdoe-shop.de", "office@jdoe-shop.de",
                                 "sales@jdoe-shop.de"}      # mailto, Cloudflare, schema.org, "[at] [dot]"; no examples
    # "030 1234567" read as a German number (the site is .de), schema.org's, WhatsApp's
    assert set(found.phones) == {"+49301234567", "+4930901820", "+4915123456789"}
    assert found.whatsapp == ["+4915123456789"]
    assert found.names == ["Jdoe Trading GmbH"] and found.titles[0] == "Jdoe Shop"
    assert found.addresses == ["Hauptstr. 1, 10115, Berlin, DE"]
    assert found.company == {"VAT": ["DE 123456789"], "Commercial register": ["HRB 12345 B"]}
    assert "WordPress 6.4" in found.platforms


def test_a_page_gives_the_accounts_it_links_to_not_share_buttons():
    accounts = read().accounts
    assert {(a["site"], a["name"], a["type"]) for a in accounts.values()} == {
        ("Instagram", "jdoeshop", "username"), ("Telegram", "jdoe_shop", "telegram_username"),
        ("TikTok", "jdoe.shop", "username")}
    assert accounts[("Instagram", "jdoeshop")]["url"] == "https://instagram.com/jdoeshop"


def test_a_page_gives_how_it_is_paid_and_its_owners_ids():
    found = read()
    assert found.payment_links == ["https://buy.stripe.com/test_00g5kX1aB2cD"]
    assert found.crypto == {"bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh": "crypto_btc"}
    assert set(found.site_ids) == {"G-AB12CD34EF", "fb-pixel-123456789012345", "ym-87654321"}
    assert found.scripts == ["https://jdoe-shop.de/static/app.js"]
    # a script's keys and IDs
    site_contacts.scan_ids("var k='pk_live_51JDOESHOP0000000TestKeyOnly123';ga('create','UA-1234567-3');"
                           "x='GTM-AB12CD';ads='ca-pub-1234567890123456'", found)
    assert found.stripe_keys == ["pk_live_51JDOESHOP0000000TestKeyOnly123"]
    assert {"UA-1234567", "GTM-AB12CD", "ca-pub-1234567890123456"} <= set(found.site_ids)
    assert payment_links.stripe_account_id(found.stripe_keys[0]) == "acct_1JDOESHOP0000000"


def test_the_pages_worth_reading():
    links = read().links
    # contact pages; not articles about privacy, not "steam" for "team", not a product deep down
    assert links == ["https://jdoe-shop.de/kontakt", "https://jdoe-shop.de/impressum"]
    assert site_contacts.page_rank("https://x.de/kontakt") < site_contacts.page_rank("https://x.de/checkout") \
        < site_contacts.page_rank("https://x.de/privacy")
    sitemap = "<urlset><url><loc>https://jdoe-shop.de/about-us</loc></url><url><loc>https://jdoe-shop.de/blog/contact-sport" \
              "</loc></url><url><loc>https://other.test/contact</loc></url><url><loc>https://jdoe-shop.de/logo.png</loc></url></urlset>"
    assert site_contacts.sitemap_pages(sitemap, "jdoe-shop.de") == ["https://jdoe-shop.de/about-us"]


class Answer:
    def __init__(self, status=200, body: object = "", url="", content_type="text/html"):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.url = url
        self.headers = {"content-type": content_type}


class FakeClient:
    """Answers by URL (the first key that the request's URL starts with); records the requests."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    async def get(self, url, headers=None):
        return await self.request("GET", url, headers=headers)

    async def request(self, method, url, headers=None, json=None, data=None, content=None):
        self.asked.append((method, url, data or json))
        for prefix, answer in self.answers.items():
            if url.startswith(prefix):
                return answer(method, url) if callable(answer) else answer
        return Answer(404, "not here", url)


def test_crawl_reads_the_homepage_then_the_contact_pages():
    client = FakeClient({
        "https://jdoe-shop.de/sitemap.xml": Answer(200, "<urlset><url><loc>https://jdoe-shop.de/faq</loc></url></urlset>"),
        "https://jdoe-shop.de/kontakt": Answer(200, "<p>Phone: +49 30 5555555</p>", "https://jdoe-shop.de/kontakt"),
        "https://jdoe-shop.de/impressum": Answer(200, "<p>Inhaber: Jane Doe</p>", "https://jdoe-shop.de/impressum"),
        "https://jdoe-shop.de/faq": Answer(200, "<p>FAQ</p>", "https://jdoe-shop.de/faq"),
        "https://jdoe-shop.de/static/app.js": Answer(200, "Stripe('pk_live_51JDOESHOP0000000TestKeyOnly123')"),
        "https://jdoe-shop.de/": Answer(200, SHOP.replace("{cf}", "00"), "https://jdoe-shop.de/"),
    })
    result = asyncio.run(site_contacts.crawl("www.jdoe-shop.de", client))
    assert [p.rsplit("/", 1)[-1] for p in result.pages] == ["", "kontakt", "impressum", "faq"]
    assert "+49305555555" in result.found.phones
    assert result.found.stripe_keys == ["pk_live_51JDOESHOP0000000TestKeyOnly123"]
    # only the site's own pages and scripts were asked for
    assert all(url.startswith("https://jdoe-shop.de/") for _, url, _ in client.asked)


def test_crawl_says_why_a_site_did_not_open():
    result = asyncio.run(site_contacts.crawl("gone.test", FakeClient({})))
    assert result.pages == [] and "HTTP 404" in result.problems[0]


# ---------------------------------------------------------------------------
# Payment links
# ---------------------------------------------------------------------------
def stripe_fragment(key: str) -> str:
    raw = bytes(b ^ 5 for b in json.dumps({"apiKey": key, "locale": "en"}).encode())
    return base64.b64encode(raw).decode().rstrip("=")


ACCOUNT = {"display_name": "Jdoe Trading", "support_email": "help@jdoe-shop.de", "support_phone": "+4930901820",
           "business_url": "https://jdoe-shop.de", "country": "DE", "statement_descriptor": "JDOE SHOP"}


def test_a_stripe_checkout_link_says_who_is_paid():
    link = f"https://checkout.stripe.com/g/pay/cs_live_a1B2c3#{stripe_fragment('pk_live_51ABCDEFGHIJKLMNOPxyz123456')}"
    assert payment_links.stripe_key_from_fragment(link.split("#")[1]) == "pk_live_51ABCDEFGHIJKLMNOPxyz123456"
    client = FakeClient({"https://api.stripe.com/v1/payment_pages/cs_live_a1B2c3/init": Answer(200, {
        "account_settings": ACCOUNT, "currency": "eur", "line_items": [{"name": "Gift card"}]})})
    merchant = asyncio.run(payment_links.resolve(link, client))
    assert merchant["name"] == "Jdoe Trading" and merchant["email"] == "help@jdoe-shop.de"
    assert merchant["phone"] == "+4930901820" and merchant["statement_descriptor"] == "JDOE SHOP"
    # the currency is the one Stripe shows the visitor, not the merchant's
    assert merchant["product"] == "Gift card" and "currency" not in merchant
    method, _, sent = client.asked[0]
    assert method == "POST" and sent["key"] == "pk_live_51ABCDEFGHIJKLMNOPxyz123456"
    entities = payment_links.merchant_entities(merchant)
    assert entities["email"] == ["help@jdoe-shop.de"] and entities["domain"] == ["jdoe-shop.de"]


def test_a_stripe_checkout_a_platform_takes_for_a_business_says_which_business():
    # Stripe Connect: the key is the platform's; without the business's account Stripe
    # answers that the checkout doesn't exist
    key = "pk_live_51ABCDEFGHIJKLMNOPxyz123456"
    raw = bytes(b ^ 5 for b in json.dumps({"apiKey": key, "stripeAccount": "acct_1JDOESHOP0000000"}).encode())
    link = f"https://checkout.stripe.com/c/pay/cs_live_a1B2c3#{quote(base64.b64encode(raw).decode())}"
    client = FakeClient({"https://api.stripe.com/v1/payment_pages/cs_live_a1B2c3/init": Answer(200, {
        "account_settings": {k: v for k, v in ACCOUNT.items() if k != "account_id"}})})
    merchant = asyncio.run(payment_links.resolve(link, client))
    sent = client.asked[0][2]
    assert sent["key"] == key and sent["_stripe_account"] == "acct_1JDOESHOP0000000"
    assert merchant["email"] == "help@jdoe-shop.de" and merchant["account_id"] == "acct_1JDOESHOP0000000"
    # a shop's own checkout sends no account
    asyncio.run(payment_links.resolve(f"https://checkout.stripe.com/c/pay/cs_live_a1B2c3#{stripe_fragment(key)}", client))
    assert "_stripe_account" not in client.asked[1][2]


def test_a_stripe_checkout_that_ended_or_lost_its_key_says_so():
    ended = FakeClient({"https://api.stripe.com/": Answer(400, {"error": {"message": "This Checkout Session is no longer active."}})})
    link = f"https://checkout.stripe.com/c/pay/cs_live_old#{stripe_fragment('pk_live_51ABCDEFGHIJKLMNOPxyz123456')}"
    with pytest.raises(payment_links.PaymentLinkError, match="has ended"):
        asyncio.run(payment_links.resolve(link, ended))
    with pytest.raises(payment_links.PaymentLinkError, match="#"):
        asyncio.run(payment_links.resolve("https://checkout.stripe.com/c/pay/cs_live_old", ended))


def test_a_stripe_payment_link_opens_a_session_like_a_visitor():
    # what the link's page asks: the link's key and account, then a session (as for any visitor)
    client = FakeClient({"https://merchant-ui-api.stripe.com/payment-links/abc123def": lambda method, url: (
        Answer(200, {"key": "pk_live_51ABCDEFGHIJKLMNOPxyz123456", "id": "plink_1Abc23", "stripe_account": None,
                     "merchant": "acct_1ABCDEFGHIJKLMNO"}) if method == "GET" else
        Answer(200, {"session_id": "cs_live_new1", "account_settings": ACCOUNT, "currency": "uah"}))})
    merchant = asyncio.run(payment_links.resolve("buy.stripe.com/abc123def", client))
    assert merchant["email"] == "help@jdoe-shop.de" and merchant["account_id"] == "acct_1ABCDEFGHIJKLMNO"
    assert [m for m, _, _ in client.asked] == ["GET", "POST"]
    # the currency is the visitor's (Stripe converts prices), not the merchant's
    assert "currency" not in merchant
    gone = FakeClient({})
    with pytest.raises(payment_links.PaymentLinkError, match="no such payment link"):
        asyncio.run(payment_links.resolve("https://buy.stripe.com/abc123def", gone))


def sumup_page(props: dict) -> str:
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": props}})}</script></html>'


def test_sumup_reads_the_merchant_from_the_page():
    # the page names the merchant; the lookup only reads it (one GET, nothing started)
    reusable = FakeClient({"https://pay.sumup.com/b2c/QXYZ1234": Answer(200, sumup_page({"token": {
        "code": "QXYZ1234", "type": "VARIABLE_AMOUNT", "active": True, "merchantName": "Jdoe Bakery",
        "merchantCode": "MC123", "description": "Donate here", "currency": "EUR", "country": "DE", "minAmount": 100}}))})
    merchant = asyncio.run(payment_links.resolve("pay.sumup.com/b2c/QXYZ1234", reusable))
    assert merchant["name"] == "Jdoe Bakery" and merchant["merchant_code"] == "MC123" and merchant["country"] == "DE"
    assert merchant["link_type"] == "reusable, any amount" and "amount" not in merchant
    assert "note" not in merchant and [m for m, _, _ in reusable.asked] == ["GET"]
    # a one-checkout link: its amount, read from the page
    bread = FakeClient({"https://pay.sumup.com/b2c/QCHK5678": Answer(200, sumup_page({
        "checkout": {"id": "0f8fad5b-d9cb-469f-a165-70867728950e", "amount": 12.5, "currency": "EUR",
                     "description": "Bread"},
        "merchant": {"merchant_name": "Jdoe Bakery", "merchant_code": "MC123"}}))})
    merchant = asyncio.run(payment_links.resolve("pay.sumup.com/b2c/QCHK5678", bread))
    assert merchant["name"] == "Jdoe Bakery" and merchant["amount"] == "12.5" and "email" not in merchant
    assert [m for m, _, _ in bread.asked] == ["GET"]
    # a fixed-amount reusable link: the amount is in pence on the page (400 is 4.00)
    fixed = FakeClient({"https://pay.sumup.com/b2c/QFIX0000": Answer(200, sumup_page({"token": {
        "type": "FIXED_AMOUNT", "active": True, "merchantName": "Jdoe School", "amount": 400, "currency": "GBP"}}))})
    ticket = asyncio.run(payment_links.resolve("https://pay.sumup.com/r/s/QFIX0000", fixed))
    assert ticket["amount"] == "4.00" and ticket["link_type"] == "reusable, fixed amount"
    # an inactive link says so
    closed = FakeClient({"https://pay.sumup.com/b2c/QOLD0000": Answer(200, sumup_page({
        "flow": "inactive", "token": {"active": False, "merchantName": "Jdoe Bakery", "type": "FIXED_AMOUNT"}}))})
    assert asyncio.run(payment_links.resolve("pay.sumup.com/b2c/QOLD0000", closed))["closed"] is True


REVOLUT_PROFILE = {"firstName": "John", "lastName": "Doe", "country": "LT", "username": "jdoe", "baseCurrency": "EUR",
                   "plan": "METAL", "paymentMethods": ["revolut", "card", "bank_transfer"]}


def test_a_revolut_profile_gives_the_person_and_the_bank_details_a_payer_gets():
    client = FakeClient({
        "https://revolut.me/api/web-profile/jdoe/profile-type": Answer(200, {"profileType": "INDIVIDUAL"}),
        "https://revolut.me/api/web-profile/jdoe/bank-transfer/details?currency=EUR": Answer(200, {
            "beneficiaryName": "John Doe", "reference": "ABC123",
            "local": {"type": "LOCAL", "currency": "EUR", "fields": [{"title": "IBAN", "value": "LT12 3250 0123 4567 8901"},
                                                                     {"title": "BIC", "value": "REVOLT21"}]}}),
        "https://revolut.me/api/web-profile/jdoe": Answer(200, REVOLUT_PROFILE),
    })
    revolut = asyncio.run(payment_links.lookup("https://revolut.me/@jdoe", client))
    assert revolut["name"] == "John Doe" and revolut["country"] == "LT" and revolut["username"] == "jdoe"
    assert revolut["account_type"] == "personal" and revolut["plan"] == "METAL" and revolut["kind"] == "person"
    assert revolut["account_holder"] == "John Doe" and revolut["iban"] == "LT1232500123456789 01".replace(" ", "")
    assert revolut["bank_accounts"][0]["fields"][1] == ["BIC", "REVOLT21"]
    assert revolut["entities"]["name"] == ["John Doe"] and revolut["entities"]["username"] == ["jdoe"]
    # every call was a read
    assert {m for m, _, _ in client.asked} == {"GET"}


def test_a_revolut_business_and_the_links_people_make():
    business = FakeClient({
        "https://revolut.me/api/web-profile/jdoeshop/profile-type": Answer(200, {"profileType": "BUSINESS"}),
        "https://revolut.me/api/web-profile/jdoeshop": Answer(200, {**REVOLUT_PROFILE, "paymentMethods": ["card"]})})
    shop = asyncio.run(payment_links.lookup("revolut.me/jdoeshop", business))
    # a business's name isn't a person's, and no bank details were asked for (not offered)
    assert shop["kind"] == "business" and "name" not in shop["entities"]
    assert not any("bank-transfer" in url for _, url, _ in business.asked)
    request = FakeClient({"https://revolut.me/api/money-request/AbC123": Answer(200, {
        "id": "1", "state": "ACTIVE", "amount": 2550, "currency": "EUR", "comment": "Concert tickets",
        "requester": {"id": "9", "country": "LT", "firstName": "Jane", "lastName": "Roe", "referralCode": "x"}})})
    asked = asyncio.run(payment_links.lookup("https://revolut.me/r/AbC123", request))
    assert asked["name"] == "Jane Roe" and asked["amount"] == "25.50 EUR" and asked["link_type"] == "money request"
    assert asked["description"] == "Concert tickets" and asked["status"] == "active"
    transfer = FakeClient({
        "https://revolut.me/api/transfer-link/XyZ987": Answer(200, {
            "id": "2", "state": "ACTIVE", "code": "XyZ987", "receiveUrl": "", "amount": 1000, "currency": "GBP",
            "owner": {"id": "3", "firstName": "John", "lastName": "Doe", "country": "GB", "username": "jdoe"}}),
        "https://revolut.me/api/web-profile/jdoe/profile-type": Answer(200, {"profileType": "INDIVIDUAL"}),
        "https://revolut.me/api/web-profile/jdoe": Answer(200, {**REVOLUT_PROFILE, "paymentMethods": []})})
    sent = asyncio.run(payment_links.lookup("revolut.me/p/XyZ987", transfer))
    assert sent["name"] == "John Doe" and sent["username"] == "jdoe" and sent["link_type"] == "transfer link"
    with pytest.raises(payment_links.PaymentLinkError, match="No Revolut profile"):
        asyncio.run(payment_links.resolve("revolut.me/nobody", FakeClient({})))


def test_a_monobank_jar_gives_its_owner():
    client = FakeClient({
        "https://send.monobank.ua/api/handler": Answer(200, {
            "clientType": "jar", "name": "На дрон", "ownerName": "Іван Петренко", "description": "Збираємо на дрон",
            "jarAmount": 1234550, "jarGoal": 5000000, "currency": "980", "jarStatus": "ACTIVE",
            "extJarId": "LongJarId123", "avatar": "https://icons.monobank.com.ua/x.png"}),
        "https://api.monobank.ua/bank/jar/LongJarId123": Answer(200, {"jarId": "Jr7Kx9Qm21", "closed": False})})
    jar = asyncio.run(payment_links.lookup("https://send.monobank.ua/jar/Jr7Kx9Qm21", client))
    assert jar["name"] == "Іван Петренко" and jar["product"] == "На дрон" and jar["currency"] == "UAH"
    assert jar["amount"] == "12 345.50" and jar["goal"] == "50 000.00" and "closed" not in jar
    assert jar["kind"] == "person" and jar["entities"]["name"] == ["Іван Петренко"]
    assert client.asked[0][2] == {"c": "hello", "clientId": "Jr7Kx9Qm21", "Pc": "random"}
    # a charity's jar is the charity's, not a person's
    charity = FakeClient({"https://send.monobank.ua/api/handler": Answer(200, {
        "name": "Медевак", "ownerName": "Благодійний фонд", "blago": True, "jarStatus": "CLOSED", "currency": "980"})})
    fund = asyncio.run(payment_links.lookup("send.monobank.ua/jar/44tvM9EUr5", charity))
    assert fund["kind"] == "business" and fund["account_type"] == "charity" and fund["closed"] is True
    with pytest.raises(payment_links.PaymentLinkError, match="no jar"):
        asyncio.run(payment_links.resolve("send.monobank.ua/jar/zzqNotReal1", FakeClient({
            "https://send.monobank.ua/api/handler": Answer(200, {"errCode": "FIND_NOT_FOUND", "errText": "Not found"})})))


def test_lydia():
    client = FakeClient({"https://pots.lydia.me/collect/moneypotdata?slug=jdoe-pot": Answer(200, {
        "collector_name": "John Doe", "title": "Birthday", "collectIban": "FR76 3000 6000 0112 3456 7890 189",
        "collectBic": "AGRIFRPP", "total_collected": 120})})
    lydia = asyncio.run(payment_links.resolve("https://pots.lydia.me/collect/pots?id=jdoe-pot", client))
    assert lydia["iban"] == "FR7630006000011234567890189" and lydia["country"] == "FR" and lydia["amount"] == "120"
    # a person, named as an identifier (a business's name is not a person's)
    assert payment_links.merchant_entities(lydia)["name"] == ["John Doe"]


def test_a_sites_stripe_key_gives_the_business_not_the_contacts():
    client = FakeClient({"https://api.stripe.com/v1/elements/sessions": Answer(200, {
        "account_id": "acct_1JDOESHOP0000000", "business_name": "Jdoe Shop GmbH", "merchant_country": "DE",
        "merchant_currency": "eur", "merchant_category_code": "5734"})})
    account = asyncio.run(payment_links.stripe_account("pk_live_51JDOESHOP0000000TestKeyOnly123", client,
                                                       "https://tracefind.info"))
    assert account == {"provider": "Stripe", "account_id": "acct_1JDOESHOP0000000", "name": "Jdoe Shop GmbH",
                       "country": "DE", "currency": "EUR", "category": "Computer software stores (5734)", "logo": None}
    assert client.asked[0][0] == "GET"        # nothing created


# ---------------------------------------------------------------------------
# Payment links and site IDs as identifiers
# ---------------------------------------------------------------------------
def test_payment_links_are_found_wherever_they_are_written():
    found = {e.value: e.type for e, _ in extract_entities({"text": (
        "pay https://checkout.stripe.com/c/pay/cs_live_A1#fidXYZ or revolut.me/john.doe. "
        "or https://checkout.stripe.com/g/pay/cs_live_B2#fid%2FAB%3D "
        "Docs: https://stripe.com/docs")}, "telegram")}
    assert found["https://checkout.stripe.com/c/pay/cs_live_A1#fidXYZ"] == "payment_link"
    # Stripe's checkout links come as /c/pay/ and /g/pay/
    assert found["https://checkout.stripe.com/g/pay/cs_live_B2#fid%2FAB%3D"] == "payment_link"
    assert found["https://revolut.me/john.doe"] == "payment_link"
    assert found["https://stripe.com/docs"] == "url"
    assert [(e.type, e.value) for e in detect("UA-1234567-2")] == [("site_id", "UA-1234567")]
    assert detect("buy.stripe.com/abc123def")[0].type == "payment_link"
    # Revolut's other links, monobank jars; a jar's help page is not one
    for link in ("https://pay.sumup.com/r/s/QZX8KD4M", "pay.sumup.com/r/QZX8KD4M",
                 "https://pots.lydia.me/collect/pots?id=12345-example", "https://revolut.me/r/AbC123", "revolut.me/p/XyZ987", "revolut.me/splitbill/abc123",
                 "revolut.me/jdoe/pocket/x1y2", "https://send.monobank.ua/jar/Jr7Kx9Qm21", "send.monobank.ua/Jr7Kx9Qm21"):
        assert detect(link)[0].type == "payment_link", link
    assert all(e.type != "payment_link" for e in detect("send.monobank.ua/owner.html"))
    text = {e.value: e.type for e, _ in extract_entities({"text": "Банка: https://send.monobank.ua/jar/Kp3Mn7Rx92 дякую"}, "telegram")}
    assert text["https://send.monobank.ua/jar/Kp3Mn7Rx92"] == "payment_link"


STRIPE_SESSION = Answer(200, {"account_id": "acct_1JDOESHOP0000000", "business_name": "Jdoe Trading",
                              "merchant_country": "DE", "merchant_currency": "eur", "merchant_category_code": "5691"})


def test_the_lookup_is_saved_as_the_site_its_accounts_and_payments():
    profile = '<script type="application/ld+json">{"@type": "ProfilePage", "mainEntity": {"@type": "Person", ' \
              '"name": "Jdoe Shop", "description": "Handmade in Berlin"}}</script>'
    client = FakeClient({
        "https://jdoe-shop.de/static/app.js": Answer(200, "Stripe('pk_live_51JDOESHOP0000000TestKeyOnly123')"),
        "https://jdoe-shop.de/": Answer(200, SHOP.replace("{cf}", "00"), "https://jdoe-shop.de/"),
        "https://api.stripe.com/v1/elements/sessions": STRIPE_SESSION,
        "https://instagram.com/jdoeshop": Answer(200, profile),
        "https://merchant-ui-api.stripe.com/payment-links/test_00g5kX1aB2cD": lambda method, url: (
            Answer(200, {"key": "pk_live_51ABCDEFGHIJKLMNOPxyz123456", "id": "plink_1Abc23"}) if method == "GET"
            else Answer(200, {"account_settings": ACCOUNT})),
    })
    result = asyncio.run(site_contacts.lookup("jdoe-shop.de", client))
    assert result["host"] == "jdoe-shop.de" and result["pages"][0] == "/"
    site = result["site"]
    assert {e["email"] for e in site["emails"]} >= {"hello@jdoe-shop.de", "office@jdoe-shop.de"}
    assert {"page": "/", "phone": "+4915123456789", "whatsapp": True} in site["phones"]
    assert site["entities"]["site_id"][0] == "acct_1JDOESHOP0000000" and "G-AB12CD34EF" in site["entities"]["site_id"]
    assert result["stripe_accounts"][0]["name"] == "Jdoe Trading"
    instagram = next(a for a in result["accounts"] if a["site"] == "Instagram")
    assert instagram["profile"]["name"] == "Jdoe Shop" and instagram["entities"]["username"][0] == "jdoeshop"
    # the payment link on the site was read: its merchant, with its contacts
    assert result["merchants"][0]["email"] == "help@jdoe-shop.de" and result["merchants"][0]["kind"] == "business"


def test_a_sites_own_addresses_are_kept():
    result = {"domain": "jdoe-shop.de", "host": "jdoe-shop.de", "site": {"entities": {
        "email": ["support@jdoe-shop.de", "support@other.test"]}}}
    emails = {e.value for e, _ in extract_entities(result, "website") if e.type == "email"}
    # support@ elsewhere is boilerplate; on the site it is about, its contact
    assert emails == {"support@jdoe-shop.de"}


def _site(domain, site_ids, accounts=()):
    return {"domain": domain, "host": domain, "url": f"https://{domain}/", "pages": ["/"], "problems": [],
            "site": {"name": domain.split(".")[0].title(), "emails": [{"email": f"office@{domain}", "page": "/"}],
                     "entities": {"email": [f"office@{domain}"], "domain": [domain], "site_id": list(site_ids)}},
            "accounts": list(accounts), "merchants": [],
            "stripe_accounts": [{"provider": "Stripe", "account_id": i, "name": "Jdoe Trading", "country": "DE",
                                 "entities": {"site_id": [i]}} for i in site_ids if i.startswith("acct_")]}


def test_the_website_module_on_the_graph(client, investigation):
    from services.investigation_service import investigation_service
    save = lambda service, method, params, result: investigation_service.save_investigation_result(  # noqa: E731
        UUID(investigation), service, method, params, result)
    instagram = {"site": "Instagram", "name": "jdoeshop", "type": "username", "url": "https://instagram.com/jdoeshop",
                 "profile": {"name": "Jdoe Shop"}, "picture": "https://cdn.test/p.jpg",
                 "entities": {"username": ["jdoeshop"]}}
    save("website", "lookup_website", {"domain": "jdoe-shop.de"}, _site("jdoe-shop.de", ["acct_1JDOESHOP0000000"], [instagram]))
    save("website", "lookup_website", {"domain": "jdoe-store.de"}, _site("jdoe-store.de", ["acct_1JDOESHOP0000000"]))
    link = "https://checkout.stripe.com/c/pay/cs_live_x#fidabc"
    save("payment_link", "lookup_payment_link", {"link": link},
         {"provider": "Stripe", "link": link, "name": "Jdoe Trading", "email": "help@jdoe-shop.de", "kind": "business",
          "account_id": "acct_1JDOESHOP0000000",
          "entities": {"email": ["help@jdoe-shop.de"], "site_id": ["acct_1JDOESHOP0000000"], "payment_link": [link]}})
    nodes = {n["id"]: n for n in client.get(f"/api/investigations/{investigation}/graph").json()["nodes"]}
    account = nodes["c:account:instagram:jdoeshop"]
    assert account["card"] == "account" and account["picture"] == "https://cdn.test/p.jpg"
    assert nodes["c:record:website:jdoe-shop.de"]["card"] == "record"
    # the sites' Stripe account and the checkout's merchant are one card
    stripe = nodes["c:registration:stripe:acct_1JDOESHOP0000000"]
    assert stripe["found_by"] == 3
    # two sites and a checkout on one Stripe account: a strong link
    assert client.get(f"/api/investigations/{investigation}/graph/node",
                      params={"node": "e:site_id:acct_1JDOESHOP0000000"}).json()["link"]["level"] == "strong"


def test_the_modules_pages_and_their_answers(client, investigation, monkeypatch):
    for page in ("/website", "/payment"):
        assert client.get(page).status_code == 200
    assert client.get("/api/website/contacts", params={"domain": "not a domain"}).status_code == 422
    answer = client.get("/api/payment/link", params={"link": "https://example.com/pay"})
    assert answer.status_code == 422 and "Not a payment link" in answer.json()["detail"]

    async def site(domain, client):
        return _site(domain, []) if domain == "jdoe-shop.de" else {"domain": domain, "pages": [], "problems": ["HTTP 503"]}

    async def ended(link, client):
        raise payment_links.PaymentLinkError("This checkout has ended")
    monkeypatch.setattr(site_contacts, "lookup", site)
    monkeypatch.setattr(payment_links, "lookup", ended)
    # an address on the site is its domain; saved to the case being recorded
    client.post("/api/investigations/set", data={"investigation_id": investigation})
    answer = client.get("/api/website/contacts", params={"domain": "https://www.jdoe-shop.de/contact"})
    assert answer.status_code == 200 and answer.json()["host"] == "jdoe-shop.de"
    assert answer.headers.get("x-investigation-result-id")
    answer = client.get("/api/website/contacts", params={"domain": "down.test"})
    assert answer.status_code == 502 and "HTTP 503" in answer.json()["detail"]
    answer = client.get("/api/payment/link", params={"link": "https://checkout.stripe.com/c/pay/cs_live_x#fid"})
    assert answer.status_code == 422 and answer.json()["detail"] == "This checkout has ended"
    # both can run as background lookups and pivots
    from services.module_registry import modules_for
    assert "website" in [m.id for m in modules_for("domain")] and [m.id for m in modules_for("payment_link")] == ["payment_link"]


def test_a_linked_account_is_read_as_username_search_reads_a_profile():
    page = """<html><head><script type="application/ld+json">{"@context": "https://schema.org", "@type": "ProfilePage",
      "mainEntity": {"@type": "Person", "name": "Jane Doe", "alternateName": "jdoeshop",
                     "description": "Owner of jdoe-shop.de - write to jane@jdoe-mail.test",
                     "image": "https://cdn.social.test/u/jdoeshop.jpg",
                     "sameAs": ["https://github.com/janedoe-dev", "https://social.test/about"]}}</script></head></html>"""
    client = FakeClient({"https://social.test/jdoeshop": Answer(200, page, "https://social.test/jdoeshop"),
                         "https://social.test/nobody": Answer(404)})
    account = {"site": "Social", "name": "jdoeshop", "type": "username", "url": "https://social.test/jdoeshop"}
    gone = {**account, "name": "nobody", "url": "https://social.test/nobody"}
    read, missing = asyncio.run(site_contacts.read_accounts([account, gone], client))
    assert missing is None
    assert read["profile"]["name"] == "Jane Doe" and read["picture"] == "https://cdn.social.test/u/jdoeshop.jpg"
    assert read["entities"]["email"] == ["jane@jdoe-mail.test"]
    assert "https://github.com/janedoe-dev" in read["entities"]["url"]
    # the account itself and the site's own pages are not identifiers found on it
    assert "jdoeshop" not in read["entities"].get("username", [])
    assert "https://social.test/about" not in read["entities"].get("url", [])


# ---------------------------------------------------------------------------
# Shop Pay (Shopify) — read from Shop's own backend, not the store's website
# ---------------------------------------------------------------------------
class ShopFake:
    """Answers server.shop.app/graphql with a queued list of (status, body); records the bodies sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.sent = []

    async def request(self, method, url, headers=None, json=None, data=None, content=None):
        assert method == "POST" and url == payment_links.SHOP_GRAPHQL
        self.sent.append(content)
        status, body = self.responses[min(len(self.sent) - 1, len(self.responses) - 1)]
        return Answer(status, body)


SLOW = {"data": None, "errors": [{"message": "Slow down there partner."}]}
TRADER_SHOP = {"data": {"shopByShopifyId": {
    "name": "Snug", "shopifyId": "123", "myshopifyDomain": "snug-eu.myshopify.com",
    "websiteUrl": "https://snug.eu?utm_source=shop_app", "shareUrl": "https://shop.com/m/snug?utm_source=shop_app",
    "contacts": [{"method": "web", "methodTarget": "https://snug.eu?utm_source=shop_app"},
                 {"method": "instagram", "methodTarget": "https://instagram.com/snug"}],
    "businessAddress": None,
    "traderInformation": {"legalName": "Snug GmbH", "email": "hallo@snug.eu", "phone": "+49301234567",
                          "address": {"formatted": "Berliner Str. 1, 10115 Berlin, Germany", "phone": None}}}}}
SOCIALS_ONLY = {"data": {"shopByShopifyId": {
    "name": "Medik8", "shopifyId": "48630366360", "myshopifyDomain": "medik8skin.myshopify.com",
    "websiteUrl": "https://www.medik8.com?utm_source=shop_app", "shareUrl": "https://shop.com/m/medik8",
    "contacts": [{"method": "facebook", "methodTarget": "https://www.facebook.com/OfficialMedik8"}],
    "businessAddress": None, "traderInformation": None}}}


def test_a_shop_pay_checkout_link_is_canonicalised_to_the_store_id():
    raw = "https://shop.app/checkout/48630366360/cn/AbCdEfGhIjk/en-gb/shoppay_login?_mcs=3s.AMP&tracking_unique=c24"
    assert norm_payment_link(raw) == "https://shop.app/checkout/48630366360/cn/AbCdEfGhIjk"
    assert [e.type for e in detect(raw)][0] == "payment_link"
    assert payment_links.provider(norm_payment_link(raw)) == "Shop Pay"


def test_shop_pay_reads_the_merchant_from_shops_backend_not_the_website():
    client = ShopFake((200, TRADER_SHOP))
    merchant = asyncio.run(payment_links.lookup("https://shop.app/checkout/123/cn/ABC", client))
    assert '123' in client.sent[0]            # it asked Shop by the id from the URL
    assert merchant["provider"] == "Shop Pay" and merchant["kind"] == "business"
    assert merchant["name"] == "Snug" and merchant["account_holder"] == "Snug GmbH"
    assert merchant["email"] == "hallo@snug.eu" and merchant["phone"] == "+49301234567"
    assert merchant["website"] == "https://snug.eu" and merchant["myshopify_domain"] == "snug-eu.myshopify.com"
    assert merchant["address"].startswith("Berliner Str")
    entities = merchant["entities"]
    assert entities["email"] == ["hallo@snug.eu"] and entities["phone"] == ["+49301234567"]
    assert entities["name"] == ["Snug GmbH"]
    assert set(entities["domain"]) == {"snug.eu", "snug-eu.myshopify.com"}
    assert "https://instagram.com/snug" in entities["url"] and "extra_entities" not in merchant


def test_shop_pay_without_trader_info_still_gives_the_store_and_its_socials():
    client = ShopFake((200, SOCIALS_ONLY))
    merchant = asyncio.run(payment_links.lookup("https://shop.app/checkout/48630366360/cn/ABC", client))
    assert merchant["name"] == "Medik8" and "email" not in merchant and "phone" not in merchant
    assert merchant["website"] == "https://www.medik8.com"
    assert "https://www.facebook.com/OfficialMedik8" in merchant["entities"]["url"]
    assert merchant["entities"]["domain"] == ["www.medik8.com", "medik8skin.myshopify.com"]


def test_shop_pay_rotates_past_the_rate_limit_then_succeeds():
    client = ShopFake((429, SLOW), (200, SLOW), (200, TRADER_SHOP))
    merchant = asyncio.run(payment_links.lookup("https://shop.app/checkout/123/cn/ABC", client))
    assert len(client.sent) == 3 and merchant["email"] == "hallo@snug.eu"


def test_shop_pay_that_stays_rate_limited_says_to_use_proxies():
    client = ShopFake((429, SLOW))
    with pytest.raises(payment_links.PaymentLinkError, match="rate limiting"):
        asyncio.run(payment_links.resolve("https://shop.app/checkout/123/cn/ABC", client))
    assert len(client.sent) == payment_links.SHOP_TRIES


def test_shop_pay_unknown_store_is_an_error():
    client = ShopFake((200, {"data": {"shopByShopifyId": None}}))
    with pytest.raises(payment_links.PaymentLinkError, match="no store"):
        asyncio.run(payment_links.resolve("https://shop.app/checkout/999/cn/ABC", client))


def test_a_shop_pay_link_found_on_a_site_is_not_crawled_into():
    # shop.app is deliberately out of QUIET_PAYMENTS so the website crawler never recurses into it
    assert "shop.app" not in site_contacts.QUIET_PAYMENTS


class ShopifyStoreFake:
    """A native Shopify store: answers GET /meta.json and the Shop GraphQL POST."""

    def __init__(self, meta, shop_body):
        self.meta, self.shop_body, self.calls = meta, shop_body, []

    async def get(self, url, headers=None):
        self.calls.append(("GET", url))
        return Answer(200, self.meta) if url.endswith("/meta.json") else Answer(404, "")

    async def request(self, method, url, headers=None, json=None, data=None, content=None):
        self.calls.append((method, url))
        assert url == payment_links.SHOP_GRAPHQL
        return Answer(200, self.shop_body)


ZEBRA_META = {"id": 94941708569, "name": "Zebra Technologies", "city": "Wheeling", "province": "Illinois",
              "country": "US", "currency": "USD", "myshopify_domain": "357pvr-wg.myshopify.com"}
ZEBRA_SHOP = {"data": {"shopByShopifyId": {
    "name": "Zebra Technologies", "myshopifyDomain": "357pvr-wg.myshopify.com",
    "websiteUrl": "https://store.zebra.com?utm_source=shop_app", "shareUrl": "https://shop.com/m/x",
    "contacts": [{"method": "web", "methodTarget": "https://store.zebra.com?utm_source=shop_app"}],
    "businessAddress": None, "traderInformation": None}}}


def test_a_native_shopify_checkout_on_the_store_domain_is_canonicalised():
    raw = "https://store.zebra.com/checkouts/cn/AbCdEfGh1234567890abcdEF/en-us?_r=AQAB_XzB62"
    assert norm_payment_link(raw) == "https://store.zebra.com/checkouts/cn/AbCdEfGh1234567890abcdEF"
    assert [e.type for e in detect(raw)][0] == "payment_link"


def test_a_native_shopify_checkout_reads_the_store_via_its_metadata_then_shop():
    client = ShopifyStoreFake(ZEBRA_META, ZEBRA_SHOP)
    merchant = asyncio.run(payment_links.lookup("https://store.zebra.com/checkouts/cn/ABC", client))
    assert any(c[1].endswith("/meta.json") for c in client.calls)       # the store's metadata record
    assert client.calls[-1][1] == payment_links.SHOP_GRAPHQL             # then Shop's backend
    assert merchant["provider"] == "Shopify" and merchant["name"] == "Zebra Technologies"
    assert merchant["website"] == "https://store.zebra.com" and merchant["country"] == "US"
    assert merchant["address"] == "Wheeling, Illinois, US" and merchant["currency"] == "USD"
    assert "email" not in merchant and "phone" not in merchant           # a US store with no trader info
    assert set(merchant["entities"]["domain"]) == {"store.zebra.com", "357pvr-wg.myshopify.com"}


def test_a_native_checkout_with_trader_info_gives_email_and_phone():
    meta = {"id": 1, "name": "Snug", "country": "DE", "myshopify_domain": "snug.myshopify.com"}
    client = ShopifyStoreFake(meta, TRADER_SHOP)
    merchant = asyncio.run(payment_links.lookup("https://shop.snug.eu/checkouts/cn/ABC", client))
    assert merchant["email"] == "hallo@snug.eu" and merchant["phone"] == "+49301234567"
    assert merchant["account_holder"] == "Snug GmbH"


def test_a_native_checkout_still_reports_when_shop_has_no_record():
    client = ShopifyStoreFake(ZEBRA_META, {"data": {"shopByShopifyId": None}})
    merchant = asyncio.run(payment_links.lookup("https://store.zebra.com/checkouts/cn/ABC", client))
    assert merchant["name"] == "Zebra Technologies" and merchant["country"] == "US"


def test_a_non_shopify_checkout_domain_is_rejected():
    class NotShopify:
        async def get(self, url, headers=None):
            return Answer(200, {"ok": True})   # no "id": not a Shopify meta.json
        async def request(self, *a, **k):
            raise AssertionError("must not reach Shop for a non-Shopify store")
    with pytest.raises(payment_links.PaymentLinkError, match="Shopify store"):
        asyncio.run(payment_links.resolve("https://example.com/checkouts/cn/ABC", NotShopify()))


CONTACTS_SHOP = {"data": {"shopByShopifyId": {
    "name": "paigh", "myshopifyDomain": "paigh.myshopify.com", "websiteUrl": "https://paigh.com?utm_source=shop_app",
    "shareUrl": "https://shop.com/m/x", "businessAddress": None, "traderInformation": None,
    "contacts": [{"method": "email", "methodTarget": "support@paigh.com"},
                 {"method": "phone", "methodTarget": "+494012345"},
                 {"method": "instagram", "methodTarget": "https://instagram.com/paigh/"}]}}}


def test_shop_reads_email_and_phone_from_the_contact_list_when_trader_info_is_empty():
    client = ShopFake((200, CONTACTS_SHOP))
    merchant = asyncio.run(payment_links.lookup("https://shop.app/checkout/5/cn/ABC", client))
    assert merchant["email"] == "support@paigh.com" and merchant["phone"] == "+494012345"
    assert merchant["entities"]["email"] == ["support@paigh.com"]
    assert merchant["entities"]["phone"] == ["+494012345"]
    # the email/phone channels are not dumped into the url/links list
    assert merchant["entities"]["url"] == ["https://paigh.com", "https://shop.com/m/x", "https://instagram.com/paigh/"]
    assert "support@paigh.com" not in merchant["entities"]["url"]
