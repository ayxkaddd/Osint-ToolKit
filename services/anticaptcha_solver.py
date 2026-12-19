"""Anti-captcha.com's paid reCAPTCHA API; credentials never use the proxy pool.

API: https://anti-captcha.com/apidoc/task-types/RecaptchaV3TaskProxyless
Each call creates one task. Tokens are single-use; neither tasks nor tokens are cached.
"""
import asyncio
import re
from dataclasses import dataclass, field
from typing import Optional

import httpx

from services.mailbox_service import CheckError
from utils.config import get_setting

API = "https://api.anti-captcha.com"
SOLVE_TIMEOUT = 120.0
POLL_INTERVAL = 5.0


@dataclass(frozen=True)
class RecaptchaSolution:
    token: str = field(repr=False)
    user_agent: Optional[str] = None


def configured() -> bool:
    return bool((get_setting("ANTICAPTCHA_API_KEY") or "").strip())


async def solve_recaptcha_v3(website_url: str, site_key: str, action: str, *,
                             enterprise: bool = False, api_domain: str = "www.google.com") -> RecaptchaSolution:
    return await _solve_task({
        "type": "RecaptchaV3TaskProxyless", "websiteURL": website_url, "websiteKey": site_key,
        "minScore": 0.9, "pageAction": action, "isEnterprise": enterprise, "apiDomain": api_domain,
    })


async def solve_recaptcha_v2(website_url: str, site_key: str, *, enterprise: bool = False,
                             api_domain: str = "www.google.com") -> RecaptchaSolution:
    return await _solve_task({
        "type": "RecaptchaV2EnterpriseTaskProxyless" if enterprise else "RecaptchaV2TaskProxyless",
        "websiteURL": website_url, "websiteKey": site_key, "apiDomain": api_domain,
    })


async def _solve_task(task: dict) -> RecaptchaSolution:
    key = (get_setting("ANTICAPTCHA_API_KEY") or "").strip()
    if not key:
        raise CheckError("Set the Anti-captcha API key in Settings first")

    async def solve() -> RecaptchaSolution:
        # A separate direct client: never send the key to a public proxy or Samsung,
        # and never retry createTask (which could purchase a second solve).
        async with httpx.AsyncClient(timeout=20, trust_env=False, follow_redirects=False) as http:
            async def post(method: str, payload: dict) -> dict:
                try:
                    response = await http.post(f"{API}/{method}", json={"clientKey": key, **payload})
                except httpx.HTTPError:
                    raise CheckError("Anti-captcha could not be reached") from None
                if response.status_code != 200:
                    raise CheckError(f"Anti-captcha returned HTTP {response.status_code}")
                try:
                    data = response.json()
                except ValueError:
                    raise CheckError("Anti-captcha returned an unreadable answer") from None
                if not isinstance(data, dict) or type(data.get("errorId")) is not int:
                    raise CheckError("Anti-captcha returned an unexpected answer")
                if data["errorId"]:
                    # Do not echo errorDescription: an upstream service can reflect credentials.
                    code = str(data.get("errorCode") or "")
                    suffix = f" ({code})" if re.fullmatch(r"ERROR_[A-Z_]{1,80}", code) else ""
                    raise CheckError("Anti-captcha could not solve the challenge" + suffix)
                return data

            created = await post("createTask", {"task": task})
            task_id = created.get("taskId")
            if type(task_id) is not int or task_id <= 0:
                raise CheckError("Anti-captcha did not return a task ID")
            while True:
                await asyncio.sleep(POLL_INTERVAL)
                result = await post("getTaskResult", {"taskId": task_id})
                if result.get("status") == "processing":
                    continue
                if result.get("status") != "ready":
                    raise CheckError("Anti-captcha returned an unexpected task state")
                solution = result.get("solution")
                token = solution.get("gRecaptchaResponse") if isinstance(solution, dict) else None
                if not isinstance(token, str) or not token.strip():
                    raise CheckError("Anti-captcha returned no reCAPTCHA token")
                token = token.strip()
                if not re.fullmatch(r"[!-~]+", token):
                    raise CheckError("Anti-captcha returned an invalid reCAPTCHA token")
                user_agent = solution.get("userAgent")
                if user_agent is not None:
                    if not isinstance(user_agent, str) or not re.fullmatch(r"[\x20-\x7e]{0,1024}", user_agent):
                        raise CheckError("Anti-captcha returned an invalid browser user agent")
                    user_agent = user_agent.strip() or None
                return RecaptchaSolution(token, user_agent)

    try:
        return await asyncio.wait_for(solve(), SOLVE_TIMEOUT)
    except asyncio.TimeoutError:
        raise CheckError(f"Anti-captcha timed out after {SOLVE_TIMEOUT:.0f} s") from None
