# Phone modules

<!-- Made by `python -m services.phone_accounts docs` from services/phone_checks.yaml and the
     code checks in services/phone_accounts.py. Don't edit by hand: a test fails when it's out of step. -->

The Phone accounts module (`/phone-accounts`) asks 2 sites whether a phone number is registered there, the way each site's own sign-in or sign-up page asks when a number is typed: nothing reaches the number's owner (no SMS, call, messenger code, push, reset or sign-up). Each answer is registered, not registered, couldn't tell (with why) or not asked. The number must carry its country code.

| Site | ID | Asks | Returns | Note |
|---|---|---|---|---|
| [Microsoft](https://microsoft.com) | `microsoft` | Code (sign-in step) | The sign-in address when Microsoft shows it (masked or not), how the account signs in | A Microsoft account (Outlook, Skype, Xbox) with the number as a sign-in name; login.live.com's identifier step, every prompt off |
| [Zoho](https://zoho.com) | `zoho` | Sign-in step | User ID, Organisation, Signs in with, Data centre |  |
