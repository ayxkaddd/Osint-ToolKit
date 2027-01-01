# Setup

Installing the toolkit and setting up the modules that need a key, a tool or a login. Back to the [README](../README.md).

## Installation

Python 3.11 or newer (the command-line client below also runs on 3.10).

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

`python main.py` starts the same server and has two options for [reporting a problem](../README.md#reporting-a-problem): `--debug` also writes `debug.log` in this folder, and `--info` prints the versions. `--host` and `--port` set the address. **Settings → Advanced → Debug log** turns the same log on and off while the toolkit runs, however you started it.

Behind a reverse proxy (nginx, Caddy) that adds the client address to `X-Forwarded-For`, set `TRUST_PROXY_HEADERS=true` in `.env` so the login limit counts each client separately. If the proxy runs on another machine, also start uvicorn with `--forwarded-allow-ips <proxy address>`. When the proxy serves HTTPS, the login cookie is sent over HTTPS only, without setting anything (`COOKIE_SECURE=true` forces that).

5. The setup page opens on first start: create the admin login, and you are in. On the computer the server runs on it opens as it is; from another computer (a server on `0.0.0.0`, Docker), open the setup link printed in the server console (`/setup?token=...`), so nobody else who reaches the port can create the admin account. A reverse proxy on the same computer is recognised by what it sends; a hand-made configuration that adds no forwarding headers and speaks HTTP/1.1 to the toolkit is not, so finish setup before exposing it. API keys and tool paths are added on the Settings page when you need them (it writes `.env` - see `.env.example` for all keys).

The CSS is prebuilt (`static/css/tailwind.css`). After changing templates, rebuild it with `npm install && npm run build:css`.

## Command-line client

`osint` works with the same investigations from a terminal: list them, show results and identifiers, run lookups and watch their answers arrive, export cases. It talks to a running server over its API, so you can use it on another computer too. Install it with [pipx](https://pipx.pypa.io) (or `uv tool install` with the same address) on Windows, macOS or Linux:

```bash
pipx install "git+https://github.com/ayxkaddd/Osint-ToolKit#subdirectory=cli"
osint login http://127.0.0.1:8000
osint list
osint lookup someone@example.com             # pick the modules to run, then see what each one answers
```

`osint lookup` asks which modules to run (nothing is ticked at first, since some cost money), then prints each answer when it finishes; streaming lookups such as username search print what they find as it arrives, like the web page. In scripts, `-m holehe,gravatar` names the modules instead. Read commands take `--json` for `jq`. All commands are in [cli/README.md](../cli/README.md).

## Module setup

Modules without an entry below need no setup. The dashboard marks any module that is missing a key or tool, with a link to fix it.

### GitHub Analysis (GitFive)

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

### GHunt

Install [GHunt](https://github.com/mxrch/GHunt) and run its `login` as the user that runs the server. Then set its paths in Settings (or `.env`), like GitFive:

```
GHUNT_VENV_PATH=/path/to/GHunt/venv
GHUNT_SCRIPT_PATH=/path/to/GHunt/main.py
```

With neither set, the `ghunt` command on the PATH is used.

### Telegram (Funstat media, VK history)

1. Create an app at https://my.telegram.org/apps and set `TG_API_ID` / `TG_API_HASH` (and `TG_PHONE_NUMBER`).
2. Open `/telegram_auth` in the toolkit and log in with the code Telegram sends you.

Funstat itself also needs `FUNSTAT_API_KEY`.

### DNS Recon and Shared NS Lookup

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

### Proxies

Settings → **Proxies** sends the modules that query websites directly through proxies: Username Search, DNS Recon (crt.sh, subfinder, httpx), Shared NS Lookup, Website contacts, Payment link, Face Search, Cavalier, WHOIS History and the t.me profile. OSINT Industries, Funstat, HLR, SerpAPI, GHunt, the Telegram connection and port scans stay direct. WHOIS lookups have their own switch (Settings → Modules → WHOIS → "Send WHOIS lookups through the proxy pool").

- Off by default. Paste your own proxies, one per line: `ip:port`, `http://user:pass@host:port` or `socks5://host:port` (HTTP, HTTPS, SOCKS4 and SOCKS5).
- Without enough of your own, free public proxies are fetched from [monosans/proxy-list](https://github.com/monosans/proxy-list) and only the fast, working ones are used. Many sites block free proxies, so a username search can find fewer accounts through them; paid residential proxies work much better.
- Proxies are tested in the background, never during a search, and a request whose proxies fail goes out directly, so searches take about as long as without them.

### Optional account checks

Email accounts and Phone accounts work without any setup. A few of their sites need a browser or a login of yours; until you set them up they are skipped, and the page says so.

- **Samsung** uses a free headless Chrome or Chromium by default. Install Chrome, or run `python -m patchright install chromium`, then `python -m services.samsung_browser setup` to prepare its local speech model. **Settings → Advanced → Samsung** can use a visible browser or paid [Anti-captcha](https://anti-captcha.com) instead; only the selected way runs. A rejected CAPTCHA is "couldn't tell", and no way always gets through. See [Samsung setup and limits](samsung_free_browser.md).
- **Apple** says whether an address has an account without a browser. Its masked trusted phone numbers are a separate, slower step, off until you turn on **Settings → Modules → Apple phone numbers** (`APPLE_PHONES` in `.env`): it needs Chrome and a GPU, works better with residential or mobile proxies saved under Proxies, and doesn't always get through.
- **Snapchat** is off until you turn it on in **Settings → Advanced → Snapchat browser**. It uses installed Chrome or Chromium, or `python -m playwright install chromium`.
- **Amazon**, **Trip.com** and **The New York Times** need Google Chrome or Chromium. Trip.com and The New York Times also need `Xvfb` (Linux): the browser opens on a private display of its own, so no window appears.
- **Rambler** asks its mail server whether a mailbox exists (no message is sent), so it needs outgoing port 25, which many home providers block.
- **CaratLane** uses Lightpanda (Linux and macOS): `python scripts/install_lightpanda.py`.
- **Zenoti**: about 120 smaller booking sites are asked only with **Check every Zenoti booking site** on in Settings, because they make searches slower.
- **OK.ru and Lidl** go through the proxy pool (Settings → **Proxies**), like the other checks.
- **Akamai and Cloudflare sites** need the optional [web-re-toolkit](https://github.com/proofofbots/web-re-toolkit) and [cloudflare-challenge-solver](https://github.com/proofofbots/cloudflare-challenge-solver).
- **With your own session or key**: Microsoft Teams, Duolingo, GitLab, Dropbox, FitOn, Trello and Voxer show the person behind an address. Voxer needs `VOXER_SESSION_KEY` and `VOXER_ROUTER`; its cookies are optional. Duolingo and FitOn match contacts and share their sessions between Email and Phone accounts: use throwaway accounts, because the service may suggest that account to the owner.

### Paid API modules

| Module | Key | Get it from |
| --- | --- | --- |
| OSINT Industries | `OSINT_INDUSTRIES_API_KEY` | osint.industries |
| WHOIS History | `WHOIS_XML_API_KEY` | whoisxmlapi.com (checking how many records exist is free) |
| Phone Lookup (HLR) | `SEVEN_API_KEY` | seven.io |
| Web Search | `SERPAPI_KEY` | serpapi.com (dork links work without it) |
| IP Lookup (optional) | `IPINFO_API_TOKEN`, `ABUSEIPDB_API_KEY`, `SHODAN_API_KEY` | ipinfo.io, abuseipdb.com, shodan.io |
