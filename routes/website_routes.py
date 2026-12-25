"""Website contacts and payment links: who runs a site (services/site_contacts.py) and who
a payment link pays (services/payment_links.py)."""
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query

from services import payment_links, site_contacts
from services.entities import norm_domain, norm_payment_link
from utils.browser_client import BrowserClient
from utils.investigation_decorator import save_investigation

website_router = APIRouter(prefix="/api/website")
payment_router = APIRouter(prefix="/api/payment")


@website_router.get("/contacts")
@save_investigation(service_name="website", method_name="lookup_website")
async def website_contacts(domain: str = Query(..., min_length=3, max_length=500)) -> dict:
    """The site's contacts, the accounts it links to, its company, how it is paid and the
    IDs it shares with its owner's other sites (a domain, or any address on the site)."""
    text = domain.strip()
    found = norm_domain(urlsplit(text if "//" in text else f"https://{text}").hostname or "", typed=True)
    if not found:
        raise HTTPException(status_code=422, detail="Give a domain, such as shop-example.com")
    async with BrowserClient(timeout=20, max_body=4 * 1024 * 1024, public_only=True) as client:
        result = await site_contacts.lookup(found, client)
    if not result.get("pages"):
        raise HTTPException(status_code=502, detail="The site did not open: " + "; ".join(result["problems"][:3]))
    return result


@payment_router.get("/link")
@save_investigation(service_name="payment_link", method_name="lookup_payment_link")
async def payment_link(link: str = Query(..., min_length=8, max_length=3000)) -> dict:
    """Who a payment link pays, without paying: reads only what each payment page shows."""
    found = norm_payment_link(link)
    if not found:
        raise HTTPException(status_code=422, detail="Not a payment link this can read: a Stripe checkout or payment "
                                                    "link, a SumUp payment page, revolut.me, a Lydia pot, a "
                                                    "monobank jar, or a Shop Pay or Shopify checkout")
    async with BrowserClient(timeout=20, public_only=True) as client:
        try:
            return await payment_links.lookup(found, client)
        except payment_links.PaymentLinkError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
