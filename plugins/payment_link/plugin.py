"""The merchant behind a payment link (services/payment_links.py does the reading)."""
from plugins.sdk import PluginError
from services import payment_links


async def run(value, type, ctx):
    allowed = str(ctx.settings.PAYMENT_LINK_SUMUP_EMAIL or "").strip().lower() in ("yes", "y", "true", "1", "on")
    try:
        merchant = await payment_links.resolve(value, ctx.browser, sumup_email=allowed)
    except payment_links.PaymentLinkError as e:
        raise PluginError(str(e)) from None
    return payment_links.merchant_item(merchant)
