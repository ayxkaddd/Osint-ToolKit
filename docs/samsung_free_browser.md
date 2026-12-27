# Samsung solver choices

Choose **Settings → Advanced → Samsung → Samsung solver**. This choice is shared
by Samsung in Email accounts and Phone accounts and applies to new lookups.

| Choice | Cost and setup | Behavior |
| --- | --- | --- |
| Free — headless browser (default) | Local Chrome/Chromium, Patchright and Vosk; no CAPTCHA API key | Runs in the background without a visible window. Has returned masked hints in live tests, including after local audio challenges. |
| Free — opens a browser window | Same local setup, plus an active desktop or virtual display on the app host | Opens Chrome on the machine running the app, not on a remote visitor's computer. Local solving is automatic. If it does not finish, there is a bounded wait for manual completion; manual interaction requires access to that desktop. |
| Paid — Anti-captcha | A saved `ANTICAPTCHA_API_KEY` and funded provider balance; no local browser needed | Uses the paid HTTP provider. A lookup can buy one to three CAPTCHA tasks. Tasks can be billed even if Samsung rejects the result. |

The selected option's explanation is visible below the dropdown. The API-key field
appears only for paid mode; the optional browser path appears only for free modes.
Email/Phone module cost badges reflect this selection. Saving an API key alone
does not enable paid mode. An existing lookup keeps the provider it started with.
Failures never trigger an automatic switch to another mode or to paid solving.

Headed mode has succeeded and also been rejected in tests. No measured
almost-100% success rate exists for headed, headless, or paid solving. Every mode
can return account presence and available masked phone hints when Samsung accepts
the lookup. None requests a verification code, password attempt, or reset.

## Free browser setup

Install the application's requirements and use an installed Chrome/Chromium.
If no browser is installed, install Patchright's Chromium:

```bash
python -m pip install -r requirements-lock.txt
python -m patchright install chromium
python -m services.samsung_browser setup
```

The last command prepares the free English speech model under
`assets/models/samsung/`. Otherwise it downloads on the first audio challenge.
The bundled FFmpeg package is used if system FFmpeg is missing. A custom browser
executable can be set with `SAMSUNG_BROWSER_BIN` in the same Samsung settings card.
Headless mode needs no display. Headed mode on Linux needs X11/Wayland, or an app
started under Xvfb. A virtual display renders a headed browser without a physical
window; it does not itself give a remote user manual access to that browser.

The free provider tries at most three fresh browser sessions within an overall time
budget. Samsung's pictures and
fonts are not loaded. Samsung uses explicitly saved proxies from `assets/proxies.txt` when
present, independently of the general scraping proxy toggle. It checks their
connections to Samsung and reCAPTCHA, pins one proxy for the complete session and
audio downloads, and never falls back direct when a saved list exists. With no
saved proxies, it makes one direct attempt. Authenticated HTTP proxies and
unauthenticated SOCKS5 are supported. Public proxy lists are not fetched by this
check. Recently rejected sessions cool down; a rate limit stops further attempts.
Browser windows close at the end of their bounded attempt or when the lookup is cancelled.

## Paid solver setup

Select **Paid — Anti-captcha**, add the API key in the field that appears, and
fund the provider balance. An empty key field preserves an existing saved key.
The key stays masked in Settings and goes only to Anti-captcha. The CAPTCHA
provider receives Samsung's public page URL, site key and CAPTCHA action, not the
queried identifier or Samsung's assessment reference. Samsung lookup requests use
the normal HTTP client's proxy settings. No browser dependency is required for
this mode. Background self-tests never purchase solver tasks.

## Result handling

The browser follows Samsung's real website entry and reset-identifier form. Its
own client generates CAPTCHA tokens, completes an optional interactive assessment,
and retries the identifier once. Audio is recognised locally, with at most five
clips per browser session. Successful lookups read only the masked phone options.
Phone validation, OTP, SMS, login, password submission, and reset submission POSTs
are blocked. The background self-test never runs Samsung.

An explicit account-not-found response is negative. CAPTCHA rejection, timeouts,
unknown responses, and rate limits remain **couldn't tell**. An accepted identifier
remains registered if reading its masked hints fails; that answer includes a
warning. Only masked phone values are retained.

No implementation can guarantee 100% availability or CAPTCHA acceptance from a
third-party service. These limits prevent an outage from becoming a false negative
or an unbounded retry loop. A few successful live tests establish compatibility,
not a universal success rate. Phone sign-in IDs remain limited to South Korea,
India, and China; security-contact numbers are not necessarily sign-in IDs.
