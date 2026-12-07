# Security

Back to the [README](../README.md).

- API keys are sent in headers where the service allows it, and request addresses are kept out of the server log, so keys some services take in the address (Shodan, SerpAPI, WhoisXML) aren't logged either.
- Pages only run the toolkit's own script files (a Content-Security-Policy), so a value from a result that slips past escaping can't run as a script. Plugin views use `data-click` instead of inline `onclick` (see [plugins/README.md](../plugins/README.md)).
- A login ends after 24 hours without use (it is renewed while you use the toolkit). **Log out everywhere** (⋮ menu) also ends the sessions in other browsers and any copied login cookie.
- Other websites can link to pages, but can't call the API or submit anything.
