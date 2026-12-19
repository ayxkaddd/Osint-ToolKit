# Email modules

<!-- Made by `python -m services.email_accounts docs` from services/email_checks.yaml and the
     code checks in services/email_accounts.py. Don't edit by hand: a test fails when it's out of step. -->

The Email accounts module (`/email-accounts`) asks 722 sites whether an address is registered there, through sign-up, sign-in or Samsung's send-free recovery options: nothing reaches the address's owner (no codes, resets, login attempts or sign-ups that could go through). Each answer is registered, not registered, couldn't tell (with why) or not asked. A full search also lists the data breaches the address is in (XposedOrNot and LeakCheck, free, no key; `EMAIL_BREACHES` turns it off).

**Returns** is what a registered answer adds besides "registered". "Signs in with" is how the account signs in (password, Google, Apple, a code...). Firebase, Clerk and AWS Cognito sites are asked through those services' own sign-in first step, with the site's public key; Okta sites through its identify step, which names an account before the password. VTEX stores are asked through their checkout's first step, which fills in a buyer's profile from the address (masked).

## Checks that use your sessions or keys

Credentials are never sent through the proxy pool. These checks are never used by the background self-test.

- **FitOn** (`fiton`): `FITON_TOKEN` for the profile
- **MapMyWalk** (`mapmywalk`): Optional `MAPMY_TOKEN` + `MAPMY_API_KEY` for the profile
- **Duolingo** (`duolingo`): `DUOLINGO_JWT` or `DUOLINGO_AUTOCREATE`; not asked without them
- **Dropbox** (`dropbox`): `DROPBOX_COOKIES` + `DROPBOX_USER_AGENT` for the name
- **GitLab** (`gitlab`): `GITLAB_TOKEN`; not asked without it
- **Google** (`google`): The GHunt session, once allowed in Email finder
- **Samsung** (`samsung`): `ANTICAPTCHA_API_KEY` (up to three paid CAPTCHA tasks per lookup); skipped without it; never automatically self-tested
- **Microsoft Teams** (`teams`): `TEAMS_TOKEN` (and `TEAMS_REGION`, or `TEAMS_SKYPE_TOKEN` for a personal account); not asked without it
- **Upwork** (`upwork`): The Cloudflare solver (CLOUDFLARE_SOLVER_BIN); skipped without it

## By category

### Adult (6)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [FapRoulette](https://faproulette.co) | `faproulette` | Sign-up form | Registered or not |  |
| [Pornhub](https://pornhub.com) | `pornhub` | Sign-up form | Registered or not | Says nothing about addresses it treats as undeliverable (test@gmail.com among them) |
| [SuperPorn](https://superporn.com) | `superporn` | Sign-up form | Registered or not |  |
| [XNXX](https://xnxx.com) | `xnxx` | Sign-up form | Registered or not |  |
| [XVideos](https://xvideos.com) | `xvideos` | Sign-up form | Registered or not |  |
| [Xxxtik](https://xxxtik.com) | `xxxtik` | Firebase sign-in | Signs in with |  |

### Communication (17)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Call Control](https://callcontrol.com) | `callcontrol` | Firebase sign-in | Signs in with |  |
| [Caller ID Faker](https://calleridfaker.com) | `calleridfaker` | Firebase sign-in | Signs in with |  |
| [Caller Location (OnexSoftech)](https://onexsoftech.com) | `callerlocation` | Firebase sign-in | Signs in with |  |
| [CorrLinks](https://corrlinks.com) | `corrlinks` | Firebase sign-in | Signs in with |  |
| [FreedomPop](https://freedompop.com) | `freedompop` | Firebase sign-in | Signs in with |  |
| [JusTalk](https://justalk.com) | `justalk` | Firebase sign-in | Signs in with |  |
| [Movistar Colombia](https://movistar.com.co) | `movistar` | Firebase sign-in | Signs in with |  |
| [mysms](https://mysms.com) | `mysms` | Firebase sign-in | Signs in with |  |
| [OTO Free Call](https://openvacs.com) | `oto` | Firebase sign-in | Signs in with |  |
| [PrivacyStar](https://privacystar.com) | `privacystar` | Firebase sign-in | Signs in with |  |
| [Private SMS Box](https://privatesmsbox.com) | `privatesmsbox` | Firebase sign-in | Signs in with |  |
| [Textable](https://textable.app) | `textable` | Firebase sign-in | Signs in with |  |
| [TextPlus](https://textplus.com) | `textplus` | Firebase sign-in | Signs in with |  |
| [Texty](https://texty.com) | `texty` | Firebase sign-in | Signs in with |  |
| [TrueContact](https://truecontact.me) | `truecontact` | Firebase sign-in | Signs in with |  |
| [WePhone](https://wephoneapp.com) | `wephone` | Firebase sign-in | Signs in with |  |
| [Whoscall](https://whoscall.com) | `whoscall` | Firebase sign-in | Signs in with |  |

### Dating (7)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Azar](https://azarlive.com) | `azar` | Firebase sign-in | Signs in with |  |
| [Boo](https://boo.world) | `boo` | Firebase sign-in | Signs in with |  |
| [Casual Dating](https://gethookup.app) | `gethookup` | Firebase sign-in | Signs in with |  |
| [E-kontakti](https://e-kontakti.fi) | `ekontakti` | Sign-up form | Registered or not |  |
| [HappyPancake](https://happypancake.se) | `happypancake` | Sign-up form | Registered or not |  |
| [LoveNudge](https://lovenudgeapp.com) | `lovenudge` | Sign-up form | Registered or not |  |
| [OkCupid](https://okcupid.com) | `okcupid` | Sign-up form | Registered or not |  |

### Dev (3)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [HackerEarth](https://hackerearth.com) | `hackerearth` | Sign-up form | Registered or not |  |
| [Hugging Face](https://huggingface.co) | `huggingface` | Sign-up form | Registered or not |  |
| [Wondershare](https://wondershare.com) | `wondershare` | Sign-up form | Registered or not |  |

### Education (1)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Silid](https://silid.co) | `silid` | Firebase sign-in | Signs in with |  |

### Email (3)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Proton Mail](https://proton.me) | `proton` | Sign-in step | Key fingerprint, Key created | Also an address on a custom domain hosted at Proton |
| [Rambler ID](https://rambler.ru) | `rambler` | Sign-up form | Registered or not |  |
| [Yandex ID](https://yandex.com) | `yandex` | Sign-in step | Signs in with, Preferred, Two-factor (RFC) |  |

### Entertainment (35)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [AniSakura](https://anisakura.xyz) | `anisakura` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [ARY Plus](https://aryplus.tv) | `aryplus` | Firebase sign-in | Signs in with |  |
| [Atime](https://atime.live) | `atime` | Firebase sign-in | Signs in with |  |
| [Bigo Live](https://bigo.tv) | `bigo` | Firebase sign-in | Signs in with |  |
| [Botify AI](https://botify.ai) | `botify` | Firebase sign-in | Signs in with |  |
| [CapCut](https://capcut.com) | `capcut` | Sign-in step | Registered or not |  |
| [CBR](https://cbr.com) | `cbr` | Sign-up form | Registered or not |  |
| [ChatMate](https://chatmate.tv) | `chatmate` | Firebase sign-in | Signs in with |  |
| [Collider](https://collider.com) | `collider` | Sign-up form | Registered or not |  |
| [Crowdparty](https://crowdparty.app) | `crowdparty` | Firebase sign-in | Signs in with |  |
| [DinDonDan](https://dindondan.app) | `dindondan` | Firebase sign-in | Signs in with |  |
| [Disney account (ESPN, Disney+, Hulu)](https://espn.com) | `disney` | Sign-in step | Registered or not |  |
| [Dreamina](https://dreamina.capcut.com) | `dreamina` | Sign-in step | Registered or not |  |
| [Goodreads](https://goodreads.com) | `goodreads` | Sign-up form | Registered or not |  |
| [JustWatch](https://justwatch.com) | `justwatch` | Firebase sign-in | Signs in with |  |
| [MovieWeb](https://movieweb.com) | `movieweb` | Sign-up form | Registered or not |  |
| [Muah AI](https://muah.ai) | `muah` | Firebase sign-in | Signs in with |  |
| [MyAnimeList](https://myanimelist.net) | `myanimelist` | Sign-up form | Registered or not |  |
| [Myhartono](https://myhartono.com) | `myhartono` | Firebase sign-in | Signs in with |  |
| [myTV SUPER](https://mytvsuper.com) | `mytvsuper` | Firebase sign-in | Signs in with |  |
| [Nebula](https://nebula.tv) | `nebula` | Sign-up form | Registered or not |  |
| [Perfect AI Hairstyles](https://perfect-ai-hairstyles.app) | `perfect_ai_hairstyles` | Firebase sign-in | Signs in with |  |
| [Playcast](https://playcast.io) | `playcast` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Plex](https://plex.tv) | `plex` | Sign-up form | Registered or not |  |
| [Prosto TV](https://prosto.tv) | `prosto` | Firebase sign-in | Signs in with |  |
| [Screen Rant](https://screenrant.com) | `screenrant` | Sign-up form | Registered or not |  |
| [SoulGen](https://soulgen.ai) | `soulgen` | Firebase sign-in | Signs in with |  |
| [Streamlinehq](https://streamlinehq.com) | `streamlinehq` | Firebase sign-in | Signs in with |  |
| [Sun NXT](https://sunnxt.com) | `sunnxt` | Sign-in step | Subscription, Account type |  |
| [SuperLive](https://superlivechat.tv) | `superlivechat` | Firebase sign-in | Signs in with |  |
| [SweetDream](https://sweetdream.ai) | `sweetdream` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Talkie](https://talkie-ai.com) | `talkie` | Firebase sign-in | Signs in with |  |
| [Tubi](https://tubi.tv) | `tubi` | Sign-up form | Registered or not |  |
| [VinoLive](https://vinolive.chat) | `vinolive` | Firebase sign-in | Signs in with |  |
| [Watchparty](https://watchparty.me) | `watchparty` | Firebase sign-in | Signs in with |  |

### Finance (13)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Antevo Wealth](https://antevo.ch) | `antevo` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [CagnUp](https://cagnotte.app) | `cagnup` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [CoriBank](https://coribank.app) | `coribank` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [MemoryBank](https://mymemorybank.app) | `memorybank` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Mypips](https://mypips.app) | `mypips` | Firebase sign-in | Signs in with |  |
| [onebank](https://onebank.com.au) | `onebank` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Realie](https://realie.ai) | `realie` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [rePocket](https://repocket.co) | `repocket` | Firebase sign-in | Signs in with |  |
| [SnapCheck](https://snapcheck.ch) | `snapcheck` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [SquareDonations](https://squaredonations.com) | `squaredonations` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Suburb Data](https://suburbdata.com.au) | `suburbdata` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Trader.dev](https://trader.dev) | `trader` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Vinovest](https://vinovest.co) | `vinovest` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |

### Fitness (1)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Fitness Blender](https://fitnessblender.com) | `fitnessblender` | Sign-up form | Registered or not |  |

### Food (16)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Arby's](https://arbys.com) | `arbys` | Sign-in step | Name, Signs in with, Phone sign-in, Email verified (MFA), Phone verified (MFA) |  |
| [Avinka](https://avinkadelivery.com) | `avinka` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Bauducco](https://bauducco.com.br) | `bauducco` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Bretas](https://bretas.com.br) | `bretas` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Buffalo Wild Wings](https://buffalowildwings.com) | `buffalowildwings` | Sign-in step | Name, Signs in with, Phone sign-in, Email verified (MFA), Phone verified (MFA) |  |
| [Decanter](https://decanter.com.br) | `decanter` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [DoorDash](https://doordash.com) | `doordash` | Code (sign-in step) | Registered or not; masked phone's last two digits and sign-in providers when available | Only the email-first lookup in a fresh session; stops before entering a phone number, sending a code, authentication or sign-up; never automatically self-tested |
| [Dunkin'](https://dunkindonuts.com) | `dunkin` | Sign-in step | Name, Signs in with, Phone sign-in, Email verified (MFA), Phone verified (MFA) |  |
| [GBarbosa](https://gbarbosa.com.br) | `gbarbosa` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [La Colonia](https://lacolonia.com) | `lacolonia` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Makro Perú](https://plazavea.com.pe) | `makro_pe` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Menupp](https://menupp.co) | `menupp` | Firebase sign-in | Signs in with |  |
| [Metro (Perú)](https://metro.pe) | `metro_pe` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Myrealfood](https://myrealfood.app) | `myrealfood` | Firebase sign-in | Signs in with |  |
| [Plaza Vea](https://plazavea.com.pe) | `plazavea` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Sonic Drive-In](https://sonicdrivein.com) | `sonic` | Sign-in step | Name, Signs in with, Phone sign-in, Email verified (MFA), Phone verified (MFA) |  |

### Gaming (37)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Addicting Games](https://addictinggames.com) | `addictinggames` | Sign-up form | Registered or not |  |
| [Barricade](https://barricade.gg) | `barricade` | Firebase sign-in | Signs in with |  |
| [Betterlaunch](https://betterlaunch.co) | `betterlaunch` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Chess.com](https://chess.com) | `chess` | Sign-up form | Registered or not |  |
| [CrazyGames](https://crazygames.com) | `crazygames` | Firebase sign-in | Signs in with |  |
| [Crisordemparanormal](https://crisordemparanormal.com) | `crisordemparanormal` | Firebase sign-in | Signs in with |  |
| [Deck-maker](https://deck-maker.com) | `deckmaker` | Firebase sign-in | Signs in with |  |
| [Dreamborn](https://dreamborn.ink) | `dreamborn` | Firebase sign-in | Signs in with |  |
| [Electronic Arts](https://ea.com) | `ea` | Sign-up form | Registered or not |  |
| [Episodehive](https://episodehive.com) | `episodehive` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Fishingpoints](https://fishingpoints.app) | `fishingpoints` | Firebase sign-in | Signs in with |  |
| [Foony](https://foony.com) | `foony` | Firebase sign-in | Signs in with |  |
| [Frontofficesports](https://frontofficesports.com) | `frontofficesports` | Firebase sign-in | Signs in with |  |
| [Game Jolt](https://gamejolt.com) | `gamejolt` | Sign-up form | Registered or not |  |
| [Game Rant](https://gamerant.com) | `gamerant` | Sign-up form | Registered or not |  |
| [Gamesheet](https://gamesheet.app) | `gamesheet` | Firebase sign-in | Signs in with |  |
| [Gankster](https://gankster.gg) | `gankster` | Firebase sign-in | Signs in with |  |
| [Gd](https://gd.games) | `gd` | Firebase sign-in | Signs in with |  |
| [GT: Speed Club (racing game)](https://gt-club.firebaseapp.com) | `gtspeedclub` | Firebase sign-in | Signs in with |  |
| [Hoplay](https://hoplay.online) | `hoplay` | Firebase sign-in | Signs in with |  |
| [LootBar](https://lootbar.gg) | `lootbar` | Firebase sign-in | Signs in with |  |
| [Medal](https://medal.tv) | `medal` | Sign-in step | Registered or not |  |
| [Nexus](https://nexus.gg) | `nexus` | Firebase sign-in | Signs in with |  |
| [Ninabet3](https://ninabet3.co) | `ninabet3` | Firebase sign-in | Signs in with |  |
| [Noff](https://noff.gg) | `noff` | Firebase sign-in | Signs in with |  |
| [Pickfinder](https://pickfinder.app) | `pickfinder` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Piltoverarchive](https://piltoverarchive.com) | `piltoverarchive` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [RK9](https://rk9.gg) | `rk9` | Firebase sign-in | Signs in with |  |
| [Rosebud AI](https://rosebud.ai) | `rosebud` | Firebase sign-in | Signs in with |  |
| [RustLabs](https://rustlabs.ai) | `rustlabs` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Showzone](https://showzone.gg) | `showzone` | Firebase sign-in | Signs in with |  |
| [Smartbet](https://smartbet.gg) | `smartbet` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Smash Karts](https://smashkarts.io) | `smashkarts` | Firebase sign-in | Signs in with |  |
| [Stabfish2](https://stabfish2.io) | `stabfish2` | Firebase sign-in | Signs in with |  |
| [TheGamer](https://thegamer.com) | `thegamer` | Sign-up form | Registered or not |  |
| [Topdeck](https://topdeck.gg) | `topdeck` | Firebase sign-in | Signs in with |  |
| [Topia](https://topia.io) | `topia` | Firebase sign-in | Signs in with |  |

### Health (31)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Argus](https://argusfitness.com) | `argus` | Sign-in step | Has a password; then name, gender, join date, picture and Azumio ID (via a throwaway session the toolkit makes) |  |
| [Arketa](https://arketa.co) | `arketa` | Firebase sign-in | Signs in with |  |
| [CareConnect](https://care-connect.pl) | `careconnect` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Cdcare](https://cdcare.app) | `cdcare` | Firebase sign-in | Signs in with |  |
| [Doctonica](https://doctonica.com) | `doctonica` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Drogal](https://drogal.com.br) | `drogal` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Farmácia Indiana](https://farmaciaindiana.com.br) | `farmaciaindiana` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Femometer](https://femometer.com) | `femometer` | Sign-in step | User id, Server |  |
| [Finch](https://finchcare.com) | `finch` | Firebase sign-in | Signs in with |  |
| [FitOn](https://fitonapp.com) | `fiton` | Sign-in step | Registered or not; then username, picture, city, birthday, gender and FitOn ID | needs `FITON_TOKEN` for the profile |
| [FitOn Health (Peerfit)](https://fitonhealth.com) | `fitonhealth` | Sign-in step | Employer sponsor ID |  |
| [Form AI](https://tryformai.app) | `formai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Hand & Stone](https://handandstone.com) | `handandstone` | Sign-in step | Zenoti password, Suspended |  |
| [Interdental](https://lojainterdental.com.br) | `interdental` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [iYoni](https://iyoni.pl) | `iyoni` | Firebase sign-in | Signs in with |  |
| [Libresse Brasil](https://libresse.com.br) | `libresse_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [MapMyWalk](https://mapmywalk.com) | `mapmywalk` | Code (sign-in step) | Registered or not; with the session: username, name, picture, place, join date, last active | Under Armour's MapMy apps; with your MapMy session, the account's profile; needs Optional `MAPMY_TOKEN` + `MAPMY_API_KEY` for the profile |
| [Medicinal na Web](https://medicinalnaweb.com.br) | `medicinalnaweb` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Medisearch](https://medisearch.io) | `medisearch` | Firebase sign-in | Signs in with |  |
| [Mifarma](https://mifarma.com.pe) | `mifarma` | Firebase sign-in | Signs in with |  |
| [Period Tracker](https://period-tracker.com) | `periodtracker` | Sign-up form | Registered or not |  |
| [Preço Popular](https://precopopular.com.br) | `precopopular` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Rocketgoal](https://rocketgoal.io) | `rocketgoal` | Firebase sign-in | Signs in with |  |
| [Sleep Cycle](https://sleepcycle.com) | `sleepcycle` | Sign-in step | Registered or not |  |
| [SmileGeni 3D](https://smilegeni.com.au) | `smilegeni` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [SobrietyHub](https://sobrietyhub.app) | `sobrietyhub` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [TENA Brasil](https://tena.com.br) | `tena_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Top Doctors ES](https://topdoctors.es) | `topdoctorses` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Top Doctors UK](https://topdoctors.co.uk) | `topdoctorsuk` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Topdoctors](https://topdoctors.com.co) | `topdoctors` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Vagaro](https://vagaro.com) | `vagaro` | Code (sign-up form) | Name, phone, city, picture, user ID | The Vagaro account behind an address (salons, spas, fitness bookings): its booking page's customer lookup returns the name, cell, city and photo, no session |

### Learning (35)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Academia.edu](https://academia.edu) | `academia` | Sign-in step | Name | The homepage's own "has account" check (returns the account's first name); sends nothing |
| [Alison](https://alison.com) | `alison` | Sign-up form | Registered or not |  |
| [ALLEN](https://allen.in) | `allen` | Sign-in step | Registered or not |  |
| [Annaabi.ee](https://annaabi.ee) | `annaabi` | Sign-up form | Registered or not |  |
| [Aparsclassroom](https://aparsclassroom.com) | `aparsclassroom` | Firebase sign-in | Signs in with |  |
| [ASL Bloom](https://aslbloom.com) | `aslbloom` | Sign-in step | Registered or not |  |
| [Babbel](https://babbel.com) | `babbel` | Sign-up form | Registered or not |  |
| [BONT Academy](https://bont.academy) | `bont` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Boostcamp](https://boostcamp.app) | `boostcamp` | Firebase sign-in | Signs in with |  |
| [Bunpo](https://bunpo.app) | `bunpo` | Firebase sign-in | Signs in with |  |
| [Cake](https://cakeapp.me) | `cakeapp` | Sign-up form | Registered or not |  |
| [ClassDojo](https://classdojo.com) | `classdojo` | Sign-up form | Account type |  |
| [Coddy](https://coddy.tech) | `coddy` | Firebase sign-in | Signs in with |  |
| [Codecademy](https://codecademy.com) | `codecademy` | Sign-up form | Registered or not |  |
| [Codedex](https://codedex.io) | `codedex` | Firebase sign-in | Signs in with |  |
| [Consensus](https://consensus.app) | `consensus` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Coursera](https://coursera.org) | `coursera` | Sign-in step | Signs in with |  |
| [Diffit](https://diffit.me) | `diffit` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Diigo](https://diigo.com) | `diigo` | Sign-up form | Registered or not |  |
| [Duolingo](https://duolingo.com) | `duolingo` | Code (sign-in step) | Username, name, picture, place, bio, join date, streak, total XP, courses, Super, user ID | The Duolingo account behind an address, found by syncing it as a contact - username, name, picture, XP, streak. Uses your session pool (or accounts it makes itself, if turned on), rotating them as they go stale; the owner may see a session's account suggested; needs `DUOLINGO_JWT` or `DUOLINGO_AUTOCREATE`; not asked without them |
| [EduBeacon](https://edubeacon.co.in) | `edubeacon` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [edX](https://edx.org) | `edx` | Sign-up form | Registered or not |  |
| [GradGPT](https://gradgpt.com) | `gradgpt` | Firebase sign-in | Signs in with |  |
| [Instituto Universal Brasileiro](https://institutouniversal.com.br) | `institutouniversal` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Knowledgeboat](https://knowledgeboat.com) | `knowledgeboat` | Firebase sign-in | Signs in with |  |
| [MasterClass](https://masterclass.com) | `masterclass` | Sign-in step | Facebook sign-in, Setup unfinished |  |
| [ORCID](https://orcid.org) | `orcid` | Sign-in step | ORCID iD, Name, Other names, Works at, Other emails, link to the account | A researcher's ORCID record that lists the address publicly |
| [Quizizz](https://quizizz.com) | `quizizz` | Sign-in step | Corporate SSO | Quizizz (now Wayground); the login's own "is this email available" check |
| [Quizlet](https://quizlet.com) | `quizlet` | Sign-up form | Signs in with |  |
| [Selfstudys](https://selfstudys.com) | `selfstudys` | Firebase sign-in | Signs in with |  |
| [Solvely](https://solvely.ai) | `solvely` | Firebase sign-in | Signs in with |  |
| [Speak](https://speak.com) | `speak` | Firebase sign-in | Signs in with |  |
| [TED](https://ted.com) | `ted` | Sign-in step | Password, Google, Facebook, Apple |  |
| [Tennessee SGO](https://tnsgo.org) | `tnsgo` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Treehouse](https://teamtreehouse.com) | `treehouse` | Sign-up form | Registered or not |  |

### Music (8)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Deezer](https://deezer.com) | `deezer` | Sign-up form | Registered or not |  |
| [DI.FM](https://di.fm) | `difm` | Firebase sign-in | Signs in with |  |
| [JioSaavn](https://jiosaavn.com) | `jiosaavn` | Sign-up form | Registered or not |  |
| [Mixcloud](https://mixcloud.com) | `mixcloud` | Sign-up form | Registered or not |  |
| [Pandora](https://pandora.com) | `pandora` | Code (sign-up form) | Registered or not | Asked through Pandora's app API: its website lets only browsers in |
| [Radios](https://radios.com.br) | `radios` | Firebase sign-in | Signs in with |  |
| [Smule](https://smule.com) | `smule` | Sign-up form | Registered or not |  |
| [Spotify](https://spotify.com) | `spotify` | Sign-up form | Registered or not |  |

### News (14)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Al Jazeera](https://aljazeera.com) | `aljazeera` | Firebase sign-in | Signs in with |  |
| [El Mundo, Marca, Expansión](https://elmundo.es) | `elmundo` | Sign-up form | Registered or not |  |
| [Europapress](https://europapress.es) | `europapress` | Firebase sign-in | Signs in with |  |
| [Flipboard](https://flipboard.com) | `flipboard` | Sign-up form | Registered or not |  |
| [Girls' Life](https://girlslife.com) | `girlslife` | Sign-up form | Registered or not |  |
| [Lactualite](https://lactualite.com) | `lactualite` | Firebase sign-in | Signs in with |  |
| [Lapresse](https://lapresse.ca) | `lapresse` | Firebase sign-in | Signs in with |  |
| [Meduza](https://meduza.io) | `meduza` | Firebase sign-in | Signs in with |  |
| [News24](https://news24.com) | `news24` | Firebase sign-in | Signs in with |  |
| [Nin](https://nin.rs) | `nin` | Firebase sign-in | Signs in with |  |
| [The Quint](https://thequint.com) | `thequint` | Firebase sign-in | Signs in with |  |
| [Theimpression](https://theimpression.com) | `theimpression` | Firebase sign-in | Signs in with |  |
| [Times of India, Gaana](https://indiatimes.com) | `timesinternet` | Sign-in step | Status |  |
| [Yorkshire BusinessWoman](https://yorkshirebusinesswoman.co.uk) | `yorkshirebusinesswoman` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |

### OSINT and security (15)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [AbuseIPDB](https://abuseipdb.com) | `abuseipdb` | Sign-up form | Registered or not | one question every few minutes from one address |
| [Atlos](https://atlos.org) | `atlos` | Sign-up form | Registered or not |  |
| [Bellingcat OSM Search](https://osm-search.bellingcat.com) | `bellingcat_osm` | Firebase sign-in | Signs in with |  |
| [Bugcrowd](https://bugcrowd.com) | `bugcrowd` | Okta sign-in (identify) | Registered or not |  |
| [Cybrary](https://cybrary.it) | `cybrary` | Firebase sign-in | Signs in with |  |
| [HashMob](https://hashmob.net) | `hashmob` | Firebase sign-in | Signs in with |  |
| [Hunt.io](https://hunt.io) | `huntio` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [KeyScore](https://keysco.re) | `keyscore` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [MerkleMap](https://merklemap.com) | `merklemap` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Onchain Industries](https://onchain.industries) | `onchain` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Opsis](https://useopsis.com) | `opsis` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [rev.ng](https://rev.ng) | `revng` | Keycloak registration form | Registered or not |  |
| [Sherlockeye](https://sherlockeye.io) | `sherlockeye` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Spur](https://spur.us) | `spur` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Visualping](https://visualping.io) | `visualping` | AWS Cognito sign-in | Registered or not |  |

### Other (72)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Carbmanager](https://carbmanager.com) | `carbmanager` | Firebase sign-in | Signs in with |  |
| [CarBuzz](https://carbuzz.com) | `carbuzz` | Sign-up form | Registered or not |  |
| [CarPlates](https://carplates.app) | `carplates` | Firebase sign-in | Signs in with |  |
| [Croatia](https://croatia.hr) | `croatia` | Firebase sign-in | Signs in with |  |
| [Dorar](https://dorar.net) | `dorar` | Firebase sign-in | Signs in with |  |
| [Dreame](https://dreame.com) | `dreame` | Firebase sign-in | Signs in with |  |
| [Engelvoelkers](https://engelvoelkers.com) | `engelvoelkers` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Equidia](https://equidia.fr) | `equidia` | Firebase sign-in | Signs in with |  |
| [Eventbrite](https://eventbrite.com) | `eventbrite` | Sign-in step | User ID, Signs in with |  |
| [Exp](https://exp.world) | `exp` | Firebase sign-in | Signs in with |  |
| [Finalroundai](https://finalroundai.com) | `finalroundai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Financialmodelingprep](https://financialmodelingprep.com) | `financialmodelingprep` | Firebase sign-in | Signs in with |  |
| [Getgalatea](https://getgalatea.com) | `getgalatea` | Firebase sign-in | Signs in with |  |
| [Getmimo](https://getmimo.com) | `getmimo` | Firebase sign-in | Signs in with |  |
| [Getplanta](https://getplanta.com) | `getplanta` | Firebase sign-in | Signs in with |  |
| [Gondola](https://gondola.cc) | `gondola` | Firebase sign-in | Signs in with |  |
| [Goodmoves](https://goodmoves.org) | `goodmoves` | Firebase sign-in | Signs in with |  |
| [Googlefeud](https://googlefeud.com) | `googlefeud` | Firebase sign-in | Signs in with |  |
| [Goworkship](https://goworkship.com) | `goworkship` | Firebase sign-in | Signs in with |  |
| [HotCars](https://hotcars.com) | `hotcars` | Sign-up form | Registered or not |  |
| [Jointaro](https://jointaro.com) | `jointaro` | Firebase sign-in | Signs in with |  |
| [Lizalive](https://lizalive.com) | `lizalive` | Firebase sign-in | Signs in with |  |
| [Manifold](https://manifold.markets) | `manifold` | Firebase sign-in | Signs in with |  |
| [Mockuuups](https://mockuuups.studio) | `mockuuups` | Firebase sign-in | Signs in with |  |
| [Myboardprep](https://myboardprep.com) | `myboardprep` | Firebase sign-in | Signs in with |  |
| [Mycarcheck](https://mycarcheck.com) | `mycarcheck` | Firebase sign-in | Signs in with |  |
| [Mymusclechef](https://mymusclechef.com) | `mymusclechef` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Mypersonality](https://mypersonality.net) | `mypersonality` | Firebase sign-in | Signs in with |  |
| [Myvolumio](https://myvolumio.org) | `myvolumio` | Firebase sign-in | Signs in with |  |
| [Nationalreview](https://nationalreview.com) | `nationalreview` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Netwerk24](https://netwerk24.com) | `netwerk24` | Firebase sign-in | Signs in with |  |
| [Noctide](https://noctide.com) | `noctide` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Noticiascaracol](https://noticiascaracol.com) | `noticiascaracol` | Firebase sign-in | Signs in with |  |
| [Patient](https://patient.info) | `patient` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Pewresearch](https://pewresearch.org) | `pewresearch` | Firebase sign-in | Signs in with |  |
| [Pff](https://pff.com) | `pff` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Pickerwheel](https://pickerwheel.com) | `pickerwheel` | Firebase sign-in | Signs in with |  |
| [ReciMe](https://recime.app) | `recime` | Firebase sign-in | Signs in with |  |
| [Redquill](https://redquill.net) | `redquill` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Satyaterrabhinneka](https://satyaterrabhinneka.ac.id) | `satyaterrabhinneka` | Firebase sign-in | Signs in with |  |
| [SecondLine](https://autobizline.com) | `secondline` | Sign-in step | Registered or not |  |
| [Sfstandard](https://sfstandard.com) | `sfstandard` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Somon](https://somon.tj) | `somon` | Firebase sign-in | Signs in with |  |
| [Sondakika](https://sondakika.com) | `sondakika` | Firebase sign-in | Signs in with |  |
| [Spox](https://spox.com) | `spox` | Firebase sign-in | Signs in with |  |
| [start.me](https://start.me) | `startme` | Sign-up form | Registered or not |  |
| [Statemint](https://statemint.live) | `statemint` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Sutochno](https://sutochno.ru) | `sutochno` | Firebase sign-in | Signs in with |  |
| [Tabletmag](https://tabletmag.com) | `tabletmag` | Firebase sign-in | Signs in with |  |
| [Talto](https://talto.cc) | `talto` | Firebase sign-in | Signs in with |  |
| [Tattoosai](https://tattoosai.com) | `tattoosai` | Firebase sign-in | Signs in with |  |
| [Theexpert](https://theexpert.com) | `theexpert` | Firebase sign-in | Signs in with |  |
| [Thegardenisland](https://thegardenisland.com) | `thegardenisland` | Firebase sign-in | Signs in with |  |
| [Thejc](https://thejc.com) | `thejc` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Thekrazycouponlady](https://thekrazycouponlady.com) | `thekrazycouponlady` | Firebase sign-in | Signs in with |  |
| [Themeateater](https://themeateater.com) | `themeateater` | Firebase sign-in | Signs in with |  |
| [Thenorthfacerenewed](https://thenorthfacerenewed.com) | `thenorthfacerenewed` | Firebase sign-in | Signs in with |  |
| [Thetopvillas](https://thetopvillas.com) | `thetopvillas` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Thewatchpages](https://thewatchpages.com) | `thewatchpages` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Tlgrm](https://tlgrm.eu) | `tlgrm` | Firebase sign-in | Signs in with |  |
| [To-corona-ex](https://to-corona-ex.com) | `tocoronaex` | Firebase sign-in | Signs in with |  |
| [Toobit](https://toobit.com) | `toobit` | Firebase sign-in | Signs in with |  |
| [TopSpeed](https://topspeed.com) | `topspeed` | Sign-up form | Registered or not |  |
| [Trademarkia](https://trademarkia.com) | `trademarkia` | Firebase sign-in | Signs in with |  |
| [Tryparrotai](https://tryparrotai.com) | `tryparrotai` | Firebase sign-in | Signs in with |  |
| [Tryquinn](https://tryquinn.com) | `tryquinn` | Firebase sign-in | Signs in with |  |
| [Userstyles](https://userstyles.org) | `userstyles` | Firebase sign-in | Signs in with |  |
| [Voetbalzone](https://voetbalzone.nl) | `voetbalzone` | Firebase sign-in | Signs in with |  |
| [Worldstarhiphop](https://worldstarhiphop.com) | `worldstarhiphop` | Firebase sign-in | Signs in with |  |
| [Yenisafak](https://yenisafak.com) | `yenisafak` | Firebase sign-in | Signs in with |  |
| [Zerohedge](https://zerohedge.com) | `zerohedge` | Firebase sign-in | Signs in with |  |
| [Zonos](https://zonos.com) | `zonos` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |

### Shopping (148)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Agaval](https://agaval.com) | `agaval` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [AliExpress](https://aliexpress.com) | `aliexpress` | Code (sign-in step) | Registered or not | Whether the address has an AliExpress account (its login's next-step call) |
| [Alza.at](https://alza.at) | `alza_at` | Sign-in step | Account | Also an address only used for an order, without an account (Account: 2) |
| [Alza.cz](https://alza.cz) | `alza_cz` | Sign-in step | Account | Also an address only used for an order, without an account (Account: 2) |
| [Alza.de](https://alza.de) | `alza_de` | Sign-in step | Account | Also an address only used for an order, without an account (Account: 2) |
| [Alza.hu](https://alza.hu) | `alza_hu` | Sign-in step | Account | Also an address only used for an order, without an account (Account: 2) |
| [Alza.sk](https://alza.sk) | `alza_sk` | Sign-in step | Account | Also an address only used for an order, without an account (Account: 2) |
| [Alô Bebê](https://alobebe.com.br) | `alobebe` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Amazon](https://amazon.com) | `amazon` | Sign-in step | Registered or not |  |
| [Americanas](https://americanas.com.br) | `americanas` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Amo Beleza](https://amobeleza.com.br) | `amobeleza` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Andrea](https://andrea.com) | `andrea_mx` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Artcurial](https://artcurial.com) | `artcurial` | Firebase sign-in | Signs in with |  |
| [Audiomusica](https://audiomusica.com) | `audiomusica` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Auteco](https://auteco.com.co) | `auteco` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Authen](https://authen.com.br) | `authen` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Azuki](https://azuki.co) | `azuki` | Firebase sign-in | Signs in with |  |
| [Barão Distribuidor](https://baraodistribuidor.com.br) | `baraodistribuidor` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Bemol](https://bemol.com.br) | `bemol` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [BMW Motorrad Colombia](https://bmw-motorrad.co) | `bmw_motorrad_co` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Brastemp](https://brastemp.com.br) | `brastemp` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Bruno Ferrini](https://brunoferrini.com.pe) | `brunoferrini` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [C&A Brasil](https://cea.com.br) | `cea` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Calvin Klein Brasil](https://calvinklein.com.br) | `calvinklein_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Calzados Batistella](https://calzadosbatistella.com.ar) | `batistella` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Cartier México](https://cartier.mx) | `cartier_mx` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Casa Ferretera](https://casaferretera.com) | `casaferretera` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Chevignon](https://chevignon.com.co) | `chevignon` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Chilli Beans](https://chillibeans.com.br) | `chillibeans` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Claro Perú (tienda)](https://claro.com.pe) | `claro_pe` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Cobasi](https://cobasi.com.br) | `cobasi` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Constance](https://constance.com.br) | `constance` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Consul](https://consul.com.br) | `consul` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Coolbox](https://coolbox.pe) | `coolbox` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Crocs Brasil](https://crocs.com.br) | `crocs_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Diesel Brasil](https://br.diesel.com) | `diesel_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Drogaria São Paulo](https://drogariasaopaulo.com.br) | `drogariasaopaulo` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Dunnes Stores](https://dunnesstores.com) | `dunnesstores` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Döhler](https://dohler.com.br) | `dohler` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [El Balcón](https://elbalcon.com) | `elbalcon` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [El Mundo del Juguete](https://elmundodeljuguete.com.ar) | `elmundodeljuguete` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Electrolux Brasil](https://electrolux.com.br) | `electrolux_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Elektra](https://elektra.mx) | `elektra` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Elmwood Studio](https://elmwoodstudio.lk) | `elmwoodstudio` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Estuardo Sánchez](https://estuardosanchez.com) | `estuardosanchez` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Etsy](https://etsy.com) | `etsy` | Sign-in step | Username, Name, First name, Last name, Display name, Gender, Location, Bio, Joined, Picture, Last update, Seller, Followers |  |
| [FARM Rio](https://farmrio.com.br) | `farmrio` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Farmácias São João](https://saojoaofarmacias.com.br) | `saojoao` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Fashionphile](https://fashionphile.com) | `fashionphile` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Fast Shop](https://fastshop.com.br) | `fastshop` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Flipkart](https://flipkart.com) | `flipkart` | Sign-in step | Registered or not |  |
| [Footloose](https://footloose.pe) | `footloose` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Forli](https://forli.com.pe) | `forli` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Frávega](https://fravega.com) | `fravega` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [GA.MA Italy](https://gamaitaly.com.br) | `gamaitaly` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [GoWish](https://gowish.com) | `gowish` | Sign-up form | Registered or not |  |
| [Hardcore Footwear](https://hardcorefootwear.com.br) | `hardcorefootwear` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Hering](https://hering.com.br) | `hering` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Hinode](https://hinode.com.br) | `hinode` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Hotpoint Italia](https://hotpoint.it) | `hotpoint_it` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Hotpoint UK](https://hotpoint.co.uk) | `hotpoint_uk` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Inkafarma](https://inkafarma.pe) | `inkafarma` | Firebase sign-in | Signs in with |  |
| [Iviteb](https://iviteb.com) | `iviteb` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [JobDealz](https://jobdealz.de) | `jobdealz` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Juleriaque](https://juleriaque.com.ar) | `juleriaque` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Koupon](https://koupon.ai) | `koupon` | Firebase sign-in | Signs in with |  |
| [Kyte](https://kyte.site) | `kyte` | Firebase sign-in | Signs in with |  |
| [Kärcher Brasil](https://karcher.com.br) | `karcher_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Lafourche](https://lafourche.fr) | `lafourche` | Firebase sign-in | Signs in with |  |
| [Le Lis](https://lelis.com.br) | `lelis` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Leather Labs](https://leatherlabs.com) | `leatherlabs` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [LEGO Brasil](https://lego.com.br) | `lego_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Levi's Brasil](https://levi.com.br) | `levi_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Liga Retrô](https://ligaretro.com.br) | `ligaretro` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Link (Stripe)](https://link.com) | `stripe_link` | Code (sign-in step) | Account ID, masked phone and its country, default payment and its type and brand, saved payment methods, masked saved cards and shipping addresses, sign-in methods, Link balance, partner accounts | Stripe's saved-payment wallet: the masked phone, the default card's brand and how it signs in |
| [Liz](https://liz.com.br) | `liz` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Loja Santo Antônio](https://lojasantoantonio.com.br) | `lojasantoantonio` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Lojas MM](https://lojasmm.com) | `lojasmm` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Lojas Torra](https://lojastorra.com.br) | `lojastorra` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [M.Service](https://mservice.com.br) | `mservice` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Malwee](https://malwee.com.br) | `malwee` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Marin Brasil](https://marinbrasil.com.br) | `marinbrasil` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Martins Fontes Paulista](https://martinsfontespaulista.com.br) | `martinsfontes` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Mary Kay Brasil](https://marykay.com.br) | `marykay_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Mash](https://mash.com.br) | `mash` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Mobo](https://mobo.com.mx) | `mobo` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Moda](https://moda.app) | `moda` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Morana](https://morana.com.br) | `morana` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Motorola Brasil](https://motorola.com.br) | `motorola_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Motorola India](https://motorola.in) | `motorola_in` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Multilaser](https://multilaser.com.br) | `multilaser` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Neeche](https://neeche.com.br) | `neeche` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Newsport](https://newsport.com.ar) | `newsport` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Oechsle](https://oechsle.pe) | `oechsle` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [OFFCORSS](https://offcorss.com) | `offcorss` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Oficina de Textos](https://ofitexto.com.br) | `ofitexto` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Old Navy México](https://oldnavy.mx) | `oldnavy_mx` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Olympikus](https://olympikus.com.br) | `olympikus` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [OnCity](https://oncity.com) | `oncity` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [OneASICS](https://asics.com) | `asics` | Sign-in step | Registered or not |  |
| [Oster Chile](https://oster.cl) | `oster_cl` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Pense Dentro da Caixa](https://pensedentrodacaixa.com.br) | `pensedentrodacaixa` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Perfumerías Rouge](https://perfumeriasrouge.com) | `perfumeriasrouge` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Pet Dog in Box](https://petdoginbox.com.br) | `petdoginbox` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Petite Jolie](https://petitejolie.com.br) | `petitejolie` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Philco](https://philco.com.br) | `philco` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Polar Brasil](https://polar.com) | `polar_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Polishop](https://polishop.com.br) | `polishop` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Positivo Tecnologia](https://meupositivo.com.br) | `positivo` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [PromptBase](https://promptbase.com) | `promptbase` | Firebase sign-in | Signs in with |  |
| [Rasco](https://rasco.com.br) | `rasco` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Reserva](https://usereserva.com) | `reserva` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Ri Happy](https://rihappy.com.br) | `rihappy` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Santa Lolla](https://santalolla.com.br) | `santalolla` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [ShopClub](https://shopclub.com.br) | `shopclub` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Shopping dos Cosméticos](https://shoppingdoscosmeticos.com.br) | `shoppingdoscosmeticos` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Skelt](https://skelt.com.br) | `skelt` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Spicy](https://spicy.com.br) | `spicy` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Sporting](https://sporting.com.ar) | `sporting_ar` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Telhanorte](https://telhanorte.com.br) | `telhanorte` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [TENA México](https://tena.com.mx) | `tena_mx` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [TheBar Brasil](https://br.thebar.com) | `thebar_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Thomson Reuters Argentina (tienda)](https://thomsonreuters.com.ar) | `thomsonreuters_ar` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Threadless](https://threadless.com) | `threadless` | Sign-up form | Registered or not |  |
| [Tienda River (River Plate)](https://tiendariver.com) | `tiendariver` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Tindie](https://tindie.com) | `tindie` | Sign-up form | Registered or not |  |
| [Todo Moda](https://todomoda.com) | `todomoda_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Track&Field](https://tf.com.br) | `trackfield` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Tudo que eu amo](https://tudoqueeuamo.com.br) | `tudoqueeuamo` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Tugó](https://tugo.co) | `tugo` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Umbro Brasil](https://umbro.com.br) | `umbro_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Under Armour Brasil](https://underarmour.com.br) | `underarmour_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Unicentro](https://unicentro.com.py) | `unicentro_py` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Usaflex](https://usaflex.com.br) | `usaflex` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Vans México](https://vans.mx) | `vans_mx` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Varanda](https://varanda.com.br) | `varanda` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Viasono](https://viasono.com.ar) | `viasono` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Vivara](https://vivara.com.br) | `vivara` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Vélez](https://velez.com.co) | `velez` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Walita](https://walita.com.br) | `walita` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Walmart Costa Rica](https://walmart.co.cr) | `walmart_cr` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Walmart Guatemala](https://walmart.com.gt) | `walmart_gt` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [WebContinental](https://webcontinental.com.br) | `webcontinental` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Wella Brasil](https://wella.com.br) | `wella_br` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Whering](https://whering.co.uk) | `whering` | Firebase sign-in | Signs in with |  |
| [Whirlpool France](https://whirlpool.fr) | `whirlpool_fr` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Época Cosméticos](https://epocacosmeticos.com.br) | `epocacosmeticos` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |
| [Éxito](https://exito.com) | `exito` | VTEX checkout | Profile ID, Name (masked), Document (masked), Phone (masked), Company, Saved cards, Card numbers (masked), Address states, Address cities (masked) |  |

### Social (33)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Ayopramuka-kwarnas](https://ayopramuka-kwarnas.id) | `ayopramukakwarnas` | Firebase sign-in | Signs in with |  |
| [Blabber Messenger](https://getblabber.com) | `blabber` | Firebase sign-in | Signs in with |  |
| [Ccfolia](https://ccfolia.com) | `ccfolia` | Firebase sign-in | Signs in with |  |
| [Chatba](https://chatba.com) | `chatba` | Firebase sign-in | Signs in with |  |
| [Chatfast](https://chatfast.io) | `chatfast` | Firebase sign-in | Signs in with |  |
| [CurioKeep](https://curiokeep.app) | `curiokeep` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Dailymotion](https://dailymotion.com) | `dailymotion` | Sign-in step | Registered or not |  |
| [Disqus](https://disqus.com) | `disqus` | Sign-up form | Registered or not |  |
| [Dust (Cyber Dust)](https://dust.com) | `cyberdust` | Firebase sign-in | Signs in with |  |
| [Flickr](https://flickr.com) | `flickr` | AWS Cognito sign-in | Registered or not; then the profile, when its owner lets people find them by address: username, name, picture, Flickr ID, place, hometown, occupation, about, join date, photo count, first upload, Pro, links (website, Facebook, X, Instagram, Pinterest, Tumblr) |  |
| [Gravatar](https://gravatar.com) | `gravatar` | Code (sign-in step) | Username, name, picture, place, job, company, pronouns, about, links, the accounts its owner verified, join date | A public profile: name, place and the accounts its owner verified |
| [Guppy](https://guppy.so) | `guppy` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Happenstance](https://happenstance.ai) | `happenstance` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Inkitt](https://inkitt.com) | `inkitt` | Firebase sign-in | Signs in with |  |
| [Instagram](https://instagram.com) | `instagram` | Sign-up form | Registered or not |  |
| [Locket](https://locket.camera) | `locket` | Sign-in step | Registered or not |  |
| [Magic](https://magic.ly) | `magic` | Firebase sign-in | Signs in with |  |
| [Mastodon (mastodon.social)](https://mastodon.social) | `mastodon` | Sign-up form | Registered or not |  |
| [MeWe](https://mewe.com) | `mewe` | Sign-up form | Registered or not |  |
| [Myspace](https://myspace.com) | `myspace` | Sign-up form | Registered or not |  |
| [OFUSE](https://ofuse.me) | `ofuse` | Firebase sign-in | Signs in with |  |
| [Patreon](https://patreon.com) | `patreon` | Sign-in step | Signs in with, Single sign-on, Phone ends in |  |
| [Pinterest](https://pinterest.com) | `pinterest` | Sign-up form | Registered or not |  |
| [Plurk](https://plurk.com) | `plurk` | Sign-up form | Registered or not |  |
| [Portaly](https://portaly.cc) | `portaly` | Firebase sign-in | Signs in with |  |
| [Quora](https://quora.com) | `quora` | Sign-up form | State |  |
| [Sakura.fm](https://sakura.fm) | `sakurafm` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Shuru](https://shuru.co.in) | `shuru` | Firebase sign-in | Signs in with |  |
| [Snapchat (Bitmoji)](https://snapchat.com) | `snapchat` | Sign-in step | Account type |  |
| [Tandem](https://tandem.net) | `tandem` | Firebase sign-in | Signs in with |  |
| [Tumblr](https://tumblr.com) | `tumblr` | Sign-up form | Registered or not |  |
| [WordPress.com](https://wordpress.com) | `wordpress` | Sign-in step | Registered or not |  |
| [X (Twitter)](https://x.com) | `twitter` | Sign-up form | Registered or not |  |

### Sport (15)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Atcsports](https://atcsports.io) | `atcsports` | Firebase sign-in | Signs in with |  |
| [BeSoccer](https://besoccer.com) | `besoccer` | Sign-up form | Registered or not |  |
| [Fcbinside](https://fcbinside.de) | `fcbinside` | Firebase sign-in | Signs in with |  |
| [Komoot](https://komoot.com) | `komoot` | Sign-in step | Registered or not |  |
| [Linemate](https://linemate.io) | `linemate` | Firebase sign-in | Signs in with |  |
| [MyFitnessPal](https://myfitnesspal.com) | `myfitnesspal` | Sign-in step | Registered or not |  |
| [NBA](https://nba.com) | `nba` | Sign-in step | Full profile |  |
| [Onefootball](https://onefootball.com) | `onefootball` | Firebase sign-in | Signs in with |  |
| [Padelmates](https://padelmates.se) | `padelmates` | Firebase sign-in | Signs in with |  |
| [Peloton](https://onepeloton.com) | `peloton` | Sign-up form | Registered or not |  |
| [Prodict](https://prodict.app) | `prodict` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Sleeper](https://sleeper.com) | `sleeper` | Sign-in step | Name, Display name, User ID, Email (masked), Phone (masked), Has password, Has email, Has phone, Passkeys |  |
| [Sports Tracker](https://sports-tracker.com) | `sportstracker` | Sign-in step | Username, Name, Picture, Joined, Last sign-in, Blocked, link to the account |  |
| [Tarmacs](https://tarmacs.app) | `tarmacs` | Firebase sign-in | Signs in with |  |
| [TheSportster](https://thesportster.com) | `thesportster` | Sign-up form | Registered or not |  |

### Tech (120)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [21St](https://21st.dev) | `21st` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Adapta ONE](https://adapta.one) | `adapta` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Adobe](https://adobe.com) | `adobe` | Sign-in step | Account type, Status, Picture, Signs in with |  |
| [Android Police](https://androidpolice.com) | `androidpolice` | Sign-up form | Registered or not |  |
| [Atlassian (Jira, Trello, Bitbucket)](https://atlassian.com) | `atlassian` | Sign-in step | Signs in with |  |
| [Autoreelapp](https://autoreelapp.com) | `autoreelapp` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Avocaty](https://avocaty.io) | `avocaty` | Firebase sign-in | Signs in with |  |
| [Bourse](https://bourse.run) | `bourse` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Braintrust](https://braintrust.dev) | `braintrust` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Buildcores](https://buildcores.com) | `buildcores` | Firebase sign-in | Signs in with |  |
| [Bullflow](https://bullflow.io) | `bullflow` | Firebase sign-in | Signs in with |  |
| [Bunny.net](https://bunny.net) | `bunny` | Sign-up form | Registered or not |  |
| [Bytesize](https://bytesize.me) | `bytesize` | Firebase sign-in | Signs in with |  |
| [Capy](https://capy.ai) | `capy` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Charsnap](https://charsnap.ai) | `charsnap` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [ChatGBot](https://chatgbot.ai) | `chatgbot` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Clipdrop](https://clipdrop.co) | `clipdrop` | Firebase sign-in | Signs in with |  |
| [CodePen](https://codepen.io) | `codepen` | Sign-up form | Registered or not |  |
| [CoeFont](https://coefont.cloud) | `coefont` | Firebase sign-in | Signs in with |  |
| [Compressor.io](https://compressor.io) | `compressorio` | Firebase sign-in | Signs in with |  |
| [Condens](https://condens.io) | `condens` | Firebase sign-in | Signs in with |  |
| [Copilotkit](https://copilotkit.ai) | `copilotkit` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Days-ai](https://days-ai.com) | `daysai` | Firebase sign-in | Signs in with |  |
| [DECTRIS D.LAB](https://dectris.cloud) | `dectris` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Deepshi](https://deepshi.ai) | `deepshi` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [devRant](https://devrant.com) | `devrant` | Sign-up form | Registered or not |  |
| [Doctronic](https://doctronic.ai) | `doctronic` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Driftnet](https://driftnet.io) | `driftnet` | Firebase sign-in | Signs in with |  |
| [Driverdb](https://driverdb.com) | `driverdb` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Dropbox](https://dropbox.com) | `dropbox` | Sign-in step | Account's own address, Recovery address of an account, Passkey; then name, picture and Dropbox ID | With your Dropbox session, the name on the account and its Dropbox ID; needs `DROPBOX_COOKIES` + `DROPBOX_USER_AGENT` for the name |
| [EasyComment](https://easycomment.ai) | `easycomment` | Sign-in step | Registered or not |  |
| [Encore](https://encore.dev) | `encore` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Epop](https://epop.ai) | `epop` | Firebase sign-in | Signs in with |  |
| [Firefox account](https://mozilla.org) | `firefox` | Sign-in step | Registered or not |  |
| [Flameproxies](https://flameproxies.com) | `flameproxies` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Flux1](https://flux1.ai) | `flux1` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Forefront](https://forefront.ai) | `forefront` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Framevr](https://framevr.io) | `framevr` | Firebase sign-in | Signs in with |  |
| [Frosting](https://frosting.ai) | `frosting` | Firebase sign-in | Signs in with |  |
| [Gcloudbackup](https://gcloudbackup.com) | `gcloudbackup` | Firebase sign-in | Signs in with |  |
| [Gentube](https://gentube.app) | `gentube` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [GitBook](https://gitbook.com) | `gitbook` | Sign-in step | Signs in with |  |
| [GitHub](https://github.com) | `github` | Code (sign-in step) | Username, picture, profile (name, company, place, bio, website, X, public email, repositories, followers, join date), names on commits, repositories committed to, other accounts | The account its public commits with the address are linked to (verified addresses only) |
| [GitLab](https://gitlab.com) | `gitlab` | Code (sign-in step) | Username, user ID, name, picture, state, bot, join date, pronouns, bio, place, job, organization, website, LinkedIn, X, Discord, Mastodon, GitHub, followers | With your GitLab token: the account showing the address as its public email, and its profile; needs `GITLAB_TOKEN`; not asked without it |
| [Google](https://google.com) | `google` | Code (sign-in step) | Registered or not, Gaia ID | Uses your GHunt session, once allowed in Email finder; needs The GHunt session, once allowed in Email finder |
| [Goonlinetools](https://goonlinetools.com) | `goonlinetools` | Firebase sign-in | Signs in with |  |
| [GridStatus](https://gridstatus.io) | `gridstatus` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [HackerRank](https://hackerrank.com) | `hackerrank` | Sign-up form | Registered or not |  |
| [Hotpot.ai](https://hotpot.ai) | `hotpot` | Firebase sign-in | Signs in with |  |
| [How-To Geek](https://howtogeek.com) | `howtogeek` | Sign-up form | Registered or not |  |
| [Humanx](https://humanx.co) | `humanx` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Hume AI](https://hume.ai) | `hume` | Firebase sign-in | Signs in with |  |
| [IMG.LY](https://img.ly) | `imgly` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Inngest](https://inngest.com) | `inngest` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Kaze](https://kaze.ai) | `kaze` | Firebase sign-in | Signs in with |  |
| [keys.openpgp.org](https://keys.openpgp.org) | `openpgp` | Sign-in step | Registered or not | Lists a key only for an address its owner verified by email, so a key here is theirs |
| [Kodi forum](https://forum.kodi.tv) | `kodi_forum` | Sign-up form | Registered or not |  |
| [LastPass](https://lastpass.com) | `lastpass` | Sign-up form | Registered or not |  |
| [Launchpad](https://launchpad.net) | `launchpad` | Sign-in step | Username, Name, Joined, Karma, Team, Time zone, link to the account | Only an account that shows its address (Launchpad hides them unless the owner chose otherwise) |
| [LimaCharlie](https://limacharlie.io) | `limacharlie` | Firebase sign-in | Signs in with |  |
| [Lockedinai](https://lockedinai.com) | `lockedinai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Locofy](https://locofy.ai) | `locofy` | Firebase sign-in | Signs in with |  |
| [Lumisource](https://lumisource.io) | `lumisource` | Firebase sign-in | Signs in with |  |
| [Maizor](https://maizor.org) | `maizor` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [MakeUseOf](https://makeuseof.com) | `makeuseof` | Sign-up form | Registered or not |  |
| [Microsoft](https://microsoft.com) | `microsoft` | Code (sign-in step) | How it signs in (password, passwordless, phone, security key, federated with Google/GitHub/...), masked phones and other addresses | Any address can be a Microsoft account (Outlook, Skype, Xbox, Office); how it signs in, and its other addresses and phones, masked, as its sign-in page shows them |
| [Mirelo](https://mirelo.ai) | `mirelo` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [mmm.page](https://mmm.page) | `mmm_page` | Firebase sign-in | Signs in with |  |
| [Multimango](https://multimango.com) | `multimango` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Myaltea](https://myaltea.dev) | `myaltea` | Firebase sign-in | Signs in with |  |
| [MyHUB.IA](https://myhub.ia.br) | `myhub` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Mylinks](https://mylinks.ai) | `mylinks` | Firebase sign-in | Signs in with |  |
| [Neocities](https://neocities.org) | `neocities` | Sign-up form | Registered or not |  |
| [Nibble-app](https://nibble-app.com) | `nibbleapp` | Firebase sign-in | Signs in with |  |
| [npm](https://npmjs.com) | `npm` | Code (sign-in step) | Username, name, packages and their count, repository, other accounts, sign-in details | The npm account that publishes packages under the address: username, name, packages |
| [NumberPanel](https://numberpanel.tech) | `numberpanel` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Oncyber](https://oncyber.io) | `oncyber` | Firebase sign-in | Signs in with |  |
| [OOOPEN Lab](https://ooopenlab.cc) | `ooopenlab` | Firebase sign-in | Signs in with |  |
| [Orchestra](https://orchestrahq.ai) | `orchestrahq` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Pango](https://pango.io) | `pango` | Firebase sign-in | Signs in with |  |
| [Pango-cloud](https://pango-cloud.com) | `pangocloud` | Firebase sign-in | Signs in with |  |
| [Parsel](https://parsel.app) | `parsel` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [PGP keys](https://keyserver.ubuntu.com) | `pgp` | Code (sign-in step) | Number of keys, the first key, names and other addresses on the keys | Public keys for the address on the keyserver pool: names and other addresses |
| [PixelDojo](https://pixeldojo.ai) | `pixeldojo` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Pocket-lint](https://pocket-lint.com) | `pocketlint` | Sign-up form | Registered or not |  |
| [ProHost](https://prohost.ai) | `prohost` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [PromptPerfect (Jina AI)](https://jina.ai) | `promptperfect` | Firebase sign-in | Signs in with |  |
| [Propfirmmatch](https://propfirmmatch.com) | `propfirmmatch` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Remini](https://remini.ai) | `remini` | Firebase sign-in | Signs in with |  |
| [Rephraseai](https://rephraseai.com) | `rephraseai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Replit](https://replit.com) | `replit` | Sign-up form | Registered or not |  |
| [Roomsgpt](https://roomsgpt.io) | `roomsgpt` | Firebase sign-in | Signs in with |  |
| [RubyGems](https://rubygems.org) | `rubygems` | Sign-up form | Registered or not |  |
| [Samsung](https://account.samsung.com) | `samsung` | Code (recovery options (send-free)) | Registered or not; masked phone options when available | Samsung account's identifier and masked-phone options; the solver handles one additional interactive CAPTCHA when required; no account-verification code or password reset is sent; needs `ANTICAPTCHA_API_KEY` (up to three paid CAPTCHA tasks per lookup); skipped without it; never automatically self-tested |
| [SecScan](https://secscan.dev) | `secscan` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Seedance AI](https://seedance2ai.io) | `seedance2ai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Showman](https://showman.app) | `showman` | Firebase sign-in | Signs in with |  |
| [Stanley](https://getstanley.ai) | `getstanley` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [StealthGPT](https://stealthgpt.ai) | `stealthgpt` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Studioglobal](https://studioglobal.ai) | `studioglobal` | Firebase sign-in | Signs in with |  |
| [Supportai](https://supportai.com) | `supportai` | Firebase sign-in | Signs in with |  |
| [T3 Code](https://t3.codes) | `t3code` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Tdarr](https://tdarr.io) | `tdarr` | Firebase sign-in | Signs in with |  |
| [Telerik / Progress](https://telerik.com) | `telerik` | Sign-in step | First name, Last name, Industry, Single sign-on, Password |  |
| [Thebulletin](https://thebulletin.io) | `thebulletin` | Firebase sign-in | Signs in with |  |
| [tldraw](https://tldraw.com) | `tldraw` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [TopAI.tools](https://topai.tools) | `topaitools` | Firebase sign-in | Signs in with |  |
| [Turso](https://turso.tech) | `turso` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Tweek](https://tweek.so) | `tweek` | Firebase sign-in | Signs in with |  |
| [Ubiquiti (UniFi)](https://ui.com) | `ubiquiti` | Sign-in step | Signs in with, Company sign-in |  |
| [Unicorn](https://unicorn.studio) | `unicorn` | Firebase sign-in | Signs in with |  |
| [Unscreen](https://unscreen.io) | `unscreen` | Firebase sign-in | Signs in with |  |
| [Utak](https://utak.io) | `utak` | Firebase sign-in | Signs in with |  |
| [Vibemeai](https://vibemeai.net) | `vibemeai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Vizzy](https://vizzy.io) | `vizzy` | Firebase sign-in | Signs in with |  |
| [Wokiapp](https://wokiapp.com) | `wokiapp` | Firebase sign-in | Signs in with |  |
| [Wombo Dream](https://dream.ai) | `wombo` | Firebase sign-in | Signs in with |  |
| [Wordswithfriendscheat](https://wordswithfriendscheat.io) | `wordswithfriendscheat` | Firebase sign-in | Signs in with |  |
| [XDA](https://xda-developers.com) | `xda` | Sign-up form | Registered or not |  |
| [Xenovia](https://xenovia.io) | `xenovia` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |

### Travel (12)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Campercontact](https://campercontact.com) | `campercontact` | Firebase sign-in | Signs in with |  |
| [Evolve](https://evolve.com) | `evolve` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [GetYourGuide](https://getyourguide.com) | `getyourguide` | Sign-in step | Last signed in with | An account that never signed in may also show no method |
| [HiiKER](https://hiiker.app) | `hiiker` | Firebase sign-in | Signs in with |  |
| [LNER](https://lner.co.uk) | `lner` | Firebase sign-in | Signs in with |  |
| [Pierreetvacances](https://pierreetvacances.com) | `pierreetvacances` | Firebase sign-in | Signs in with |  |
| [Polarsteps](https://polarsteps.com) | `polarsteps` | Sign-up form | Registered or not |  |
| [Simple Flying](https://simpleflying.com) | `simpleflying` | Sign-up form | Registered or not |  |
| [Skyscanner](https://skyscanner.net) | `skyscanner` | Sign-in step | Registered or not |  |
| [Stippl](https://stippl.io) | `stippl` | Firebase sign-in | Signs in with |  |
| [TheTravel](https://thetravel.com) | `thetravel` | Sign-up form | Registered or not |  |
| [Vrbo (Expedia Group)](https://vrbo.com) | `vrbo` | Sign-in step | Registered or not |  |

### Hacking and fraud forums (4)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [BlackBones](https://blackbones.cc) | `blackbones` | XenForo registration form | Registered or not |  |
| [Exploit.in](https://exploit.in) | `exploit_in` | Code (sign-up form) | Registered or not | The Russian-language hacking forum's registration-page address check, behind its own proof-of-work CAPTCHA, which the check solves |
| [HACK-FORUM](https://hack-forum.com) | `hackforum` | Sign-up form | Registered or not |  |
| [RST Forums](https://rstforums.com) | `rstforums` | Invision registration form | Registered or not |  |

### Work (76)

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Airtable](https://airtable.com) | `airtable` | Sign-in step | Registered or not |  |
| [Appzi](https://appzi.io) | `appzi` | Firebase sign-in | Signs in with |  |
| [ArchplanAI](https://plancraftdaily.co.uk) | `archplanai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Ask AI](https://askaichat.app) | `askaichat` | Firebase sign-in | Signs in with |  |
| [AutoRadar.BG](https://autoradar.bg) | `autoradar` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Avada (Shopify apps)](https://avada.io) | `avada` | Firebase sign-in | Signs in with |  |
| [Beautiful.ai](https://beautiful.ai) | `beautifulai` | Firebase sign-in | Signs in with |  |
| [Billo](https://billo.app) | `billo` | Firebase sign-in | Signs in with |  |
| [Box](https://box.com) | `box` | Sign-up form | Registered or not |  |
| [Bumeran](https://bumeran.com.ar) | `bumeran` | Sign-up form | Candidate ID |  |
| [Calendly](https://calendly.com) | `calendly` | Sign-in step | Name, Signs in with, Account |  |
| [Canva](https://canva.com) | `canva` | Sign-in step | Registered or not |  |
| [Certivo](https://certivo.com) | `certivo` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [ChatGPT Writer](https://chatgptwriter.ai) | `chatgptwriter` | Firebase sign-in | Signs in with |  |
| [ClickUp](https://clickup.com) | `clickup` | Sign-in step | Workspace, Company domain, Single sign-on required | An address with an account gets a "recaptcha" field the others don't, and its company workspaces with single sign-on |
| [Compose AI](https://compose.ai) | `composeai` | Firebase sign-in | Signs in with |  |
| [Computrabajo](https://computrabajo.com) | `computrabajo` | Code (sign-in step) | Name, picture, the country whose site holds the account | The LatAm job site's candidate sign-in names the account behind an address (name and photo), with no session; every country's site is checked |
| [CoreConverge](https://coreconverge.com.au) | `coreconverge` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [CustomsAI](https://speedshift.co.uk) | `customsai` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Documind](https://documind.chat) | `documind` | Firebase sign-in | Signs in with |  |
| [Drafted](https://drafted.ai) | `drafted` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [EchoWave](https://echowave.io) | `echowave` | Firebase sign-in | Signs in with |  |
| [Figma](https://figma.com) | `figma` | Sign-in step | Registered or not |  |
| [Fiverr](https://fiverr.com) | `fiverr` | Sign-up form | Registered or not |  |
| [Flock](https://flock.com) | `flock` | Sign-in step | Account ID, Teams |  |
| [Freelancer](https://freelancer.com) | `freelancer` | Sign-up form | Registered or not |  |
| [Gather](https://gather.town) | `gather` | Firebase sign-in | Signs in with |  |
| [Google Calendar (public)](https://calendar.google.com) | `google_calendar` | Sign-in step | Calendar, About, Time zone, An event, link to the account | Only a calendar its owner made public; "not registered" here means no public calendar, not no Google account |
| [Grammarly](https://grammarly.com) | `grammarly` | Sign-in step | Signs in with, Social login, Passwordless |  |
| [Hercul](https://hercul.hr) | `hercul` | Sign-up form | Registered or not |  |
| [HubSpot](https://hubspot.com) | `hubspot` | Sign-in step | User ID, Signs in with, Portal, SSO portal, Last used |  |
| [Huntr](https://huntr.co) | `huntr` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Inhouse](https://inhouse.ai) | `inhouse` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Insightly](https://insightly.com) | `insightly` | Sign-up form | Registered or not |  |
| [Introdb](https://introdb.app) | `introdb` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Jack & Jill](https://jackandjill.ai) | `jackandjill` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Jamku](https://jamku.app) | `jamku` | Firebase sign-in | Signs in with |  |
| [Kandideeri.ee](https://kandideeri.ee) | `kandideeri` | Sign-up form | Registered or not |  |
| [Kommodo](https://kommodo.ai) | `kommodo` | Firebase sign-in | Signs in with |  |
| [Loom](https://loom.com) | `loom` | Sign-in step | Signs in with |  |
| [Microsoft Teams](https://teams.microsoft.com) | `teams` | Code (sign-in step) | Name, organisation, sign-in name, account type, tenant ID, object ID, disabled, availability, activity, device, out-of-office note | With your Teams token: the name, organisation and availability behind a work or personal address (Teams' search for people outside your organisation); needs `TEAMS_TOKEN` (and `TEAMS_REGION`, or `TEAMS_SKYPE_TOKEN` for a personal account); not asked without it |
| [monday.com](https://monday.com) | `monday` | Sign-in step | Workspaces |  |
| [Moz](https://moz.com) | `moz` | Sign-up form | Registered or not |  |
| [Mural](https://mural.co) | `mural` | Sign-in step | Account status, Company access |  |
| [Orelo](https://orelo.ai) | `orelo` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Passionfroot](https://passionfroot.me) | `passionfroot` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Pavoot](https://pavoot.com) | `pavoot` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Place2Work](https://crafting-codes.com) | `place2work` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Precip](https://precip.ai) | `precip` | Firebase sign-in | Signs in with |  |
| [ProveHire](https://provehire.com) | `provehire` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [QuillBot](https://quillbot.com) | `quillbot` | Firebase sign-in | Signs in with |  |
| [Radiance AI Scheduling](https://radiancebase.com) | `radiance` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [REMA](https://realestatemaps.app) | `rema` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Reqzi Go](https://reqzi.com) | `reqzi` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Reval](https://reval.site) | `reval` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Salesforge](https://salesforge.ai) | `salesforge` | Firebase sign-in | Signs in with |  |
| [SalveX Data](https://salvexdata.com) | `salvexdata` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [SendX](https://sendx.io) | `sendx` | Firebase sign-in | Signs in with |  |
| [Shipd](https://shipd.ai) | `shipd` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [SideHustle](https://sidehustlerbaby.com) | `sidehustle` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [SocialSight](https://socialsight.ai) | `socialsight` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Station Paye](https://stationpaye.com) | `stationpaye` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Sunday](https://sundayapp.io) | `sundayapp` | Firebase sign-in | Signs in with |  |
| [TrackBee](https://trackbee.ai) | `trackbee` | Firebase sign-in | Signs in with |  |
| [Trutee](https://trutee.app) | `trutee` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Tuaagenda](https://tuaagenda.app) | `tuaagenda` | Firebase sign-in | Signs in with |  |
| [Typeform](https://typeform.com) | `typeform` | Sign-in step | Name, Verified, SSO |  |
| [Upwork](https://upwork.com) | `upwork` | Code (sign-up form) | Registered or not | Upwork's sign-up email-availability check (login-less, no reCAPTCHA), reached through the Cloudflare solver; says whether an address has an Upwork account; needs The Cloudflare solver (CLOUDFLARE_SOLVER_BIN); skipped without it |
| [Wix](https://wix.com) | `wix` | Sign-in step | Name, Picture, Verified email, Single sign-on |  |
| [WPS](https://wps.com) | `wps` | Firebase sign-in | Signs in with |  |
| [Xreacher](https://xreacher.com) | `xreacher` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Your Haven Design](https://yourhavendesign.com) | `yourhavendesign` | Clerk sign-in | Name, Picture, Signs in with, Two-factor, Phone (masked) |  |
| [Zapier](https://zapier.com) | `zapier` | Sign-in step | Single sign-on |  |
| [Zcal](https://zcal.co) | `zcal` | Firebase sign-in | Signs in with |  |
| [Zoho](https://zoho.com) | `zoho` | Sign-in step | Organisation, Admin, Signs in with |  |
| [Zoom](https://zoom.us) | `zoom` | Sign-in step | Signs in with |  |
