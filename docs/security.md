# Security

Back to the [README](../README.md). To report a problem, see [SECURITY.md](../SECURITY.md).

- API keys are sent in headers where the service allows it, and request addresses are kept out of the server log, so keys some services take in the address (Shodan, SerpAPI, WhoisXML) aren't logged either.
- `debug.log` is written only when you ask for it (**Settings → Advanced → Debug log**, or `python main.py --debug`). Values from `.env`, what you searched, emails, phone numbers and tokens are taken out of it, and addresses are cut to their host. A name in a site's own error text can remain, so read it before you share it.
- Pages only run the toolkit's own script files (a Content-Security-Policy), so a value from a result that slips past escaping can't run as a script. Plugin views use `data-click` instead of inline `onclick` (see [plugins/README.md](../plugins/README.md)).
- A login ends after 24 hours without use (it is renewed while you use the toolkit). **Log out everywhere** (⋮ menu) also ends the sessions in other browsers and any copied login cookie.
- Other websites can link to pages, but can't call the API or submit anything.
- Addresses someone else chose (a looked-up site's redirects, pictures in results, saved pages, unreviewed plugins) are not followed to this computer or its network. DNS recon and the shared NS lookup skip private addresses unless **Visit private network addresses** is on.
- Under the API, a browser can load files and reports by itself; everything else answers only the app's own requests, so a picture address in looked-up data can't start a lookup.
- A plugin from someone else that runs code, reads any setting or connects to a local address stays off until you review it, and only what the review shows is run. An enabled Python plugin can do anything the toolkit can.
- `.env`, the Telegram session, the investigations and downloaded media are made readable by your account only.
- A case's log and hashes show accidents and later changes. They can't prove to somebody else that the whole log wasn't made again on your computer; for that, give them the SHA-256 of an export's `manifest.sha256` when you make it.
