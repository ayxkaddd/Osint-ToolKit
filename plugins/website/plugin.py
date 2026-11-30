"""A website's contacts, accounts, company, payments and owner IDs, from its own pages.

The site's card comes first; then one card per account it links to (the same card as
username search's for that account, with what its page says: name, picture, bio and the
identifiers on it, read with socid_extractor as username search does), the Stripe account
its key belongs to, and the merchant behind each payment link it shows that can be read
without a trace (Stripe payment links, Revolut, Lydia; a SumUp link is left to look up on
its own).
"""
from urllib.parse import urlsplit

from plugins.sdk import Item, PluginError
from services import payment_links, site_contacts

def where(page):
    """The page something was on: its path."""
    return urlsplit(page).path or "/"


QUIET_PAYMENTS = ("buy.stripe.com", "donate.stripe.com", "book.stripe.com", "revolut.me", "pots.lydia.me")


async def run(value, type, ctx):
    result = await site_contacts.crawl(value, ctx.browser, site_contacts.known_profiles())
    if not result.pages:
        raise PluginError("The site did not open: " + "; ".join(result.problems[:3]))
    f = result.found
    start = urlsplit(result.start)
    host = (start.hostname or value).lower().removeprefix("www.")

    accounts = []
    for key in f.stripe_keys[:3]:
        account = await payment_links.stripe_account(key, ctx.browser, origin=f"{start.scheme}://{start.hostname}")
        account_id = (account or {}).get("account_id") or payment_links.stripe_account_id(key)
        if account_id and account_id not in [a["account_id"] for a in accounts]:
            accounts.append({**(account or {}), "account_id": account_id})

    socials = list(f.accounts.values())
    messengers = [f"WhatsApp {p}" for p in f.whatsapp] + [f"Telegram @{a['name']}" for a in socials
                                                         if a["type"] == "telegram_username"]
    yield Item(
        title=(f.names or f.titles or [host])[0],
        subtitle=host if host == value.lower().removeprefix("www.") else f"{value} → {host}",
        url=result.start,
        image=f.image or "",
        site=host,
        fields=[
            ("Site title", f.titles[0] if f.titles and f.titles[0] != (f.names or [None])[0] else None),
            ("Company", ", ".join(f.names[:3]) if f.names else None),
            *[(label, ", ".join(values)) for label, values in f.company.items()],
            ("Address", f.addresses[:3]),
            ("Emails", [f"{email} ({where(page)})" for email, page in sorted(f.emails.items())]),
            ("Phones", [f"{phone} ({where(page)})" if page else phone for phone, page in f.phones.items()]),
            ("Messengers", messengers),
            ("Accounts", [f"{a['site']}: {a['name']}" for a in socials]),
            ("Payment links", f.payment_links),
            ("PayPal", f.paypal),
            ("Stripe account", [a["account_id"] for a in accounts]),
            ("Crypto addresses", list(f.crypto)),
            ("Owner IDs (analytics, ads)", [i for i in f.site_ids if not i.startswith("acct_")]),
            ("Built with", f.platforms[:5]),
            ("About", f.description),
            ("Pages read", [urlsplit(p).path or "/" for p in result.pages]),
        ],
        entities={
            "email": sorted(f.emails), "phone": list(f.phones), "domain": host,
            "payment_link": f.payment_links, "url": f.paypal,
            "site_id": [a["account_id"] for a in accounts] + f.site_ids,
            "crypto_btc": [a for a, kind in f.crypto.items() if kind == "crypto_btc"],
            "crypto_eth": [a for a, kind in f.crypto.items() if kind == "crypto_eth"],
        },
        kind="record",
    )

    # each account's page, read as username search reads a found profile (socid_extractor first)
    profiles = await site_contacts.read_accounts(socials, ctx.browser)
    for account, read in zip(socials, profiles, strict=True):
        own = {account["type"]: account["name"], "url": account["url"]} if account["type"] else {"url": account["url"]}
        profile = (read or {}).get("profile") or {}
        entities = {**(read or {}).get("entities", {})}
        for kind, value in own.items():
            entities[kind] = [value, *[v for v in entities.get(kind, []) if v != value]]
        yield Item(
            title=account["site"],
            subtitle=f"@{account['name']}" if account["type"] else account["name"],
            url=account["url"],
            image=(read or {}).get("picture") or "",
            category="Linked from the site",
            fields=list(profile.items())[:25],
            entities=entities,
            kind="account",
        )

    for account in accounts:
        yield Item(
            title=account.get("name") or "Stripe account",
            subtitle=f"Stripe account · {account['account_id']}",
            image=account.get("logo") or "",
            site="stripe.com",
            category="Payments",
            fields=[("Business name", account.get("name")), ("Country", account.get("country")),
                    ("Currency", account.get("currency")), ("Kind of business", account.get("category")),
                    ("Account", account["account_id"]),
                    ("From", "the site's Stripe key: Stripe's payment form says this much without a payment")],
            entities={"site_id": account["account_id"]},
            kind="registration",
        )

    for link in [link for link in f.payment_links if urlsplit(link).hostname in QUIET_PAYMENTS][:5]:
        try:
            merchant = await payment_links.resolve(link, ctx.browser)
        except payment_links.PaymentLinkError as e:
            ctx.log.info("Payment link %s: %s", link, e)
            continue
        yield payment_links.merchant_item(merchant)

