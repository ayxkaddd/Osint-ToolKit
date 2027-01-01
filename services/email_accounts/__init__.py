"""Email accounts: the sites an email address is registered on, like holehe or blackbird.

Each site is asked the way its own sign-up page ("is this email taken?") or sign-in page
("does this account exist?") asks. Samsung reads only recovery options, stopping before
account verification or sending a reset; nothing reaches the address's owner.
Most checks are data (services/email_checks.yaml);
the few that need code are in people.py, contacts.py, accounts.py and shops.py.

base.py      what a check is, and how one written as data is asked and read
profiles.py  the profile asked for once a site said "registered"
runner.py    the list of checks (CODE_CHECKS), the self-test, a search
tools.py     recording answers, the docs, the command line

Every answer is one of: registered, not_registered, error (the site couldn't tell, and
why: a bot check, a rate limit, an answer the check doesn't know), skipped (Google
without the operator's permission). An error is never taken for "not registered".

Self-test (as username search's sites, services/site_health.py): each check is asked an
address known to be registered there (``known``, generic throwaway addresses) and a
made-up one. A check that says a made-up address is registered is left out of searches
until it passes again; the others only show their state. Results in
assets/email-check-health.json; tested again after RETEST_DAYS in the app's background
(SITE_SELF_TEST=false turns it off) or with the page's button.

Many checks were found through user-scanner (https://github.com/kaifcodec/user-scanner, MIT
License, copyright Kaif) and holehe (https://github.com/megadose/holehe), each tried live and
written again in this format; the ones there that reset a password, send a reminder, try a
login or send a sign-up form that could succeed are not used.

Run from the command line: python -m services.email_accounts check EMAIL [CHECK-ID...]
                           (add --proxies to route checks through the toolkit's proxy list,
                            or --proxies FILE to load proxies from FILE)
                           python -m services.email_accounts selftest [CHECK-ID...]
                           python -m services.email_accounts record CHECK-ID... (answers for the tests)
                           python -m services.email_accounts docs (writes docs/email_modules.md)
"""
from services import akamai_solver  # noqa: F401
from services import cloudflare_solver  # noqa: F401
from services import email_breaches  # noqa: F401
from services import mailbox_service  # noqa: F401
from utils.browser_client import BrowserClient, RequestError  # noqa: F401
from curl_cffi.requests import AsyncSession  # noqa: F401
from utils.config import get_setting  # noqa: F401
from services.mailbox_service import CheckError, _unexpected  # noqa: F401

# Everything other modules, the routes and the tests use from here
from .base import (  # noqa: F401
    logger, CHECKS_FILE, HEALTH_FILE, REGISTERED, NOT_REGISTERED, ERROR, SKIPPED, CHECK_TIMEOUT, MAX_PARALLEL,
    SLOW_AFTER, OK, SAYS_YES, MISSES, BLOCKED, RETEST_DAYS, START_DELAY, ROUND_EVERY, EMAIL_RE, Answer, Check,
    _path, _json_equal, _holds, _matches, PLACEHOLDER_RE, JSON_PLACEHOLDER_RE, _values, ENCODED_IN_URL, _fill,
    _token, METHODS, STOCK_PICTURE, _method, _detail, _profile, _flags, FIREBASE_URL, COGNITO_SRP_A, _firebase,
    _clerk, _cognito, _vtex, _okta, _keycloak, XENFORO_WAIT, _ips, _xenforo, PROVIDERS, _pause, expand,
    _locked_until, LOCK_MAX, SHARED_LIMIT, _lock, _wait_out, own_domains, data_check, _enrich, SELF_TESTING,
    _contact_sync_locks, _contact_sync_lock, _as_date, _bearer, setting_on, made_up_address, valid_email,
)
from .profiles import (  # noqa: F401
    FLICKR_API, FLICKR_KEY_PAGE, FLICKR_KEY_AGE, _flickr_key, FLICKR_LINKS, _flickr, _flickr_text, flickr_profile,
    DROPBOX_API, DROPBOX_FOLDER, DROPBOX_CACHE, DROPBOX_BUDGET, _dropbox_folder, _dropbox_removals, dropbox_session,
    _dropbox_client, _dbx, _dropbox_wait, _dropbox_remove, _dropbox_setup, _dropbox_find, _dropbox_key,
    _dropbox_cache, _dropbox_lookup, dropbox_profile, FITON_CONTACTS, FITON_GENDERS, fiton_profile,
    fiton_contact_profile, _fiton_contact_profile, ARGUS_BASE, ARGUS_UA, ARGUS_CLIENT, ARGUS_AUTO, ARGUS_GENDERS,
    _argus_headers, _argus_provision, _argus_saved, argus_profile, COMPUTRABAJO_COUNTRIES, _computrabajo_country,
    computrabajo, ENRICHERS, ENRICH_DOCS,
)
from .people import (  # noqa: F401
    gravatar, libravatar, _github_get, GITHUB_PROFILE, github, pgp_keys, PANDORA_API, PANDORA_PARTNER, PANDORA_KEYS,
    _pandora_answer, pandora, MAPMY_API, _mapmy_details, mapmywalk, TEAMS_SEARCH, TEAMS_PRESENCE, TEAMS_REGIONS,
    TEAMS_LIVE_SEARCH, _teams_token, teams, VOXER_SEARCH, VOXER_STOCK, _voxer_router, voxer_lookup, voxer,
    NOTION_FIND, notion,
    TRELLO_FIND, trello,
)
from .contacts import (  # noqa: F401
    DUOLINGO_CONTACTS, DUOLINGO_ASSOC, DUOLINGO_USER, DUOLINGO_SIGNUP, DUOLINGO_UPDATE, DUOLINGO_UA, DUOLINGO_CACHE,
    DUOLINGO_FROZEN, DUOLINGO_AUTO, DUOLINGO_USED, DUOLINGO_POLLS, DUOLINGO_POLL_WAIT, _duo_uid, _duo_hash,
    _duo_expired, _duo_picture, _duo_profile, _duo_cache_get, _duo_cache_put, _duo_tokens, _tok_id, _duo_frozen,
    _duo_freeze, _duo_used, _duo_mark_used, _duo_auto_tokens, _duo_auto_add, _duo_provision, _duo_resolve_with,
    _duo_associations, _duo_full_profile, duolingo, _duolingo_contact,
)
from .accounts import (  # noqa: F401
    GITLAB_API, GITLAB_PROFILE, EXPLOIT, _altcha, _exploit_challenge, exploit_in, gitlab, STRIPE_LINK_KEY,
    STRIPE_LINK_SECRET, STRIPE_LINK_FACTORS, _stripe_link_items, _stripe_link_details, stripe_link, MS_LOGIN_PAGE,
    MS_SILENT, MS_FEDERATED, MS_PROOF_EMAIL, MS_PROOF_PHONE, ms_credential_type, _ms_credentials, ms_sign_in_ways,
    microsoft_details, ALI_APP_KEY, ALI_API, aliexpress, VAGARO_LOOKUP, _vagaro_field, _vagaro_profile, vagaro,
    _npm_dict, _npm_people, npm, microsoft, google,
)
from .shops import (  # noqa: F401
    SAMS_GQL, SAMS_AT_ONCE, SAMS_ROUNDS, SAMS_CLIENT, SAMS_LOGIN, SAMS_QUERY,
    SAMS_HEADERS, _sams_blocked, other_addresses, samsclub, SXM_GATEWAY, SXM_HEADERS, SXM_DEVICE, _sxm_token, siriusxm_status,
    siriusxm, YAHOO_DOMAINS, yahoo, UPWORK_SIGNUP, UPWORK_GQL, UPWORK_PLAIN_TRIES, _upwork_answer, _upwork_plain,
    upwork, samsung, DOORDASH_ORIGIN, DOORDASH_CLIENT_ID, doordash, facebook, snapchat_browser, lidl_email,
    caratlane, RUNTASTIC_APP_KEY, RUNTASTIC_APP_SECRET, runtastic, BIRDIES_KEY, BIRDIES_IV, BIRDIES_VERSION,
    _birdies_aes, eighteen_birdies, walmart, trocvelo, bbc, amazon, tripcom,
    nytimes, rambler,
)
from .runner import (  # noqa: F401
    CODE_CHECKS, _loaded, all_checks, find_checks, gate_ok, Health, health, _run, _ask, test_check, self_test,
    run_forever, checks_status, sse, tell_when_slow, _result, search, slow_first,
)
from .tools import (  # noqa: F401
    _set_path, pruned_answer, record, DOCS_FILE, ASKS, _cell, docs, _cli,
)
