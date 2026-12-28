<div align="center">

# OSINT Toolkit

**Start with an email, username, phone or domain. Follow what it finds. Keep the whole case in one place.**

Self-hosted, free and open source. Runs on your own computer.

[![Stars](https://img.shields.io/github/stars/ayxkaddd/Osint-ToolKit?style=flat)](https://github.com/ayxkaddd/Osint-ToolKit/stargazers)
[![Tests](https://github.com/ayxkaddd/Osint-ToolKit/actions/workflows/tests.yml/badge.svg)](https://github.com/ayxkaddd/Osint-ToolKit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

[**Try the demo in your browser**](https://ayxkaddd.github.io/Osint-ToolKit-demo/) · [Install](#install) · [What it looks up](#what-it-looks-up) · [Screenshots](#screenshots) · [Docs](#docs)

<img width="1000" alt="An email is checked on about 1,380 sites, the username it gives is searched, and each step is added to the case's graph" src="docs/images/demo.webp" />

<sub>The person and everything found here are made up. So is everything in the demo: it looks nothing up.</sub>

</div>

## Why use it

- **It keeps going after the first answer.** Every email, username, phone, domain and IP in a result is clickable, and opens the modules that can look it up. Username search follows other usernames a profile names by itself.
- **It shows how you got there.** The graph grows from left to right, each finding beside the one that led to it. It marks what to look up next and says how strong each link is.
- **It says when it doesn't know.** A site that blocked the check or timed out is "couldn't tell", never "not registered".
- **It is a case file, not a list of hits.** Notes, files, a timeline, a map, the people involved, and a report to print. Every original answer is kept unchanged, with its SHA-256.
- **You can add what's missing.** Paste a `curl` example from any API's docs and it becomes a module, without writing code.

## Install

You need Python 3.11 or newer.

```bash
git clone https://github.com/ayxkaddd/Osint-ToolKit
cd Osint-ToolKit
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app
```

Open http://localhost:8000, create your login, and paste a username or an email in the box at the top. Most modules work right away, without an API key. The dashboard says what the others need.

**What leaves your computer.** Your cases, notes and files stay on it. A lookup asks the sites and services it checks, from your address or through [your proxies](docs/setup.md#proxies), so they see what you search. In the background the toolkit tests its own site checks with made-up accounts. More in [Security](docs/security.md).

## What it looks up

**People**

| Module | What you get | Cost |
| --- | --- | --- |
| Email accounts | Which of [about 1,380 sites](docs/email_modules.md) an email is registered on, with names, pictures and masked phones where a site shows them, and the breaches it is in. No code or password reset is sent | Free |
| Phone accounts | The same for a phone number, on [about 420 sites](docs/phone_modules.md) | Free |
| Username search | Accounts on about 900 sites, or 11,000 with deep search, with names, photos and bios | Free |
| Email finder | Which of 24 mail providers have a mailbox with that username | Free |
| Phone number info | Country, carrier and line type, offline | Free |
| Google account | The Google account behind an email, with [GHunt](docs/setup.md#ghunt) | Free |
| GitHub | Real emails and names from commits, with [GitFive](docs/setup.md#github-analysis-gitfive) | Free |
| Infostealer exposure | Infected computers that leaked logins for an email or username (Hudson Rock) | Free |
| Face search, VK history | VK profiles with a similar face; a VK profile's earlier names and photos | Free |
| OSINT Industries, OathNet, Funstat, HLR | Registered accounts, breach and stealer records, Telegram history, whether a number is live | Paid |

**Websites and networks**

| Module | What you get | Cost |
| --- | --- | --- |
| Website contacts | Emails, phones, company details, accounts and payment IDs from a site's own pages | Free |
| DNS recon | Subdomains, hosting, mail, and analytics IDs shared with other sites | Free, keys add more |
| Shared NS lookup | Other domains on the same name servers, grouped by likely owner | Free |
| IP lookup | Location, network, abuse reports, open services | Free, keys add more |
| WHOIS history | Every archived WHOIS record of a domain | Paid |

**Links and searches**

| Module | What you get | Cost |
| --- | --- | --- |
| Share link | Who shared a TikTok or Instagram link, owns a Google Doc or Notion page, made a Discord invite, and [more](docs/features.md#modules) | Free |
| Payment link | Who a Stripe, SumUp, Revolut, Lydia, monobank or Shopify link pays, without paying | Free |
| Web dorking | Ready searches for a name, email, phone or username, on DuckDuckGo, or Google and Yandex with a key | Free or paid |

Four plugins come with it (crt.sh, GitHub user, Gravatar, Hunter.io), and a searchable directory of other OSINT sites. Some checks need a browser or a login of yours: see [optional account checks](docs/setup.md#optional-account-checks).

## Screenshots

**The graph.** An art account leads to its shop, the shop to a name and a phone number, and the number to more accounts.

<img width="1000" alt="Part of a case's graph: an art account, its website, the person its payment link names, a phone number and the accounts on it" src="docs/images/graph.png" />

**Email accounts.** What the sites say together comes first, then each account.

<img width="1000" alt="Email accounts: names, usernames, a masked phone and a place put together from the sites an email is registered on" src="docs/images/email-accounts.png" />

<details>
<summary><b>More: the case, notes, report, dashboard</b></summary>

**The case** opens on what is known, and what to look up next

<img width="1000" alt="A case's overview" src="docs/images/overview.png" />

**Notes** link to the results and identifiers they are about

<img width="1000" alt="Case notes" src="docs/images/notes.png" />

**The report**, to print or save as PDF. You choose what goes in it

<img width="1000" alt="A case report" src="docs/images/report.png" />

**The dashboard**

<img width="1000" alt="The dashboard" src="docs/images/dashboard.png" />

</details>

## Docs

- [Features](docs/features.md): cases, the graph and every module in detail
- [Setup](docs/setup.md): GHunt, GitFive, Telegram, proxies, keys, running it on a server
- [Email sites](docs/email_modules.md), [phone sites](docs/phone_modules.md), [username sites](docs/username-search.md): what is checked, and how
- [Plugins](plugins/README.md) · [Command-line client](cli/README.md) · [Security](docs/security.md) · [Development](docs/development.md)

## Something broken?

[Open an issue](https://github.com/ayxkaddd/Osint-ToolKit/issues/new/choose). A site that gives a wrong answer is worth reporting too: sites change, and that is how the checks stay right. For a bug, turn on **Settings → Advanced → Debug log**, make it happen again and attach `debug.log`. Keys and what you searched are taken out of it, but read it before you post it. Report security problems [privately](SECURITY.md).

Use it only for research you are allowed to do.

## License and credits

[MIT](LICENSE). The Email accounts checks are also used by [ithil.rest](https://ithil.rest).

<details>
<summary>The projects and data it builds on</summary>

- **Username search:** site lists of [WhatsMyName](https://github.com/WebBreacher/WhatsMyName) (CC BY-SA 4.0) and [Maigret](https://github.com/soxoj/maigret) (MIT)
- **Email finder:** most provider checks are adapted from [mailcat](https://github.com/sharsil/mailcat) (Apache 2.0)
- **Email accounts:** many checks are adapted from [user-scanner](https://github.com/kaifcodec/user-scanner) (MIT) and [holehe](https://github.com/megadose/holehe) (GPL-3.0); breaches come from the free public APIs of [XposedOrNot](https://xposedornot.com) and [LeakCheck](https://leakcheck.io); the Notion lookup is ported from [notion-py](https://github.com/jamalex/notion-py) (MIT)
- **Phone accounts:** the first checks come from [watson](https://github.com/morvein/watson) by morvein, ported with the author's permission; Facebook and OK.ru include their [MIT notices](licenses/account-lookups.txt)
- **Share link:** reimplements the methods collected by [ShareTrace](https://github.com/soxoj/sharetrace) (GPL-3.0, started by loaded; no code copied), among them [xeuledoc](https://github.com/Malfrats/xeuledoc)'s Google Drive owner lookup, the commit `.patch` trick documented by [avonture.be](https://www.avonture.be/blog/github-retrieve-email/) and the Notion editor lookup found by SpongeBhav
- **Payment link:** the method comes from [ShopOSINT](https://github.com/redsecurityfr/ShopOSINT)
- **Case map:** places from [GeoNames](https://www.geonames.org) (CC BY 4.0), outline from [Natural Earth](https://www.naturalearthdata.com)

</details>
