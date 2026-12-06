# OSINT Toolkit

[![Tests](https://github.com/ayxkaddd/Osint-ToolKit/actions/workflows/tests.yml/badge.svg)](https://github.com/ayxkaddd/Osint-ToolKit/actions/workflows/tests.yml)

A self-hosted web workspace for OSINT investigations. Built with FastAPI and TailwindCSS: every lookup is saved into an investigation, identifiers found in results become one-click pivots into the other modules, and findings, notes and reports live in one place.

## Preview

<img width="1000" height="594" alt="demo" src="https://github.com/user-attachments/assets/6eeb8b56-9fca-47f5-9549-c27360f8d869" />


## Features

### Investigations
- **Investigations**: every lookup is saved to the active investigation, follow-up lookups are grouped under the result they came from. Select several results to delete them, set their assessment, or move them to another investigation. Active, completed and archived cases have their own tabs; right-click an investigation or a result for its actions. A deleted investigation stays under **Recently deleted** for 30 days, and a case exported as a .zip can be imported again (with its files, the marks on its identifiers and its graph)
- **Re-runs**: running the same lookup again shows what changed since last time - identifiers new and gone, changed fields, values added and removed
- **Pivots**: emails, phones, usernames, names, domains, IPs and Telegram IDs found in any result can be sent to the matching modules in one click. Names of people ("John Smith", "Іван Петренко", any alphabet) are identifiers too, found by the fields that hold them, never from a site's or a registrar's name. Payment links (Stripe checkout, buy.stripe.com, SumUp, revolut.me, Lydia pots, monobank jars) and IDs that tie sites to one owner (a Stripe account, Google Analytics, Tag Manager, AdSense, a Meta pixel, Yandex Metrica) are identifiers too
- **Shared with other investigations**: identifiers that another investigation has too are marked with the number of investigations, and their menu links to them
- **Timeline**: when things happened, from the dates inside the results - accounts created, domains registered or expiring, leaks, name changes, messages
- **Graph**: each investigation as a map of what was found, not of lookups. What you looked up is on the left; under it, a card for each thing a lookup found - an account (site, name, picture), a breach record (the database, the date, a badge when a password leaked), a domain registration, a phone carrier, an IP's network, a mention - and under each card the identifiers in that record, so a chain reads email → breach → phone → account. The same account or breach found by several modules is one card; a password, address, birth date or city that two records share becomes a node linking them (passwords shown masked). Many results fold into groups by kind, the most telling records (a photo, a name, a leaked password) still shown; DNS recon and the shared NS lookup are in the sections of their pages (Who runs it, Hosting, Subdomains..., the "likely same owner" groups and why). The tree fills the screen: many records sit in a grid, a node's children in lanes by kind, trees linked by something they share are framed together, and zoomed out each tree is summed up ("34 accounts · 6 breaches"). **What we know** (W) lists the names, photos, places, contacts, accounts and breaches of the whole case, a click away from each on the graph. **Leads**: identifiers no module has looked up yet are dashed, the most promising ringed (in several records, found by several modules, in other cases, in a breach that leaked a password), and *Next leads* lists them with why; G goes through them, Enter looks one up, D marks a dead end, and what was looked up and found nothing is marked a dead end by itself. Identifiers that link records say how much the link proves (an email strongly, a username fairly, a short username or a name weakly, a step more when something else links the same records), and a wrong one can be left out. Click a node to select it and see its panel; a bar over it looks it up, opens or folds it, settles it as a lead, assesses it. Its +N / − badge, a double-click or Space opens and folds what is under it, and the node stays where it is on screen while the tree grows. Two fingers on a touchpad move the graph, a pinch or the mouse wheel zooms, Space + drag moves it. Look up any node with another module and watch the new branch grow when it finishes; hide nodes or take them off the graph, add your own nodes (a person, a place, any identifier) and labelled links, undo and redo. Search (also inside folded groups), focus on a node, filters, the path between two nodes, a web layout beside the tree; moved nodes snap into line. The view is kept per investigation, the case report includes a picture of it, and it exports to PNG, SVG, JSON and GEXF (Gephi). Full screen at `/investigations/<id>/graph`
- **Add manually**: save what you found outside the toolkit (a site without an API, a Telegram bot, a leak) as a result - text, identifiers, a link, a date and files or pasted screenshots. The text is read like a person wrote it: "Label: value" lines in English, Ukrainian and Russian (Телефон, ПІБ, Имя + Фамилия...), names, numbers written without "+" (read in the country of the full numbers next to them, or offered to pick), and CSV files by their column names
- **Background lookups**: run a lookup from any identifier's menu and keep working; open it while it runs to watch the results arrive
- **Universal lookup**: paste an email, phone, @user, name, domain or IP in the top bar and run a module right from the dropdown, on any page, or open the full list of lookups. A phone number typed without its country code isn't guessed: the full numbers it could be are offered to pick from. The grid icon next to the box opens any module
- **Triage, notes and reports**: mark results as confirmed or important, keep Markdown notes with images (drag and drop or paste), print a case report (findings, timeline, files added, tracking IDs - nothing from other cases, so it can be shared) and export the whole case as a .zip with its files
- **Dashboard and settings**: each module shows whether it is ready and what it costs; modules that still need a key, a tool or a login are listed apart, each with a link to the field to fill in. API keys and tool paths are set in the browser (Settings, Plugins, the update check and Log out are in the ⋮ menu at the right of the top bar)
- **Nothing loaded from outside**: fonts and icons are served by the toolkit itself, so opening a page contacts no CDN
- **Plugins**: connect any service with an API without writing code - see [Plugins](#plugins)

### Modules
- **Username Search**: checks ~900 sites (WhatsMyName's list and the best of Maigret's, each tested to work) for an account, or ~11,000 with **Deep search** - see [Username sites](#username-sites); streams results live, says why a site couldn't be checked (blocked, rate limited) and re-checks those. Requests carry a real browser's fingerprint, so fewer sites block them. An overview sums up the photos, names, usernames and places the accounts show and when they were first and last active; each account's card leads with its picture, name and @handle, then the bio, follower counts and dates, read from the site's API where one is known (GitHub, Bluesky, Docker Hub...), the profile page and the check's answer. **Follows the clues**: when a found profile links to an account on another site or names another username (`twitter_username`), that username is searched too, up to 2 steps away and 5 more usernames; weaker clues (another username in the profile, an @handle in a bio) are suggested with a Search button. A Tree view shows which username led to which account, and the investigation graph draws the same chain. What a profile says about its site rather than its owner (the site's own homepage and social accounts, default avatars, API addresses, mail-provider domains) is left out, so two unrelated people on the same site aren't linked by it. Optionally also checks whether the username is a mailbox at 24 email providers (Microsoft, Yahoo, AOL, Proton, Yandex, Mail.ru, Zoho, Rambler, Posteo, Gmail and more) - see [Email providers](#email-providers)
- **Email finder**: only the email side of a username - whether it is a mailbox at 24 providers (66 addresses), asked the way each provider's own signup or sign-in page asks, and the Yandex profile when it has a Yandex account - see [Email providers](#email-providers)
- **OSINT Industries**: accounts registered to an email, phone or username
- **GHunt**: the Google account behind an email or Gaia ID
- **GitHub Analysis (GitFive)**: real emails and names from commits, linked accounts and SSH keys
- **Funstat**: Telegram users and groups - name history, groups, messages with full-size media, members, the public t.me avatar and bio; people in the same groups as a user, the groups two users share, sticker packs a user made, and who has or had a username. Each paid button says what it costs and, from the free statistics, how much there is
- **VK Profile History**: earlier names, photos, contacts and details of a VK profile, shown as the bot sends them
- **Face Search**: VK profiles with a similar face
- **Cavalier (Hudson Rock)**: infostealer infections that leaked logins for an email or username
- **Phone Lookup**: offline number analysis plus a paid HLR network lookup through seven.io (whether the number is reachable now, its network now and originally, ported, roaming). A number without its country code is refused rather than read as some other country's; the numbers it could be are offered instead
- **Web Search**: search-engine dorks for a username, name, email or phone (optionally run through SerpAPI)
- **DNS Recon**: subdomains (crt.sh, subfinder, SecurityTrails, VirusTotal), mail/DNS/hosting providers, SPF/DMARC, verification tokens, analytics and ads IDs on the pages (with the other websites that use them, via BuiltWith), ASN hosting and DNS history
- **WHOIS History**: every archived WHOIS record of a domain - free preview of how many exist, then contacts, registrar/name server periods and a change log
- **Shared NS Lookup**: domains on the same name server pair, then parsed WHOIS (from your computer: RDAP, or WHOIS where a domain has none; Settings can use a faster remote server instead, which sees every domain looked up, unencrypted) and an httpx web fingerprint of each to group the domains most likely run by the same owner; favicon hashes link to a FOFA search for other sites with the same icon
- **Website contacts**: who runs a site, read from its own pages - the homepage and up to 11 contact, about, imprint, legal and checkout pages (also from its sitemap): emails (also behind Cloudflare's protection and "[at] [dot]"), phones and WhatsApp, the company's name, address and register numbers, the accounts it links to (read like username search reads a found profile: name, picture, bio), how it is paid, and the IDs in its pages and scripts that it shares with its owner's other sites. A Stripe key on the site names its Stripe account, and Stripe gives the business name and country
- **Payment link**: who a Stripe, SumUp, Revolut, Lydia or monobank jar payment link pays, without paying - read from what each payment page shows (the method from [ShopOSINT](https://github.com/redsecurityfr/ShopOSINT)). A Stripe checkout or payment link gives the business name, support email, phone, website and card statement name; Revolut a person's name, country, plan and the bank details a payer gets; SumUp the merchant's name and code; a monobank jar its owner and what it collected. Most shops make a Stripe checkout per order, so open one and paste its link
- **IP Lookup**: location, network owner, reverse DNS, abuse reports and exposed services (Shodan's free InternetDB without a Shodan key)
- **External Resources**: a curated directory of OSINT sites, grouped by category and searchable, each tagged with its cost and the identifier types it takes; many open straight on an identifier from its pivot menu

## Installation

1. Clone the repository:
```bash
git clone https://github.com/ayxkaddd/Osint-ToolKit
cd Osint-ToolKit
```

2. Create and activate a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install the dependencies:
```bash
pip install -r requirements.txt
```
`requirements-lock.txt` has the exact versions the project is tested with, if a newer release of a dependency causes problems.
The server runs from this folder; it is not a package to `pip install`.
Run it again after each update (`git pull`): new versions can add dependencies. orjson (reads and writes large cases faster) and uvicorn's uvloop and httptools (a faster server; uvloop is not used on Windows) speed the toolkit up, and it still works without them.

4. Start the server and open `http://localhost:8000`:
```bash
uvicorn main:app
```
Run it as a single process (no `--workers`): investigations and the login limit are kept by that one process, so a second process on the same folder refuses to start.

Behind a reverse proxy (nginx, Caddy) that adds the client address to `X-Forwarded-For`, set `TRUST_PROXY_HEADERS=true` in `.env` so the login limit counts each client separately. If the proxy runs on another machine, also start uvicorn with `--forwarded-allow-ips <proxy address>`. When the proxy serves HTTPS, the login cookie is sent over HTTPS only, without setting anything (`COOKIE_SECURE=true` forces that).

5. The setup wizard opens on first start: create the admin login, pick the modules you want and add API keys. On the computer the server runs on it opens as it is; from another computer (a server on `0.0.0.0`, Docker), open the setup link printed in the server console (`/setup?token=...`), so nobody else who reaches the port can create the admin account. Everything can be changed later on the Settings page (it writes `.env` - see `.env.example` for all keys).

The CSS is prebuilt (`static/css/tailwind.css`). After changing templates, rebuild it with `npm install && npm run build:css`.

## Command-line client

`osint` works with the same investigations from a terminal: list them, show results and identifiers, run lookups and watch their answers arrive, export cases. It talks to a running server over its API, so you can use it on another computer too. Install it with [pipx](https://pipx.pypa.io) (or `uv tool install` with the same address) on Windows, macOS or Linux:

```bash
pipx install "git+https://github.com/ayxkaddd/Osint-ToolKit#subdirectory=cli"
osint login http://127.0.0.1:8000
osint list
osint lookup someone@example.com             # pick the modules to run, then see what each one answers
```

`osint lookup` asks which modules to run (nothing is ticked at first, since some cost money), then prints each answer when it finishes; streaming lookups such as username search print what they find as it arrives, like the web page. In scripts, `-m holehe,gravatar` names the modules instead. Read commands take `--json` for `jq`. All commands are in [cli/README.md](cli/README.md).

# Modules Setup

Modules without an entry below need no setup. The dashboard marks any module that is missing a key or tool, with a link to fix it.

## GitHub Analysis (GitFive)

1. Clone and install GitFive:
```bash
git clone https://github.com/mxrch/GitFive
cd GitFive
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

2. Log in to a GitHub account (not your main one) and follow GitFive's instructions:
```bash
python main.py login
```

3. Add the paths in Settings (or `.env`):
```env
GITFIVE_VENV_PATH=/path/to/GitFive/venv/bin/python
GITFIVE_SCRIPT_PATH=/path/to/GitFive/main.py
```

Only the email addresses GitFive proves are the target's become identifiers in the investigation; the addresses it generates to test, and those of other people who committed to the target's repositories, are shown on the module page but not saved as identifiers.

## GHunt

Install [GHunt](https://github.com/mxrch/GHunt) and run its `login` as the user that runs the server. Then set its paths in Settings (or `.env`), like GitFive:

```
GHUNT_VENV_PATH=/path/to/GHunt/venv
GHUNT_SCRIPT_PATH=/path/to/GHunt/main.py
```

With neither set, the `ghunt` command on the PATH is used.

## Username sites

Username search asks the sites of [WhatsMyName](https://github.com/WebBreacher/WhatsMyName) (CC BY-SA 4.0) and of [Maigret](https://github.com/soxoj/maigret) (MIT) on the domains WhatsMyName doesn't cover - about 15,000 in all, nearly all of Maigret's small forums and wikis. Both lists are downloaded to `assets/` and refreshed daily. Unchecked, a few in a hundred of them say "found" for any name, so:

- **Self-test.** Every site is asked for an account it is known to have and for two made-up names; only sites that find the one and not the others are used. WhatsMyName's are used unless the test shows them out of date or saying yes to anything; Maigret's only once they passed. It runs in the background while the app runs: the first time takes about half an hour (the default sites first, so they're ready in minutes), then sites are tested again weekly (blocked or out-of-date ones every two days). The line under the search box says how many sites are used and left out; **Test sites now** starts a round.
- **A second look at every hit.** The same site is asked at once for a made-up name of the same shape; if that is "found" too, the hit is dropped and the site isn't asked again until it passes. A site that decides by the status code alone must also show the username on the page.
- **Deep search** (a checkbox under the search box) adds Maigret's long tail of small sites: about 11,000 sites in 3-4 minutes, against ~900 in about 30 seconds by default.

`MAIGRET_SITES=false` keeps to WhatsMyName's sites; `SITE_SELF_TEST=false` stops the background tests (Maigret's sites are then used only as far as they were tested).

## Email providers

Whether a username is also a mailbox: for `someuser`, whether `someuser@outlook.com`, `@yahoo.com`, `@yandex.ru` and so on exist. Use the **Email finder** module for just that, or tick **Also check email providers** under the username search box to run it beside the site search. Found addresses become email chips you can look up in other modules.

- 24 providers, 66 addresses: Gmail, Microsoft (outlook, hotmail, live, msn and the regional hotmail.fr/.co.uk/.de/.it/.es, live.fr/.co.uk/.ru, outlook.fr/.de), Yahoo, AOL, Proton, Yandex, Mail.ru, Rambler, Zoho, Ukr.net, I.UA, Posteo, Runbox, StartMail, Hushmail, Eclipso, Firemail, emailn, mail.de, Vivaldi, Mailum, Xmail, duck.com, and iCloud (icloud.com, me.com, mac.com).
- Each provider is asked the way its own signup or sign-in page asks ("is this name taken?"). There are no password-reset or recovery requests, so nothing reaches the owner of the address. A provider that doesn't answer clearly is shown as "couldn't check", with the reason, never as "not registered"; **Retry** asks those again.
- **Gmail** is checked the way GHunt does it, with your GHunt session (run `ghunt login` first), and only after you allow it in the dialog on the page. The lookup goes straight to Google, never through proxies. To use a session file somewhere other than `~/.malfrats/ghunt/creds.m`, set `GHUNT_CREDS_PATH`.
- **Proton** answers "already used" for some free names at random; only a name that is really taken comes with suggestions, so those are asked again.
- **Yandex** is checked through Yandex Music's public user lookup, which knows every Yandex login.
- Some providers refuse VPN and foreign addresses, or rate-limit after a few checks (accounts.ukr.net, mail.de's check, I.UA); they show as "couldn't check" with that reason.
- **iCloud** has no check that doesn't involve Apple's recovery flow; an address there counts as found when it has a Gravatar.

**Yandex profile** (Email finder): when the username has a Yandex account, the profile is read too.

- Without logging in it comes from Yandex Music: the uid, name, public ID, the links to other networks the owner added, likes and playlists. Yandex Music only answers from Russia and the other CIS countries; through a VPN or from anywhere else the page says it is blocked there.
- Tick **Use my Yandex session** to read more: Yandex Messenger's search (name, picture), and the owner's Reviews, Market and Zen pages by the public ID. Sign in at yandex.ru, copy the `Cookie` header of any yandex.ru request and paste it in Settings → Email finder (`YANDEX_SESSION_COOKIES`). It is used only when ticked, only toward Yandex, never through proxies; the owner isn't told. Methods after [YaSeeker](https://github.com/HowToFind-bot/YaSeeker) and [YaSINT](https://github.com/TAbdiukov/YaSINT).

Most provider checks are adapted from [mailcat](https://github.com/sharsil/mailcat) (Apache License 2.0).

## Telegram (Funstat media, VK history)

1. Create an app at https://my.telegram.org/apps and set `TG_API_ID` / `TG_API_HASH` (and `TG_PHONE_NUMBER`).
2. Open `/telegram_auth` in the toolkit and log in with the code Telegram sends you.

Funstat itself also needs `FUNSTAT_API_KEY`.

## DNS Recon and Shared NS Lookup

1. Install the ProjectDiscovery tools (optional, but they add subdomains, HTTP probing and the website fingerprints):
```bash
go install -v github.com/projectdiscovery/subfinder/v2/cmd/subfinder@latest
go install -v github.com/projectdiscovery/httpx/cmd/httpx@latest
```
Set `HTTPX_PATH` / `SUBFINDER_PATH` if they are not on the PATH as `httpx-toolkit` / `subfinder`.

2. Optional API keys:
```env
SECURITYTRAILS_API_KEY=your_key   # more subdomains + DNS history
VIRUSTOTAL_API_KEY=your_key
HACKER_TARGET_API_KEY=your_key    # shared NS lookups beyond the free daily limit
```

## Proxies

Settings → **Proxies** sends the modules that query websites directly through proxies: Username Search, DNS Recon (crt.sh, subfinder, httpx), Shared NS Lookup, Website contacts, Payment link, Face Search, Cavalier, WHOIS History and the t.me profile. OSINT Industries, Funstat, HLR, SerpAPI, GHunt, the Telegram connection and port scans stay direct. WHOIS lookups have their own switch (Settings → Shared NS Lookup → "Send WHOIS lookups through the proxy pool").

- Off by default. Paste your own proxies, one per line: `ip:port`, `http://user:pass@host:port` or `socks5://host:port` (HTTP, HTTPS, SOCKS4 and SOCKS5).
- Without enough of your own, free public proxies are fetched from [monosans/proxy-list](https://github.com/monosans/proxy-list) and only the fast, working ones are used. Many sites block free proxies, so a username search can find fewer accounts through them; paid residential proxies work much better.
- Proxies are tested in the background, never during a search, and a request whose proxies fail goes out directly, so searches take about as long as without them.

## Paid API modules

| Module | Key | Get it from |
| --- | --- | --- |
| OSINT Industries | `OSINT_INDUSTRIES_API_KEY` | osint.industries |
| WHOIS History | `WHOIS_XML_API_KEY` | whoisxmlapi.com (checking how many records exist is free) |
| Phone Lookup (HLR) | `SEVEN_API_KEY` | seven.io |
| Web Search | `SERPAPI_KEY` | serpapi.com (dork links work without it) |
| IP Lookup (optional) | `IPINFO_API_TOKEN`, `ABUSEIPDB_API_KEY`, `SHODAN_API_KEY` | ipinfo.io, abuseipdb.com, shodan.io |

# Plugins

Plugins add your own modules: a page to search with, a place in the lookup box, pivots and background lookups, API keys in Settings, and results saved to the investigation like any other module.

- **No code**: Plugins page (⋮ menu at the right of the top bar → **Plugins**) → **New plugin**. Paste an example request from the service's API documentation (a `curl` line) - the address, settings and API key are filled in for you. Press **Test**, and the result cards are worked out from the answer automatically; click values in the answer to change what's shown. A service that does several things (e.g. checking an email and listing a company's emails) can be one plugin with several searches that share the API key.
- **Python**: `python -m plugins new my_plugin --python` creates a plugin with a `run(value, type, ctx)` function, for anything that needs more than one request. `ctx.browser` makes requests with a real browser's fingerprint, for sites that refuse ordinary clients, and each result card can say what it is on the graph.

The format, both kinds and examples are in [plugins/README.md](plugins/README.md); `graph:` in a plugin's `plugin.yaml` says what its results are on the investigation graph (accounts, breach records...). Examples ship with the toolkit: GitHub user, certificate transparency (crt.sh), Gravatar, OathNet and Hunter.io (one plugin with three searches: domain search, email verification, person enrichment).

Plugins you make, and the examples, run as they are. A plugin from someone else is marked **not checked**: a no-code one works, with a warning saying where your searches are sent, while one that runs code, reads another module's API key or connects to your local network stays off until you look at its files and turn it on. A plugin's `renderer.js` runs in your pages with your access to every investigation, so read it before turning it on.

## Security

- API keys are sent in headers where the service allows it, and request addresses are kept out of the server log, so keys some services take in the address (Shodan, SerpAPI, WhoisXML) aren't logged either.
- Pages only run the toolkit's own script files (a Content-Security-Policy), so a value from a result that slips past escaping can't run as a script. Plugin views use `data-click` instead of inline `onclick` (see [plugins/README.md](plugins/README.md)).
- A login ends after 24 hours without use (it is renewed while you use the toolkit). **Log out everywhere** (⋮ menu) also ends the sessions in other browsers and any copied login cookie.
- Other websites can link to pages, but can't call the API or submit anything.

## Project Structure

- `/routes`: API route handlers and page routes
- `/services`: lookups and external integrations (`module_registry.py` lists every module, its inputs and requirements). Investigation storage is in `services/investigations/` and the plugin loader in `services/pluginkit/`, one module per area
- `/models`: Pydantic models
- `/utils`: investigation saving, stream reducers, settings, subprocess and Telegram helpers, static files (kept by version, gzipped), JSON through orjson
- `/plugins`: plugins (one folder each), the plugin SDK and `python -m plugins`
- `/templates`, `/static`: pages, per-module JS (`static/js/services/`), the shared JS (`static/js/main.js`, an ES module made of `static/js/lib/`) and the Tailwind build
- `/tests`: automated tests (`pip install -r requirements-dev.txt`, then `python -m pytest`; `ruff check .` is the lint CI runs). They run in a temporary folder with their own settings and need no network
- `/investigation_results`, `/media`: local case data (git-ignored, never commit it)
