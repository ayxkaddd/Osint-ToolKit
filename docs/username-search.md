# Username search and email providers

How username search picks its sites and how the email provider checks work. Back to the [README](../README.md).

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
