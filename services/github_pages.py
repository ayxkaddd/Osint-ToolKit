"""Who runs a site hosted on GitHub Pages: the GitHub account behind a custom domain.

A Pages site answers with ``server: GitHub.com`` (behind Cloudflare's proxy it can't be
told). Its owner shows in:

- DNS: a name of the domain (``www``, ``blog``...) pointed at ``<user>.github.io``;
- GitHub's repo search: a repo whose website is the domain, or named after it (Pages sites
  often are); this needs no token (10 searches a minute);
- GitHub's code search, with ``GITHUB_TOKEN``: the repo's ``CNAME`` file, which holds the
  domain when the site is published from a branch;
- the repo's own files, which a site published from a branch serves too: LICENSE (the
  copyright holder), package.json (author, repository), Jekyll's _config.yml
  (github_username), README.md; and source maps of the site's scripts, which keep the
  paths of the computer they were built on (/home/<name>/...).

``find`` does all of it and returns the owners (each with how it is known: ``sure`` when
the site or its repo names the account itself) and the clues (names, emails, the computer's
user) found on the way.
"""
import asyncio
import json
import logging
import re
from typing import Any, Optional
from urllib.parse import quote_plus, urlsplit

import dns.exception
import dns.resolver

from services.entities import norm_email
from utils.browser_client import RequestError

logger = logging.getLogger(__name__)

# names of a domain people point at their Pages site
SUBDOMAINS = ("www", "blog", "docs", "dev", "app", "site", "web", "home", "me", "about", "portfolio", "projects")
# repo files a site published from a branch serves too
REPO_FILES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "package.json", "_config.yml", "README.md")
MAX_MAPS = 6
MAX_WEAK = 3                # repos only named like the site, listed when nothing surer is found
SEARCH = "https://api.github.com/search"
# github.com/<these> are GitHub's own pages, not accounts
NOT_ACCOUNTS = {"about", "apps", "collections", "contact", "enterprise", "explore", "features", "issues", "login",
                "marketplace", "new", "notifications", "orgs", "pages", "pricing", "pulls", "readme", "search",
                "repos", "security", "settings", "users", "site", "sponsors", "topics", "trending", "join", "signup"}
GITHUB_LINK = re.compile(r"(?:(?<![\w.-])(?:www\.|gist\.)?github\.com[/:]|\bgithub:)([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)(?![\w-])"
                         r"|\b([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)\.github\.io\b", re.I)
COPYRIGHT = re.compile(r"Copyright\s*(?:\(c\)|©)?\s*(?:\d{4}(?:\s*[-–,]\s*\d{4})*,?\s+)?([^\n<]{2,80})", re.I)
YAML_FIELD = re.compile(r"^(github_username|repository|author|name|email|twitter_username)\s*:\s*[\"']?([^\"'#\n]+)",
                        re.M)
# a home folder in a source map: /home/<user>/, /Users/<user>/, C:\Users\<user>\
HOME_FOLDER = re.compile(r"(?:/home/|/Users/|[A-Za-z]:(?:\\\\|\\|/)+Users(?:\\\\|\\|/)+)([A-Za-z0-9._-]{2,40})(?=[\\/])")
NOT_HOME_USERS = {"runner", "root", "user", "admin", "ubuntu", "node", "app", "build", "builder", "circleci", "vsts",
                  "travis", "jenkins", "shared", "public", "default", "github", "workspace", "src", "vagrant"}


def _resolve(name: str, kind: str) -> list[str]:
    try:
        return [r.to_text().rstrip(".").strip('"').lower() for r in dns.resolver.resolve(name, kind, lifetime=6)]
    except dns.exception.DNSException:
        return []   # no such record or name, or no answer in time
    except Exception as e:
        logger.warning("DNS %s lookup for %s failed: %s", kind, name, e)
        return []


async def resolve(name: str, kind: str) -> list[str]:
    return await asyncio.to_thread(_resolve, name, kind)


def on_pages(host: str, server: Optional[str] = None) -> bool:
    """Whether GitHub Pages serves the site, by its homepage's server header."""
    return host.endswith(".github.io") or (server or "").strip().lower() == "github.com"


class Owners:
    """GitHub accounts and the clues to who runs the site, as they are found."""

    def __init__(self):
        self.owners: dict[str, dict[str, Any]] = {}
        self.clues: list[dict[str, Any]] = []
        self.files: list[str] = []
        self.problems: list[str] = []

    def owner(self, username: str, how: str, sure: bool, repo: Optional[str] = None, weak: bool = False):
        """``weak``: a repo only named like the site (people copy a site's repo, not as a fork)."""
        if not username or username.lower() in NOT_ACCOUNTS:
            return
        found = self.owners.setdefault(username.lower(), {"username": username, "how": [], "sure": False,
                                                          "weak": True})
        if how not in found["how"]:
            found["how"].append(how)
        found["sure"] = found["sure"] or sure
        found["weak"] = found["weak"] and weak
        if repo and not found.get("repo"):
            found["repo"] = repo

    def clue(self, label: str, value: Any, file: str, kind: Optional[str] = None):
        value = re.sub(r"\s+", " ", str(value or "")).strip(" .,;:\"'")
        if 2 <= len(value) <= 120 and not any(c["label"] == label and c["value"] == value for c in self.clues):
            self.clues.append({"label": label, "value": value, "type": kind, "file": file})

    def links(self, text: str, how: str, sure: bool = False):
        for m in GITHUB_LINK.finditer(text):
            self.owner(m.group(1) or m.group(2), how, sure)

    def as_dict(self) -> dict[str, Any]:
        """Repos only named like the site count when nothing surer was found, the first few."""
        owners = sorted(self.owners.values(), key=lambda o: (not o["sure"], o["weak"], -len(o["how"])))
        if any(o["sure"] for o in owners):
            owners = [o for o in owners if not o["weak"]]
        weak = [o for o in owners if o["weak"]][MAX_WEAK:]
        owners = [{k: v for k, v in o.items() if k != "weak"} for o in owners if o not in weak]
        return {"owners": owners, "clues": self.clues, "files": self.files}


async def from_dns(host: str, found: Owners):
    names = [host] + [f"{sub}.{host}" for sub in SUBDOMAINS if not host.startswith(f"{sub}.")]
    for name, targets in zip(names, await asyncio.gather(*(resolve(n, "CNAME") for n in names)), strict=True):
        for target in targets:
            if target.endswith(".github.io"):
                found.owner(target.removesuffix(".github.io").rsplit(".", 1)[-1],
                            f"DNS: {name} points at {target}", sure=True)


async def search(client, kind: str, query: str, token: Optional[str], found: Owners) -> list[dict[str, Any]]:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    url = f"{SEARCH}/{kind}?q={quote_plus(query)}&per_page=50"
    try:
        response = await client.get(url, headers=headers)
    except RequestError as e:
        found.problems.append(f"GitHub search: {e}")
        return []
    if response.status_code in (403, 429):
        problem = ("GitHub's search limit was reached (10 a minute without a token, 30 with one): "
                   "try again in a minute")
    elif response.status_code == 401:
        problem = "GitHub refused the token (GITHUB_TOKEN in Settings)"
    elif response.status_code != 200:
        problem = f"GitHub search: HTTP {response.status_code}"
    else:
        try:
            return json.loads(response.text).get("items") or []
        except (ValueError, AttributeError):
            problem = "GitHub search: an answer that isn't JSON"
    if problem not in found.problems:
        found.problems.append(problem)
    return []


async def from_repos(host: str, client, token: Optional[str], found: Owners):
    """Repos whose website is the site, or named after it (also as <name> without its TLD)."""
    bare = host.rsplit(".", 1)[0]
    queries = [f'"{host}"', f"{host} in:name"] + ([f"{bare} in:name"] if "." not in bare else [])
    for items in await asyncio.gather(*(search(client, "repositories", q, token, found) for q in queries)):
        for repo in items:
            if not isinstance(repo, dict) or repo.get("fork") or not isinstance(repo.get("owner"), dict):
                continue
            owner, name = repo["owner"].get("login"), str(repo.get("name") or "").lower()
            homepage = (urlsplit(repo.get("homepage") or "").hostname or "").lower().removeprefix("www.")
            if homepage == host:
                found.owner(owner, f"The repo {repo['full_name']} gives {host} as its website", True, repo["full_name"])
            elif name in (host, bare) and repo.get("has_pages"):
                found.owner(owner, f"The repo {repo['full_name']} has the site's name and a Pages site", False,
                            repo["full_name"], weak=True)
    if token:
        for item in await search(client, "code", f'"{host}" filename:CNAME', token, found):
            repo = item.get("repository") if isinstance(item, dict) else None
            if item.get("path") == "CNAME" and isinstance(repo, dict) and isinstance(repo.get("owner"), dict):
                found.owner(repo["owner"].get("login"), f"The CNAME file of {repo['full_name']} holds {host}", True,
                            repo["full_name"])


def _person(value: Any) -> tuple[str, str, str]:
    """package.json's author: "Name <email> (url)" or {name, email, url}."""
    if isinstance(value, dict):
        return str(value.get("name") or ""), str(value.get("email") or ""), str(value.get("url") or "")
    m = re.match(r"\s*([^<(]*?)\s*(?:<([^>]+)>)?\s*(?:\(([^)]+)\))?\s*$", str(value or ""))
    return (m.group(1), m.group(2) or "", m.group(3) or "") if m else ("", "", "")


def read_file(path: str, text: str, found: Owners):
    """What a repo file the site serves says about its owner."""
    file = f"/{path}"
    if path.startswith("LICENSE"):
        for m in COPYRIGHT.finditer(text[:5000]):
            holder = re.sub(r"(?<!\s)\s*(?:All rights reserved|and contributors|<[^<>]*>|\([^()]*\)).*$", "", m.group(1), flags=re.I)
            if not re.search(r"\b(?:notice|holders?|owner|the above|permission)\b", holder, re.I):
                found.clue("Copyright holder", holder, file, "name")
        found.links(text, f"Linked in the site's {file}")
    elif path == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        for who in [data.get("author"), *(data.get("contributors") or [])][:5]:
            name, email, url = _person(who)
            found.clue("Author", name, file, "name")
            if norm_email(email):
                found.clue("Author's email", norm_email(email), file, "email")
            found.links(url, f"The author's link in {file}")
        repo = data.get("repository")
        repo = repo.get("url") if isinstance(repo, dict) else repo
        found.links(str(repo or ""), f"The repository named in {file}", sure=True)
        found.links(json.dumps([data.get("homepage"), data.get("bugs")]), f"Linked in {file}")
    elif path == "_config.yml":
        for key, value in YAML_FIELD.findall(text):
            value = value.strip()
            if key == "github_username":
                found.owner(value, f"github_username in {file}", True)
            elif key == "repository":
                found.links(f"github.com/{value}", f"repository in {file}", sure=True)
            elif key == "email" and norm_email(value):
                found.clue("Email", norm_email(value), file, "email")
            elif key == "twitter_username":
                found.clue("X (Twitter)", value.lstrip("@"), file, "username")
            elif key in ("author", "name") and not value.startswith(("{", "[")):
                found.clue("Author" if key == "author" else "Site's name", value, file, "name" if key == "author" else None)
        found.links(text, f"Linked in {file}")
    else:
        found.links(text, f"Linked in the site's {file}")


def read_source_map(url: str, text: str, found: Owners):
    for user in dict.fromkeys(m.group(1) for m in HOME_FOLDER.finditer(text[:2_000_000])):
        if user.lower() not in NOT_HOME_USERS:
            found.clue("User on the computer it was built on", user, urlsplit(url).path, "username")


def _served(response) -> bool:
    """A file the site serves itself, not a page answering for every path."""
    if response.status_code != 200 or "html" in response.headers.get("content-type", "").lower():
        return False
    start = response.text[:200].lstrip().lower()
    return not start.startswith(("<!doctype", "<html", "<head"))


async def from_files(start: str, scripts: list[str], client, found: Owners):
    urls = [(path, f"{start}/{path}") for path in REPO_FILES]
    urls += [(None, f"{u.split('?')[0]}.map") for u in scripts
             if u.startswith(f"{start}/") and urlsplit(u).path.endswith(".js")][:MAX_MAPS]
    responses = await asyncio.gather(*(client.get(u) for _, u in urls), return_exceptions=True)
    for (path, url), response in zip(urls, responses, strict=True):
        if isinstance(response, BaseException) or not _served(response):
            continue
        found.files.append(urlsplit(url).path)
        if path:
            read_file(path, response.text, found)
        else:
            read_source_map(url, response.text, found)


async def find(host: str, client, start: Optional[str] = None, scripts: Optional[list[str]] = None,
               token: Optional[str] = None) -> dict[str, Any]:
    """{owners: [{username, how: [...], sure, repo}], clues: [{label, value, type, file}],
    files: [...]}, problems: [...]: who runs a GitHub Pages site. ``start``: where the site
    answered; ``scripts``: its own scripts (their source maps are read)."""
    host = host.lower().removeprefix("www.")
    found = Owners()
    if host.endswith(".github.io"):
        found.owner(host.split(".")[0], f"The site's address is {host}", True)
    start = (start or f"https://{host}").rstrip("/")
    parts = urlsplit(start)
    await asyncio.gather(from_dns(host, found), from_repos(host, client, token, found),
                         from_files(f"{parts.scheme}://{parts.netloc}", scripts or [], client, found))
    return {**found.as_dict(), "problems": found.problems}
