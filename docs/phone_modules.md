# Phone modules

<!-- Made by `python -m services.phone_accounts docs` from services/phone_checks.yaml and the
     code checks in services/phone_accounts.py. Don't edit by hand: a test fails when it's out of step. -->

The Phone accounts module (`/phone-accounts`) asks 35 sites whether a phone number is registered there, the way each site's own sign-in or sign-up page asks when a number is typed: nothing reaches the number's owner (no SMS, call, messenger code, push, reset or sign-up). Each answer is registered, not registered, couldn't tell (with why) or not asked. The number must carry its country code.

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Microsoft](https://microsoft.com) | `microsoft` | Code (sign-in step) | The sign-in address when Microsoft shows it (masked or not), how the account signs in | A Microsoft account (Outlook, Skype, Xbox) with the number as a sign-in name; login.live.com's identifier step, every prompt off |
| [Playcast](https://playcast.io) | `playcast` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [CagnUp](https://cagnotte.app) | `cagnup` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [FTA Insurance](https://ftainsurance.com.au) | `ftainsurance` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [onebank](https://onebank.com.au) | `onebank` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [ETA Bets](https://etabets.com) | `etabets` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Doctonica](https://doctonica.com) | `doctonica` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Doctronic](https://doctronic.ai) | `doctronic` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Femometer](https://femometer.com) | `femometer` | Sign-in step | User ID, Server |  |
| [Maisha Health](https://maishahealth.dev) | `maishahealth` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [SobrietyHub](https://sobrietyhub.app) | `sobrietyhub` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Tennessee SGO](https://tnsgo.org) | `tnsgo` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [JioSaavn](https://jiosaavn.com) | `jiosaavn` | Sign-up form | Registered or not |  |
| [UrgentWeatherAlerts](https://urgentweatheralerts.org) | `urgentweatheralerts` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [EchoScore](https://echoscore.app) | `echoscore` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Gatekeepers](https://gatekeepers.app) | `gatekeepers` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Southern Heritage Realty Group](https://myshrg.com) | `myshrg` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Zonos](https://zonos.com) | `zonos` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [AliExpress](https://aliexpress.com) | `aliexpress` | Code (sign-in step) | Registered or not | AliExpress's login next step with the number (LOGIN or REGISTER); the code it sends is a separate call, never made |
| [Flipkart](https://flipkart.com) | `flipkart` | Sign-in step | Registered or not |  |
| [Muse](https://usemuse.app) | `usemuse` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [U-Do-It Gutter Delivery](https://udoitdelivery.com) | `udoitdelivery` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Fred](https://fredapp.com) | `fredapp` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [State of Everything](https://stateofeverything.uk) | `stateofeverything` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Willow Stories](https://willow-stories.com) | `willowstories` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Garage (Sunnycode)](https://sunnycode.io) | `sunnycode` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Parsel](https://parsel.app) | `parsel` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Stanley](https://getstanley.ai) | `getstanley` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Evolve](https://evolve.com) | `evolve` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Driver Lyfe](https://lyfe.delivery) | `driverlyfe` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Jack & Jill](https://jackandjill.ai) | `jackandjill` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Mindie](https://mindie.com) | `mindie` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [TrayVerify](https://tray-verify.com) | `trayverify` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Trutee](https://trutee.app) | `trutee` | Clerk sign-in | Email (masked), Name, Picture, Signs in with, Two-factor |  |
| [Zoho](https://zoho.com) | `zoho` | Sign-in step | User ID, Organisation, Signs in with, Data centre |  |
