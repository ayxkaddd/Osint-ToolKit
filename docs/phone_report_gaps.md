# Phone services in the supplied OSINT Industries reports

Analysed 158 local PDFs in `reports/`: 157 readable, including 86 phone reports. One PDF could not be read by pdftotext. The phone reports contain 43 distinct module labels. Counts below are reports containing a module, not unique people or successful current lookups. No searched numbers, names, account details or session credentials are included here.

Nine labels now have corresponding Phone accounts checks; 34 do not. These reviews added Facebook, OK.ru, Lidl and Snapchat to the original five. Other checks, such as Voxer and Sleeper, exist in the toolkit but do not occur in this report collection. An email check or a similarly named product is not counted as phone coverage.

The next additions should work without manually captured sessions or paid API keys. The reports show historical results, not endpoint specifications. Account checks must return different answers for an account and a missing account without sending a code, reset or notification. Caller-ID records need a separate interpretation: a directory name does not prove someone registered with that app.

| Report module | Phone reports | Toolkit phone coverage / research status |
|---|---:|---|
| TRUECALLER | 71 | Session required; search notifications need investigation before adding. |
| FACEBOOK | 31 | Covered: `facebook`; anonymous search, visible name/picture and match count. Also available for email. |
| INSTAGRAM | 24 | Missing; no new request verified in this review. |
| SNAPCHAT | 19 | Covered: `snapchat`; native headless-browser identifier lookup with guarded CAPTCHA continuation. Requires the browser check setting and Chrome/Chromium. |
| EYECON | 18 | Own mobile session headers required; deferred because setup is difficult. |
| YANGO | 18 | Yandex ID coverage is not proof of Yango account registration. |
| WHATSAPP | 16 | Missing; no new request verified in this review. |
| TIKTOK | 15 | Missing; no new request verified in this review. |
| MICROSOFT | 15 | Covered: `microsoft` |
| APPLE | 12 | Missing; no new request verified in this review. |
| TELEGRAM | 10 | Covered: `telegram` |
| PAYPAL | 10 | Deferred: all 10 configured proxies returned HTTP 403; direct headless and normal Chrome sessions were also challenged. No masked-hint lookup verified or check added. |
| ATNT | 8 | Carrier source; separate from account registration. |
| TMOBILE | 7 | Carrier source; separate from account registration. |
| YANDEX | 7 | Covered: `yandex` |
| HIBP | 6 | Breach source; a breach record is not proof of a current account. |
| FETCH | 5 | Social search supports phone/email, but needs a Fetch account; no reusable session or anonymous request verified. |
| CALLAPP | 5 | App directory lookup requires a saved account token; deferred. |
| TWITTER | 5 | Historical phone-availability endpoint returns HTTP 410; not added. |
| CASHAPP | 4 | Missing; no new request verified in this review. |
| TRUECALLAPP | 4 | Missing; no new request verified in this review. |
| CALLSPAMCHECKER | 4 | Missing; no new request verified in this review. |
| VIEWCALLER | 4 | Public web results require sign-in and a subscription; the old anonymous app request is no longer accepted. Deferred. |
| GROUPME | 4 | Current phone-first signup reveals account state after phone verification; not added. |
| LIFE360 | 4 | Historical first-name exposure was reported fixed; current account lookup not verified. |
| LIDL | 4 | Covered: `lidl`; sign-in methods and masked phone/email, no code delivery. Optional `PHONE_LOOKUP_PROXY`; proxy region can affect access. |
| OPENAI | 3 | Missing; no new request verified in this review. |
| DISCORD | 3 | Contact sync requires a verified Discord user session; no existing reusable session or live request verified. |
| VENMO | 2 | Missing; no new request verified in this review. |
| LYFT | 2 | Missing; no new request verified in this review. |
| SIGNAL | 2 | Missing; no new request verified in this review. |
| TEAMS | 2 | Covered: `teams` |
| OKRU | 2 | Covered: `okru`; masked name, phone/email hints, age and join date when available. Optional `PHONE_LOOKUP_PROXY`. |
| DHGATE | 2 | Missing; no new request verified in this review. |
| MELISSA | 1 | Directory/data-provider source; separate from account registration. |
| GLOVO | 1 | Current phone sign-in starts verification; not called or added. |
| LIKEE | 1 | Inspected current web login: phone verification and password attempts are separate actions; no passive account lookup verified. |
| ALIEXPRESS | 1 | Covered: `aliexpress` |
| CLASSPASS | 1 | Current public login returned a security block; no request verified. |
| SIMPLERME | 1 | Missing; no new request verified in this review. |
| TRUECALLERID | 1 | Missing; no new request verified in this review. |
| ADVANCECALLER | 1 | Missing; no new request verified in this review. |
| WHOXY | 1 | Registration-data source; separate from account registration. |

Two checks added outside this historical report collection: **European Wax Center** (`european_wax_center`) and **Hand & Stone** (`handandstone`). Both accept US/Canadian numbers and obtain their anonymous booking-site token automatically. They return the matching booking-account username (often an email), match count, password availability and suspended/locked flags. Only `MatchedWith=2` is accepted as a phone match. Successful empty lookups mean no matching booking account; errors never mean no account. Registration here means a booking-system guest record, not proof of a visit or purchase.

Both public booking APIs returned a phone match for the reserved fictional number `+12125550100` and no match for `+13125550142` and `+14155550123`. Real profile fields were removed from test fixtures. The only requests are anonymous `WebStoreAppInit`, then `CheckUserName`; no OTP, sign-in, booking or reset call is made.

Duolingo, Strava and FitOn also support phone contacts in their existing contact-sync requests and are now in Phone accounts. They reuse Email accounts' implementation and settings: `DUOLINGO_JWT` / `DUOLINGO_AUTOCREATE`, `STRAVA_TOKEN` and `FITON_TOKEN`. No separate credentials are required. Email and phone syncs are serialized per provider so their matches and cleanup cannot overlap. Phone misses mean couldn't tell, since contact privacy can hide accounts. The session's account may be suggested to the owner; use throwaways. These phone paths were checked against the existing Android client request formats and tested with mocked responses; no live contact lookup was run for this extension.

Facebook's anonymous `CAAFBAccountSearchViewQuery` returned phone matches for reserved fictional numbers `+12125550100` and `+14155550123`, and an explicit no-account response for `+13125550142`. Its `allow_display` flag controls whether names/pictures are exposed; an opaque recovery handle is never presented as a profile ID. Only the initial page and search query are requested, never returned recovery links. Email uses the same implementation with its own expected search type; a live lookup matched an email from the supplied exports and returned an explicit miss for a made-up `example.com` address. Another historical export email no longer matched, illustrating why exports are not a current ground truth.

OK.ru and Lidl returned positive phone results for two examples each from the supplied reports and negatives for the reserved fictional number `+13125550142`. These requests used the configured proxy: OK.ru is blocked on the local Ukrainian connection, and Lidl denied direct access. OK.ru only opens a strictly validated recovery-options page after `getRecoveryUrl`; its search result and page markers must agree. Lidl only reads `/api/allowed-methods` after obtaining its anonymous CSRF token, using the German storefront client. Neither submits a password, selects a delivery method or requests a code. Access can still fail with a blocked or slow proxy; that returns couldn't tell. Test fixtures contain synthetic profile details, never report subjects or session tokens.

`PHONE_LOOKUP_PROXY` (Settings → Phone accounts) pins one configured proxy for OK.ru and Lidl even with the global pool disabled. An explicit proxy failure never falls back to a blocked direct connection. Other providers retain their existing routing. Without this optional setting the two checks use the usual proxy-pool configuration. No proxy credentials appear in generated docs or results.

Snapchat now uses the current `/v2/login` page and its native `WebLogin` identifier request, rather than the historical signup validator. Headless Chrome completed the site's own CAPTCHA and returned `ERR_ACCOUNT_NOT_FOUND` for the reserved number `+13125550142`; an export example returned the explicit password-challenge variant. No password, OTP or delivery method was submitted. A request guard allows one matching phone identifier and at most two native CAPTCHA answers, and withholds the final response so the UI cannot advance. Other mutations are blocked. CAPTCHA, throttling and unknown response variants mean couldn't tell, never no account.

This browser check is optional (`SNAPCHAT_BROWSER_ENABLED`, Settings → Phone accounts → Enable Snapchat browser checks (email and phone)), requires Playwright plus Chrome/Chromium, runs directly in a fresh anonymous context, and is serialized to limit browser use. Email accounts also offers `snapchat_browser`, sharing this setting and queue while retaining its separate Bitmoji check. `SNAPCHAT_BROWSER_BIN` can select an executable; otherwise installed Chrome/Chromium or Playwright's installed Chromium is detected. No personal browser profile or manually captured account session is used, and the check is never automatically self-tested. Request discovery also consulted Watson; only protocol facts were reused.

Sources checked during research:

- [Truecaller: Who searched for me](https://support.truecaller.com/support/solutions/articles/81000408696-what-is-who-searched-for-me-): searches can create notifications.
- [Eyecon lookup documentation](https://www.eyecon-app.com/ufaq/can-i-search-for-names-and-photos-of-a-phone-number/) and the request format in [KnowhoBot](https://github.com/agentnova/KnowhoBot/blob/master/process.py): the app lookup requires session headers.
- Public GroupMe web signup scripts (`web.groupme.com`, December 2026): the account details follow phone-code confirmation.
- CallApp Android app (`com.callapp.contacts`, version code 1478), `GenomeLoaderHelper` / `LocalGenomeLoader`: `/callapp-server/csrch` includes the saved `tk` token.
- [ViewCaller web search](https://viewcaller.app/en/search): the public page contains sign-in and subscription gates; it does not embed caller records.
- [European Wax Center's booking site](https://reservations.waxcenter.com/webstoreNew/user/signIn) and [Hand & Stone's booking site](https://handandstone.zenoti.com/webstoreNew/): the public Zenoti scripts separate `CheckUserName` from `SendOtp`, `SignIn` and `Register`.
- [Facebook account search](https://www.facebook.com/login/identify/), [OK.ru](https://ok.ru/) and [Lidl ID](https://accounts.lidl.com/): current anonymous page/request contracts checked in December 2026. Facebook and OK.ru discovery also used [Watson](https://github.com/morvein/watson); retained MIT notices are in `licenses/account-lookups.txt`.
- [Fetch privacy policy](https://fetch.com/privacy-policy): phone/email friend search is available to Fetch members; finding a match and inviting it are separate actions.
- [Life360 API exposure report](https://www.bleepingcomputer.com/news/security/over-400-000-life360-user-phone-numbers-leaked-via-unsecured-android-api/): historical first-name/phone exposure was reported fixed in 2024.
- [Discord contact-sync contract](https://docs.discord.foundation/resources/connected-accounts) and [Find Your Friends FAQ](https://support.discord.com/hc/en-us/articles/360061878534-Find-Your-Friends-FAQ): an authenticated, phone-verified user and contact-discovery consent are required.
