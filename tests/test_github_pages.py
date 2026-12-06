"""Who runs a GitHub Pages site: DNS, GitHub's search and the repo files the site serves.
No network: DNS is answered here, GitHub and the site by a fake client."""
import asyncio
import json

import pytest

from services import github_pages, site_contacts
from services.investigations.cards import read_website
from tests.test_site_contacts import Answer, FakeClient

SITE = "https://jdoe.dev"


class Client(FakeClient):
    """Also records the headers of each request."""

    def __init__(self, answers):
        super().__init__(answers)
        self.headers = []

    async def get(self, url, headers=None):
        self.headers.append((url, headers or {}))
        if url.startswith(SITE):   # the site's files by their whole URL: /LICENSE is not /LICENSE.md
            self.asked.append(("GET", url, None))
            return self.answers.get(url) or Answer(404, "not here", url)
        return await self.request("GET", url, headers=headers)


def repos(*items):
    return Answer(200, {"items": [{"owner": {"login": owner}, "full_name": f"{owner}/{name}", "name": name,
                                   "has_pages": True, **extra} for owner, name, extra in items]})


@pytest.fixture
def dns(monkeypatch):
    records = {}

    async def resolve(name, kind):
        return records.get((name, kind), [])
    monkeypatch.setattr(github_pages, "resolve", resolve)
    return records


def find(client, scripts=(), token=None):
    return asyncio.run(github_pages.find("jdoe.dev", client, SITE + "/", list(scripts), token))


def test_the_owner_from_dns_and_the_repo_whose_website_is_the_site(dns):
    dns[("www.jdoe.dev", "CNAME")] = ["jane-doe.github.io"]
    client = Client({"https://api.github.com/search/repositories": repos(
        ("jane-doe", "site", {"homepage": "https://www.jdoe.dev/"}),
        ("copycat", "jdoe.dev", {}),                     # a copy of the repo, not a fork
        ("forker", "jdoe.dev", {"fork": True}))})
    result = find(client)
    assert [o["username"] for o in result["owners"]] == ["jane-doe"]
    assert result["owners"][0]["sure"] and result["owners"][0]["repo"] == "jane-doe/site"
    assert result["owners"][0]["how"] == ["DNS: www.jdoe.dev points at jane-doe.github.io",
                                          "The repo jane-doe/site gives jdoe.dev as its website"]
    # no token: no code search, and nothing sent as one
    assert not any("/search/code" in url for url, _ in client.headers)
    assert not any("Authorization" in headers for _, headers in client.headers)


def test_a_repo_only_named_like_the_site_may_be_its(dns):
    client = Client({"https://api.github.com/search/repositories": repos(
        ("jdoe", "jdoe.dev", {}), ("other", "jdoe", {"has_pages": False}))})
    owners = find(client)["owners"]
    assert [(o["username"], o["sure"]) for o in owners] == [("jdoe", False)]


def test_the_cname_file_with_a_token(dns):
    client = Client({"https://api.github.com/search/code": Answer(200, {"items": [
        {"path": "CNAME", "repository": {"full_name": "jane-doe/jane-doe.github.io", "owner": {"login": "jane-doe"}}},
        {"path": "docs/links.md", "repository": {"full_name": "someone/notes", "owner": {"login": "someone"}}}]})})
    owners = find(client, token="ghp_test")["owners"]
    assert [(o["username"], o["sure"], o["repo"]) for o in owners] == [("jane-doe", True, "jane-doe/jane-doe.github.io")]
    assert all(h.get("Authorization") == "Bearer ghp_test" for url, h in client.headers if "api.github.com" in url)
    code = next(url for url, _ in client.headers if "/search/code" in url)
    assert "q=%22jdoe.dev%22+filename%3ACNAME" in code


def test_the_repo_files_the_site_serves(dns):
    package = {"name": "site", "author": "Jane Doe <janedoe.dev@jdoe-mail.test> (https://github.com/jane-doe)",
               "repository": {"type": "git", "url": "git+https://github.com/jane-doe/site.git"}}
    source_map = json.dumps({"sources": ["webpack:///C:\\Users\\janed\\code\\site\\src\\app.js",
                                         "/home/runner/work/site/node_modules/react/index.js"]})
    client = Client({
        f"{SITE}/LICENSE": Answer(200, "MIT License\n\nCopyright (c) 2024-2025 Jane Doe\n\nPermission is hereby granted"
                                       " ... The above copyright notice", content_type="application/octet-stream"),
        f"{SITE}/package.json": Answer(200, package, content_type="application/json"),
        f"{SITE}/_config.yml": Answer(200, "title: Notes\ngithub_username: jane-doe\ntwitter_username: '@jdoe_tw'\n",
                                      content_type="text/yaml"),
        f"{SITE}/README.md": Answer(200, "<!DOCTYPE html><html>a page for every path</html>"),
        f"{SITE}/assets/app.js.map": Answer(200, source_map, content_type="application/json"),
    })
    result = find(client, scripts=[f"{SITE}/assets/app.js?v=3", "https://cdn.test/lib.js"])
    owner = result["owners"][0]
    assert owner["username"] == "jane-doe" and owner["sure"]
    assert "The repository named in /package.json" in owner["how"] and "github_username in /_config.yml" in owner["how"]
    clues = {(c["label"], c["value"], c["type"], c["file"]) for c in result["clues"]}
    assert clues == {("Copyright holder", "Jane Doe", "name", "/LICENSE"),
                     ("Author", "Jane Doe", "name", "/package.json"),
                     ("Author's email", "janedoe.dev@jdoe-mail.test", "email", "/package.json"),
                     ("X (Twitter)", "jdoe_tw", "username", "/_config.yml"),
                     # the build computer's user; GitHub's own builder ("runner") is no one's
                     ("User on the computer it was built on", "janed", "username", "/assets/app.js.map")}
    # a page answering for any path is not the repo's README; other sites' scripts aren't read
    assert result["files"] == ["/LICENSE", "/package.json", "/_config.yml", "/assets/app.js.map"]
    assert not any(url.startswith("https://cdn.test") for url, _ in client.headers)


def test_github_links_are_accounts_not_githubs_own_pages():
    found = github_pages.Owners()
    found.links("see https://docs.github.com/en/pages, https://api.github.com/repos/x/y, github.com/features, "
                "git@github.com:jane-doe/site.git and https://jdoe.github.io/blog", "test")
    assert list(found.owners) == ["jane-doe", "jdoe"]


def test_githubs_search_limit_is_said(dns):
    client = Client({"https://api.github.com/search/repositories": Answer(403, {"message": "API rate limit exceeded"})})
    result = find(client)
    assert result["owners"] == []
    assert result["problems"] == ["GitHub's search limit was reached (10 a minute without a token, 30 with one): "
                                  "try again in a minute"]


def pages_home(body):
    answer = Answer(200, body, SITE + "/")
    answer.headers["server"] = "GitHub.com"
    return answer


def test_website_contacts_on_github_pages(dns, monkeypatch):
    dns[("jdoe.dev", "CNAME")] = []
    dns[("blog.jdoe.dev", "CNAME")] = ["jane-doe.github.io"]
    client = Client({
        f"{SITE}/package.json": Answer(200, {"author": {"name": "Jane Doe", "email": "janedoe.dev@jdoe-mail.test"}},
                                       content_type="application/json"),
        f"{SITE}/": pages_home('<a href="https://github.com/jane-doe">My code</a> <a href="https://t.me/jdoe_chan">TG</a>'),
    })
    result = asyncio.run(site_contacts.lookup("jdoe.dev", client))
    assert "GitHub Pages" in result["site"]["platforms"]
    owner = result["accounts"][0]
    assert (owner["site"], owner["name"], owner["sure"]) == ("GitHub", "jane-doe", True)
    assert owner["runs_site"] == ["DNS: blog.jdoe.dev points at jane-doe.github.io",
                                  "The only GitHub account the site links to"]
    assert owner["entities"]["username"] == ["jane-doe"]
    # the author's email from the repo's files is one of the site's contacts
    assert {"email": "janedoe.dev@jdoe-mail.test", "page": "/package.json"} in result["site"]["emails"]
    assert result["github_pages"]["clues"][0]["value"] == "Jane Doe"

    cards = read_website(result, "lookup_website", ["domain:jdoe.dev"])
    account = next(c for c in cards if c["kind"] == "account")
    assert account["relation"] == "runs the site" and account["category"] == "runs the site"
    assert ["Runs the site", "DNS: blog.jdoe.dev points at jane-doe.github.io, The only GitHub account the site links to"] \
        in account["facts"]
    assert ["Author", "Jane Doe"] in cards[0]["facts"]


def test_the_only_github_link_on_a_pages_site_may_be_its_owner(dns):
    client = Client({f"{SITE}/": pages_home('<a href="https://github.com/jane-doe/">GitHub</a>')})
    owner = asyncio.run(site_contacts.lookup("jdoe.dev", client))["accounts"][0]
    assert (owner["name"], owner["sure"], owner["runs_site"]) == ("jane-doe", False,
                                                                  ["The only GitHub account the site links to"])


def test_a_site_elsewhere_is_not_asked_about(dns):
    client = Client({f"{SITE}/": Answer(200, '<a href="https://github.com/jane-doe">GitHub</a>', SITE + "/")})
    result = asyncio.run(site_contacts.lookup("jdoe.dev", client))
    assert "github_pages" not in result and "runs_site" not in result["accounts"][0]
    assert not any("api.github.com" in url for url, _ in client.headers)
