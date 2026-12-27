# Email services reviewed from the supplied exports

The 70 readable email exports contain 167 distinct module labels. These are historical observations, not current endpoint contracts; several labels also correspond to existing modules outside Email accounts. This note records this review's additions and investigated gaps without report subjects, profile details or session credentials. Phone coverage is tracked separately in `phone_report_gaps.md`.

| Export label | Email reports | Current result |
|---|---:|---|
| KAHOOT | 5 | Added `kahoot`: current email-availability request, no key/session or delivery action. |
| INTERNETARCHIVE | 3 | Added `internetarchive`: current field-validation operation, with an anonymous server-issued CSRF token. Includes account aliases. |
| SNAPCHAT | 6 | Added `snapchat_browser`: native email login lookup in Chrome/Chromium, sharing the optional phone-browser setting and queue. The existing Bitmoji email check remains available. |
| NOTION | 10 | Deferred. `hasAccount=true` also appears for invented addresses. A password-sign-in signal initially differed from a same-domain control but was not repeatable, so no check was retained. |
| NVIDIA | 12 | Current client inspected; domain login policy alone is not evidence that an individual account exists. No account classifier verified. |
| WARTHUNDER | 5 | Current Gaijin registration checker inspected; empty/inconsistent replies did not provide dependable positive and negative markers. Not added. |
| CODEWARS | 2 | Current form validation stopped at bot verification. No account was created; not added. |
| IMGUR | 4 | Current email-availability client supplies an enterprise CAPTCHA token. No accepted request verified; not added. |
| PICSART | 6 | Current embedded sign-in client inspected; no passive email-account lookup verified. |
| GLOVO | 11 | Current phone-first flow starts verification; no delivery request made. |
| PAYPAL | 7 | Deferred at the user's request after HTTP and fresh browser sessions were challenged. |

Kahoot uses `GET https://create.kahoot.it/rest/users/emailavailable` with the email in `X-Kahoot-User-Identifier`. Both a known export example and the common test address returned `isEmailAvailable=false`; an invented address returned `true`. HTTP failures and missing/unrecognized flags remain couldn't tell. No login, registration or verification request is submitted.

Internet Archive uses `GET https://archive.org/services/csrf-token`, then `POST https://archive.org/services/account/signup/` with **only** `op=check`, `field=username`, the address, and the issued token in the body and CSRF header. The CSRF cookie stays in the same anonymous session. The public support address and an export example returned an explicit duplicate-email/alias error; an available address returned `success=true`. An unrecognized provider returned a different error and remains couldn't tell. No signup operation, password or email-code request is submitted. The deprecated multipart signup validator was not reused.

Snapchat's email browser check uses the email field of the native `/v2/login` page. Enable **Settings → Advanced → Snapchat browser → Enable Snapchat browser checks (email and phone)** (`SNAPCHAT_BROWSER_ENABLED`); Chrome/Chromium and Playwright are required. The same queue serializes email and phone lookups. A guard permits only the matching identifier and at most two native CAPTCHA continuations, withholding the final response before the page can advance to password/code actions. Only an explicit password challenge or account-not-found response determines registration; CAPTCHA, throttling and unknown variants remain couldn't tell. Mocked email cases cover both account outcomes, incorrect identifier types, bounded continuation, cancellation and the shared setting/queue. A live invented-address smoke test timed out waiting for CAPTCHA or completion and returned couldn't tell; a live email positive has not been verified. This is separate from the existing `snapchat` Bitmoji email check.

Sources: [Kahoot's current auth client](https://create.kahoot.it/auth/login), [Internet Archive's signup page](https://archive.org/signup), [Notion's login page](https://app.notion.com/login), [Gaijin registration](https://login.gaijin.net/en/profile/register), [Codewars join](https://www.codewars.com/join) and [Imgur register](https://imgur.com/register). Request shapes were checked against the public client scripts and responses in December 2026. Fixtures contain only pruned/synthetic fields.
