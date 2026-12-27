# Reporting a security problem

Report it privately with [GitHub's form](https://github.com/ayxkaddd/Osint-ToolKit/security/advisories/new), not as a public issue. Say what someone could do with it, how, and on which version (`python main.py --info`). Leave out real keys and anything about real people.

Only the latest `main` gets fixes, so check there first.

## What counts

The toolkit runs on one person's computer or server, with one login. A security problem is something that lets **anyone else** do what they shouldn't, for example:

- use the toolkit or read anything in it without logging in
- make it act from another website the operator has open
- run a script or code, or read files, through something the operator only looked at: a looked-up site, a result, an imported case, or a plugin they haven't approved
- reach the operator's own network through an address someone else chose
- get API keys, sessions or case data out of it, including through `debug.log`

## What is a normal bug

These are worth fixing too, but as a [public issue](https://github.com/ayxkaddd/Osint-ToolKit/issues/new/choose):

- something only the logged-in operator can do, to their own computer (a huge upload, a slow search)
- what a plugin does after the operator approved it: it can do anything the toolkit can
- a problem in a site the toolkit asks: report that to the site

[docs/security.md](docs/security.md) describes how the toolkit protects itself.
