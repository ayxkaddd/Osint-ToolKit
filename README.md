<div align="center">

# OSINT Toolkit

**A self-hosted workspace for OSINT investigations.**<br>
Run a lookup, click anything it finds to look that up too, and watch the case build itself into a map.

[![Stars](https://img.shields.io/github/stars/ayxkaddd/Osint-ToolKit?style=flat)](https://github.com/ayxkaddd/Osint-ToolKit/stargazers)
[![Tests](https://github.com/ayxkaddd/Osint-ToolKit/actions/workflows/tests.yml/badge.svg)](https://github.com/ayxkaddd/Osint-ToolKit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

</div>

<p align="center">
  <img width="1000" alt="The investigation graph: stepping through the next leads" src="docs/images/graph.gif" /><br>
  <sub>A demo case with made-up data.</sub>
</p>

## Why use it

- **One place for the whole case.** Every lookup is saved to an investigation, with an overview of what it knows, a table of accounts, the people in it, a map, your notes, files and a timeline.
- **Keeps looking.** Watch an identifier for news, run lookups that follow one another, or paste a whole list.
- **One click to the next lookup.** Any email, phone, username, domain or IP in a result opens the modules that take it.
- **A map of what you found.** The graph links accounts, breaches and people, and points out which leads to follow next.
- **Username search that follows the trail.** ~900 checked sites (11,000 with deep search), and it searches the other usernames a profile links to.
- **Add any API without writing code.** Paste a `curl` example from the service's docs and you have a new module.
- **Runs on your machine.** Your cases stay with you, and pages load nothing from outside.

## What it can look up

| Module | Finds | Cost |
| --- | --- | --- |
| Username search | Accounts on ~900 sites (11,000 deep), with names, photos and bios | Free |
| Email finder | Which of 24 mail providers have that username as a mailbox | Free |
| Email accounts | Which of ~1,380 sites an email is registered on (hacking and fraud forums too), asked the way each site's own sign-up or sign-in page asks, with any profile the answer carries: names, pictures, how the account signs in, masked phones (Stripe's Link, Microsoft, Clerk sites, DoorDash, SiriusXM), a Proton key's date; public profiles that show the address (Launchpad, ORCID, a public Google Calendar); the breaches it is in, from XposedOrNot and LeakCheck; and with your own session or key, the person behind it on Microsoft Teams (name, organisation, availability), Duolingo, GitLab, Dropbox, FitOn and Voxer; with the optional [web-re-toolkit](https://github.com/proofofbots/web-re-toolkit) and [cloudflare-challenge-solver](https://github.com/proofofbots/cloudflare-challenge-solver) solvers, sites behind Akamai's bot check or Cloudflare's "Just a moment..." challenge; Samsung with a free headless browser, a visible browser, or paid [Anti-captcha](https://anti-captcha.com), selected in Settings ([every site and what it returns](docs/email_modules.md)) | Free; optional paid Samsung mode |
| Website contacts | Emails, phones, company details, linked accounts and payment IDs from a site's own pages, and the GitHub account behind a GitHub Pages site | Free (a GitHub token adds more) |
| Payment link | Who a Stripe, SumUp, Revolut, Lydia, monobank or Shopify checkout link pays, without paying | Free |
| Share link | Who shared a TikTok, Instagram, Pinterest, Substack, Suno, Xiaohongshu or LinkedIn link, who made a Discord, Telegram or Steam invite, a Bluesky starter pack or a Loom video, who shared a ChatGPT, Claude or Perplexity chat, who owns a Google Doc, OneDrive, iCloud or Box file or a Notion page, the address in a Google Calendar event link, a Teams meeting's organizer or a Microsoft Form's owner, who wrote a commit. Share links found in any other result are read on their own | Free |
| DNS recon | Subdomains, hosting, mail and DNS providers, analytics IDs shared with other sites | Free (keys add more) |
| Shared NS lookup | Other domains on the same name servers, grouped by likely owner | Free |
| IP lookup | Location, network, abuse reports, open services | Free (keys add more) |
| Phone number info | Country, carrier and line type, offline | Free |
| Phone accounts | Which of about 420 sites a phone number is registered on (Microsoft, Telegram, Yandex, Flipkart, AliExpress, Samsung, Baidu, Facebook, OK.ru, Lidl, optional Snapchat browser checks, over 200 Clerk sites, Zenoti booking sites...), and profiles through Voxer or Duolingo and FitOn contact matching with your own sessions, asked the way each site's own sign-in page asks when a number is typed: no SMS, call or code reaches the owner ([every site and what it returns](docs/phone_modules.md)) | Free; optional paid Samsung mode |
| Infostealer exposure (Hudson Rock) | Infections that leaked logins for an email or username | Free |
| Face search | VK profiles with a similar face | Free |
| Google account (GHunt) | The Google account behind an email | Free, needs GHunt |
| GitHub (GitFive) | Real emails and names from commits, linked accounts | Free, needs GitFive |
| VK profile history | Earlier names, photos and contacts of a VK profile | Free, needs a Telegram login |
| OSINT Industries | Accounts registered to an email, phone or username | Paid |
| OathNet | Breach records, logins stolen by infostealers and the infected computers (with their files and screenshots) for an email, username, phone, IP, domain, name or Discord ID | Paid (daily lookups) |
| Telegram user (Funstat) | Name history, groups and messages of a Telegram user, and who shared the links in them | Paid |
| WHOIS history | Every archived WHOIS record of a domain, with privacy services told apart from real contacts | Paid (count is free) |
| HLR lookup | Whether a number is live now, its network, ported, roaming | Paid |
| Web dorking | Search engine dorks for a name, email, phone or username, run on DuckDuckGo (free) or, with a SerpAPI key, Google and Yandex | Free (paid with SerpAPI) |

The Email accounts checks are used by [ithil.rest](https://ithil.rest).

Plus a searchable directory of OSINT sites, and the bundled plugins: crt.sh, GitHub user, Gravatar and Hunter.io.

## Quick start

```bash
git clone https://github.com/ayxkaddd/Osint-ToolKit
cd Osint-ToolKit
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app
```

Open http://localhost:8000. Create your login and you're in; the dashboard shows what each module still needs, and keys and tools are added in Settings.

Samsung defaults to free headless Chrome/Chromium. Install Chrome, or run `python -m patchright install chromium`, then `python -m services.samsung_browser setup` to prepare its local Vosk speech model. Playwright, Patchright, Vosk and bundled FFmpeg are included in the requirements. In **Settings → Advanced → Samsung**, choose headless, a visible browser on the app host (requires a desktop/display), or paid Anti-captcha; only the selected mode runs. CAPTCHA rejection remains “couldn’t tell”; no mode guarantees success. See [Samsung setup and limits](docs/samsung_free_browser.md).

Apple says whether an address has an account without a browser. Its masked trusted phone numbers are a separate, slower step, off until `APPLE_PHONES=true` is in `.env`: it needs Chrome, a GPU and a residential or mobile proxy in the pool, and it doesn't always get through.

Snapchat browser checks are opt-in under **Settings → Advanced → Snapchat browser** and use Playwright with installed Chrome/Chromium, or `python -m playwright install chromium`. CaratLane uses Playwright with Lightpanda (Linux and macOS): `python scripts/install_lightpanda.py`; without it the check is skipped. About 120 smaller Zenoti booking sites are asked only with **Check every Zenoti booking site** on in Settings, because they make searches slower. OK.ru and Lidl go through the proxy pool (Settings → **Proxies**) like the other checks. Voxer needs `VOXER_SESSION_KEY` and `VOXER_ROUTER`; cookies are optional. Duolingo and FitOn share contact-matching sessions between Email and Phone accounts: use throwaways, because the service may suggest that account to the owner.

## Screenshots

<details>
<summary>Show screenshots</summary>

**The graph**, with what the case knows and the next leads to look up

<img width="1000" alt="The investigation graph" src="docs/images/graph-overview.png" />

**Username search**: accounts with their pictures, names and bios, and the clue it followed to another username

<img width="1000" alt="Username search results" src="docs/images/username-search.png" />

**Breaches and accounts** of an email, with every identifier one click from the next lookup

<img width="1000" alt="Breach records of an email" src="docs/images/breaches.png" />

**The investigation**: every lookup saved, with assessments, a timeline and identifiers

<img width="1000" alt="An investigation" src="docs/images/investigation.png" />

**Notes** that link identifiers and results

<img width="1000" alt="Case notes" src="docs/images/notes.png" />

**A case report** to print or save as PDF

<img width="1000" alt="A case report" src="docs/images/report.png" />

**The dashboard**: paste anything in the search box, or pick a module

<img width="1000" alt="The dashboard" src="docs/images/dashboard.png" />

</details>

## Reporting a problem

[Open an issue](https://github.com/ayxkaddd/Osint-ToolKit/issues/new/choose) and pick the form that fits. For a bug, turn on **Settings → Advanced → Debug log** (or start the toolkit with `python main.py --debug`), make it happen again, and attach `debug.log` from the toolkit's folder. Keys and what you searched are taken out of the log, but read it before you post it. Report security problems [privately](SECURITY.md).

## Learn more

- [Features in detail](docs/features.md): investigations, the graph, every module
- [Setup](docs/setup.md): install options, reverse proxy, GHunt, GitFive, Telegram, proxies, paid keys
- [Username search and email providers](docs/username-search.md): how sites are tested so hits are real
- [Email modules](docs/email_modules.md): every Email accounts site, how it is asked and what it returns
- [Phone modules](docs/phone_modules.md): every Phone accounts site, how it is asked and what it returns
- [Plugins](plugins/README.md): no-code and Python plugins
- [Command-line client](cli/README.md): the same cases from a terminal
- [Security](docs/security.md) · [Development](docs/development.md)

## License

MIT. Username search uses the site lists of [WhatsMyName](https://github.com/WebBreacher/WhatsMyName) (CC BY-SA 4.0) and [Maigret](https://github.com/soxoj/maigret) (MIT); most email provider checks are adapted from [mailcat](https://github.com/sharsil/mailcat) (Apache 2.0); many Email accounts checks are adapted from [user-scanner](https://github.com/kaifcodec/user-scanner) (MIT) and [holehe](https://github.com/megadose/holehe) (GPL-3.0); its breach list comes from the free public APIs of [XposedOrNot](https://xposedornot.com) and [LeakCheck](https://leakcheck.io); Facebook and OK.ru account-search adaptations include their [MIT notices](licenses/account-lookups.txt); the first Phone accounts checks come from [watson](https://github.com/morvein/watson) by morvein, ported with the author's permission; Share link reimplements the methods collected by [ShareTrace](https://github.com/soxoj/sharetrace) (GPL-3.0, started by loaded; no code copied), among them [xeuledoc](https://github.com/Malfrats/xeuledoc)'s Google Drive owner lookup, the commit `.patch` trick documented by [avonture.be](https://www.avonture.be/blog/github-retrieve-email/) and the Notion editor lookup found by SpongeBhav; the Notion account lookup is ported from [notion-py](https://github.com/jamalex/notion-py) (MIT). Places on the case map come from [GeoNames](https://www.geonames.org) (CC BY 4.0), its outline from [Natural Earth](https://www.naturalearthdata.com).
