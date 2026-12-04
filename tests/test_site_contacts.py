"""Website contacts and payment links: what a site's pages say about who runs it, and who a
payment link pays. No network: pages are written here, the providers answered by a fake client."""
import asyncio
import base64
import json
from urllib.parse import quote
from uuid import UUID

import pytest

from services import payment_links, site_contacts
from services.entities import detect, extract_entities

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
    assert merchant["product"] == "Gift card" and merchant["currency"] == "EUR"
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
    page = '<script>window.__ = {"key": "pk_live_51ABCDEFGHIJKLMNOPxyz123456", "id": "plink_1Abc23"}</script>'
    client = FakeClient({
        "https://buy.stripe.com/abc123def": Answer(200, page, "https://buy.stripe.com/abc123def"),
        "https://api.stripe.com/v1/payment_pages/for_plink": Answer(200, {"session_id": "cs_live_new1"}),
        "https://api.stripe.com/v1/payment_pages/cs_live_new1/init": Answer(200, {"account_settings": ACCOUNT}),
    })
    merchant = asyncio.run(payment_links.resolve("buy.stripe.com/abc123def", client))
    assert merchant["email"] == "help@jdoe-shop.de" and merchant["account_id"] == "acct_1ABCDEFGHIJKLMNO"
    assert client.asked[1][2]["payment_link"] == "plink_1Abc23"


def test_sumup_reads_the_email_only_when_allowed():
    page = '{"merchant_name": "Jdoe Bakery", "merchant_code": "MC123", "amount": 12.5, "currency": "EUR", ' \
           '"checkout_id": "0f8fad5b-d9cb-469f-a165-70867728950e"}'
    answers = {"https://pay.sumup.com/b2c/QXYZ1234": Answer(200, page),
               "https://api.sumup.com/v0.1/checkouts/": Answer(200, {"pay_to_email": "bakery@jdoe.test", "merchant_country": "DE"})}
    quiet = FakeClient(answers)
    merchant = asyncio.run(payment_links.resolve("pay.sumup.com/b2c/QXYZ1234", quiet))
    assert merchant["name"] == "Jdoe Bakery" and merchant["amount"] == "12.5" and "email" not in merchant
    assert "failed payment attempt" in merchant["note"]
    assert [m for m, _, _ in quiet.asked] == ["GET"]           # nothing was started
    allowed = FakeClient(answers)
    merchant = asyncio.run(payment_links.resolve("pay.sumup.com/b2c/QXYZ1234", allowed, sumup_email=True))
    assert merchant["email"] == "bakery@jdoe.test" and [m for m, _, _ in allowed.asked] == ["GET", "PUT"]


def test_revolut_and_lydia():
    client = FakeClient({
        "https://revolut.me/api/web-profile/jdoe": Answer(200, {"firstName": "John", "lastName": "Doe", "country": "LT",
                                                                 "baseCurrency": "EUR"}),
        "https://pots.lydia.me/collect/moneypotdata?slug=jdoe-pot": Answer(200, {
            "collector_name": "John Doe", "title": "Birthday", "collectIban": "FR76 3000 6000 0112 3456 7890 189",
            "collectBic": "AGRIFRPP", "total_collected": 120})})
    revolut = asyncio.run(payment_links.resolve("https://revolut.me/jdoe", client))
    assert revolut["name"] == "John Doe" and revolut["country"] == "LT" and revolut["username"] == "jdoe"
    lydia = asyncio.run(payment_links.resolve("pots.lydia.me/collect/jdoe-pot", client))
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


STRIPE_SESSION = Answer(200, {"account_id": "acct_1JDOESHOP0000000", "business_name": "Jdoe Trading",
                              "merchant_country": "DE", "merchant_currency": "eur", "merchant_category_code": "5691"})


def test_the_lookup_is_saved_as_the_site_its_accounts_and_payments():
    profile = '<script type="application/ld+json">{"@type": "ProfilePage", "mainEntity": {"@type": "Person", ' \
              '"name": "Jdoe Shop", "description": "Handmade in Berlin"}}</script>'
    plink = '<script>{"key": "pk_live_51ABCDEFGHIJKLMNOPxyz123456", "id": "plink_1Abc23"}</script>'
    client = FakeClient({
        "https://jdoe-shop.de/static/app.js": Answer(200, "Stripe('pk_live_51JDOESHOP0000000TestKeyOnly123')"),
        "https://jdoe-shop.de/": Answer(200, SHOP.replace("{cf}", "00"), "https://jdoe-shop.de/"),
        "https://api.stripe.com/v1/elements/sessions": STRIPE_SESSION,
        "https://instagram.com/jdoeshop": Answer(200, profile),
        "https://buy.stripe.com/test_00g5kX1aB2cD": Answer(200, plink),
        "https://api.stripe.com/v1/payment_pages/for_plink": Answer(200, {"account_settings": ACCOUNT}),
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

    async def ended(link, client, sumup_email=False):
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
