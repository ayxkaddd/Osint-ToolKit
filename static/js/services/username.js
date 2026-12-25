window.currentService = 'username';

// Stand-in pictures sites show when there is none (SoundCloud's default_avatar_large.png...)
const DEFAULT_PICTURE =
    /default[_-]?(avatar|profile|user|photo|image|pic)|(avatar|profile|user)[_-]?default|\/defaults?\/|no[_-]?(avatar|photo|image)|placeholder|blank[_-]?(avatar|profile)/i;

class OSINTSearch {
    constructor() {
        this.eventSource = null;
        this.searchActive = false;
        this.results = [];
        this.resultsByCategory = {};
        this.viewMode = 'flat';
        this.activeCategory = 'all';
        this.stats = {
            scanned: 0,
            total: 0,
            found: 0,
            unchecked: 0,
        };
        // Following the clues: the typed username, every clue by username (lowercase), which
        // usernames the cards show, and the tree branches unfolded past their first rows
        this.rootUsername = '';
        this.clues = new Map();
        this.searchedFilter = 'all';
        this.treeOpen = new Set();

        this.initializeElements();
        this.bindEvents();
    }

    initializeElements() {
        this.elements = {
            form: document.getElementById('searchForm'),
            searchBtn: document.getElementById('searchBtn'),
            stopBtn: document.getElementById('stopBtn'),
            progressSection: document.getElementById('progressSection'),
            progressBar: document.getElementById('progressBar'),
            progressText: document.getElementById('progressText'),
            progressPercent: document.getElementById('progressPercent'),
            sourcesScanned: document.getElementById('sourcesScanned'),
            usernamesFound: document.getElementById('usernamesFound'),
            totalAccounts: document.getElementById('totalAccounts'),
            currentlyChecking: document.getElementById('currentlyChecking'),
            currentSite: document.getElementById('currentSite'),
            resultsContainer: document.getElementById('resultsContainer'),
            resultsMasonry: document.getElementById('resultsMasonry'),
            groupedResults: document.getElementById('groupedResults'),
            categoryStats: document.getElementById('categoryStats'),
            categoryStatsGrid: document.getElementById('categoryStatsGrid'),
            filterSection: document.getElementById('filterSection'),
            categoryFilter: document.getElementById('categoryFilter'),
            flatViewBtn: document.getElementById('flatViewBtn'),
            groupedViewBtn: document.getElementById('groupedViewBtn'),
            overview: document.getElementById('usernameOverview'),
            mailboxes: document.getElementById('usernameMailboxes'),
            checkMailboxes: document.getElementById('checkMailboxes'),
            followClues: document.getElementById('followClues'),
            deepSearch: document.getElementById('deepSearch'),
            sitesLine: document.getElementById('usernameSites'),
            clueBar: document.getElementById('usernameClues'),
            treeViewBtn: document.getElementById('treeViewBtn'),
            treeResults: document.getElementById('treeResults'),
            searchedFilter: document.getElementById('searchedFilter'),
        };
    }

    bindEvents() {
        if (this.elements.form) {
            this.elements.form.addEventListener('submit', (e) => {
                e.preventDefault();
                this.startSearch();
            });
        }

        if (this.elements.stopBtn) {
            this.elements.stopBtn.addEventListener('click', () => {
                this.stopSearch();
            });
        }

        if (this.elements.categoryFilter) {
            this.elements.categoryFilter.addEventListener('change', (e) => {
                this.filterByCategory(e.target.value);
            });
        }

        if (this.elements.flatViewBtn) {
            this.elements.flatViewBtn.addEventListener('click', () => {
                this.switchView('flat');
            });
        }

        if (this.elements.groupedViewBtn) {
            this.elements.groupedViewBtn.addEventListener('click', () => {
                this.switchView('grouped');
            });
        }
        this.bindMailboxEvents();
        this.bindSiteOptions();
        this.bindClueEvents();
    }

    // ---------------------------------------------------------------------------
    // Email providers: is the username also a mailbox (someuser@gmail.com, @outlook.com...)?
    // Opt-in with the checkbox under the search box; the results stream in with the sites.
    // ---------------------------------------------------------------------------

    getPlatformIcon(siteName, category) {
        const name = siteName.toLowerCase();

        // Social platforms
        if (name.includes('github')) return { class: 'github-green', icon: 'GH' };
        if (name.includes('twitter') || name.includes('x.com')) return { class: 'twitter-blue', icon: '𝕏' };
        if (name.includes('instagram')) return { class: 'instagram-gradient', icon: 'IG' };
        if (name.includes('linkedin')) return { class: 'linkedin-blue', icon: 'in' };
        if (name.includes('reddit')) return { class: 'reddit-orange', icon: 'R' };
        if (name.includes('discord')) return { class: 'discord-purple', icon: 'D' };
        if (name.includes('telegram')) return { class: 'telegram-blue', icon: 'TG' };
        if (name.includes('snapchat')) return { class: 'snapchat-yellow', icon: 'SC' };
        if (name.includes('mastodon')) return { class: 'mastodon-purple', icon: 'M' };

        // Gaming platforms
        if (name.includes('steam')) return { class: 'steam-blue', icon: 'ST' };
        if (name.includes('epic')) return { class: 'epic-black', icon: 'EG' };
        if (name.includes('twitch')) return { class: 'twitch-purple', icon: 'TW' };

        // Media platforms
        if (name.includes('spotify')) return { class: 'spotify-green', icon: '♪' };
        if (name.includes('youtube')) return { class: 'youtube-red', icon: 'YT' };
        if (name.includes('tiktok')) return { class: 'tiktok-black', icon: 'TT' };
        if (name.includes('pinterest')) return { class: 'pinterest-red', icon: 'P' };
        if (name.includes('vimeo')) return { class: 'vimeo-blue', icon: 'V' };

        // Developer platforms
        if (name.includes('gitlab')) return { class: 'gitlab-orange', icon: 'GL' };
        if (name.includes('stackoverflow') || name.includes('stack overflow'))
            return { class: 'stackoverflow-orange', icon: 'SO' };

        // Other platforms
        if (name.includes('cashapp')) return { class: 'cashapp-green', icon: '$' };
        if (name.includes('patreon')) return { class: 'patreon-orange', icon: 'PT' };

        const firstLetter = siteName.charAt(0).toUpperCase();
        const secondLetter = siteName.length > 1 ? siteName.charAt(1).toUpperCase() : '';

        return {
            class: 'bg-gray-600',
            icon: firstLetter + secondLetter,
        };
    }

    // retrySites: re-check only these (they errored last time) and keep current results
    startSearch(retrySites = null) {
        if (this.searchActive) return;

        const username = retrySites ? this.lastUsername : document.getElementById('usernameSearchInput').value.trim();
        if (!username) return;

        this.retrying = Boolean(retrySites);
        document.getElementById('usernameRetryBox')?.remove();
        if (this.retrying) {
            this.stats.unchecked = Math.max(0, this.stats.unchecked - retrySites.length);
            this.updateStats();
        } else {
            this.resetResults();
            this.rootUsername = username;
            this.saved = null; // the saved result (savedResult) a retry adds to
        }
        this.lastUsername = username;
        this.erroredSites = [];
        this.errorReasons = {}; // site -> why it couldn't be checked
        this.showProgress();
        this.searchActive = true;
        this.elements.searchBtn.innerHTML = '<i class="fas fa-spinner fa-spin mr-2"></i>Searching…';
        this.elements.searchBtn.disabled = true;
        this.elements.stopBtn.classList.remove('hidden');

        const only = (retrySites || []).map((name) => `&only_sites=${encodeURIComponent(name)}`).join('');
        // Email providers: opt-in, and not on a re-check of the sites that errored
        const mailboxes = !retrySites && this.elements.checkMailboxes && this.elements.checkMailboxes.checked;
        if (!retrySites) this.resetMailboxes(mailboxes);
        if (mailboxes) this.loadMailboxStatus().then(() => this.queueMailboxes());
        // Following clues: not on a re-check either (the usernames were followed the first time)
        const follow = !retrySites && this.elements.followClues?.checked;
        // Deep search: a re-check keeps what the search it repeats had (its sites may be deep ones)
        if (!retrySites) this.lastDeep = Boolean(this.elements.deepSearch?.checked);
        const deep = this.lastDeep ? '&deep=true' : '';
        const url = `/api/username/search/stream?username=${encodeURIComponent(username)}&include_duckduckgo=false&extract_profile=true${mailboxes ? '&check_mailboxes=true' : ''}${follow ? '&follow_clues=true' : ''}${deep}${only}${savedResult.retryQuery(this.saved)}`;

        const source = new EventSource(url);
        this.eventSource = source;
        savedResult.listen(source, (saved) => {
            if (this.eventSource === source) this.saved = saved;
        });

        this.eventSource.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                this.handleEvent(data);
            } catch (error) {
                console.error('Error parsing event data:', error);
            }
        };

        this.eventSource.onerror = (error) => {
            console.error('EventSource error:', error);
            this.stopSearch();
        };
    }

    handleEvent(event) {
        switch (event.event_type) {
            case 'search_started':
                if (!this.retrying) this.stats.total = event.data.total_sites;
                if (!this.retrying) this.showLeftOut(event.data.left_out, event.data.total_sites);
                this.updateStats();
                break;

            case 'site_checking':
                this.inFrame('checking', () => this.showCurrentlyChecking(event.data.site_name));
                break;

            case 'site_result':
                this.countForClue(event.data);
                if (event.data.status === 'found') {
                    this.handleFoundResult(event.data);
                } else if (event.data.status === 'error' || event.data.status === 'rate_limited') {
                    // The site couldn't be checked: "not found" would be wrong
                    this.stats.unchecked++;
                    // only the typed username's sites are offered for a re-check
                    if (event.data.site_name && this.isRoot(event.data.searched)) {
                        this.erroredSites.push(event.data.site_name);
                        this.errorReasons[event.data.site_name] = event.data.error_message || event.data.status;
                    }
                    this.updateStats();
                }
                if (event.data.progress && !this.retrying) {
                    this.updateProgress(event.data.progress);
                }
                break;

            case 'mailbox_result':
                this.addMailboxResult(event.data);
                break;

            case 'mailbox_completed':
                this.finishMailboxes();
                break;

            case 'profile_extracted':
                this.handleProfileExtracted(event.data);
                break;

            case 'clue_found':
                this.handleClue(event.data);
                break;

            case 'username_started':
                this.updateClue(event.data.username, { status: 'searching', checked: 0, found: 0 });
                this.addSearchedOption(event.data.username);
                break;

            case 'username_completed':
                this.updateClue(event.data.username, {
                    status: 'done',
                    checked: event.data.checked,
                    found: event.data.found,
                });
                break;

            case 'search_completed':
                this.handleSearchCompleted(event.data);
                break;

            case 'error':
                // The server couldn't run the search (e.g. no WhatsMyName site list)
                showTemporaryNotification(event.data.message || 'The search failed', 'error');
                this.stopSearch();
                break;
        }
    }

    showCurrentlyChecking(siteName) {
        this.elements.currentSite.textContent = siteName;
        this.elements.currentlyChecking.classList.remove('hidden');
    }

    handleFoundResult(data) {
        const result = {
            siteName: data.site_name,
            category: data.category,
            url: data.url,
            statusCode: data.status_code,
            profileData: data.profile_data,
            responseTime: data.response_time,
            checkedAt: data.checked_at,
            // The account is under this name, also when the profile doesn't repeat it (a
            // followed clue's accounts are under that username)
            searched: data.searched || this.lastUsername,
            clues: data.clues || [],
        };

        const early = this.earlyProfiles?.get(`${result.siteName}\n${result.url}`);
        if (early) {
            this.earlyProfiles.delete(`${result.siteName}\n${result.url}`);
            result.profileData = early.profile_data;
            result.clues = early.clues || result.clues;
        }
        this.results.push(result);
        result.clues.forEach((clue) => this.noteClue(clue, result));

        if (!this.resultsByCategory[result.category]) {
            this.resultsByCategory[result.category] = [];
        }
        this.resultsByCategory[result.category].push(result);

        if (this.shows(result)) this.addResultCard(result);
        this.stats.found++;
        this.updateStats();
        this.updateCategoryStats();
        this.queueOverview();
        this.queueTree();
    }

    // Page updates the stream asks for many times a frame (thousands of sites answer within
    // seconds) are made once, in the next frame, in the order they were last asked for
    inFrame(key, work) {
        if (!this.frameWork) this.frameWork = new Map();
        const first = this.frameWork.size === 0;
        this.frameWork.delete(key);
        this.frameWork.set(key, work);
        if (!first) return;
        requestAnimationFrame(() => {
            const pending = this.frameWork;
            this.frameWork = new Map();
            pending.forEach((run) => run());
        });
    }

    // Who the accounts point to (photos, names, handles, places, when it was active), in the
    // same summary as the OSINT Industries results. Rebuilt at most once per frame.
    queueOverview() {
        if (this.overviewQueued) return;
        this.overviewQueued = true;
        requestAnimationFrame(() => {
            this.overviewQueued = false;
            this.renderOverview();
        });
    }

    renderOverview() {
        const container = this.elements.overview;
        if (!container || typeof oiSummaryHtml !== 'function') return;
        const accounts = this.results.map((result) => {
            const info = this.extractKeyInfo(result.profileData);
            return {
                module: result.siteName,
                name: info.fullName ? String(info.fullName) : null,
                username: info.username,
                picture: info.profileImage ? this.getAbsoluteUrl(info.profileImage) : null,
                location: info.country,
                created: info.createdDate ? info.createdDate.toISOString() : null,
                last_seen: info.lastActiveDate ? info.lastActiveDate.toISOString() : null,
            };
        });
        // Mailboxes found at email providers: their addresses, and Gravatar's name and picture
        this.foundMailboxes().forEach((mailbox) => {
            const details = mailbox.details || {};
            accounts.push({
                module: mailbox.provider,
                email: mailbox.email,
                name: details.name || null,
                picture: details.picture || null,
                location: details.location || null,
            });
        });
        const html = oiSummaryHtml(accounts, { timeline: false });
        // Most results add nothing to the summary: leave it alone then
        if (html === this.overviewHtml) return;
        this.overviewHtml = html;
        // The photos already shown stay as they are (rebuilding them made them blink)
        replaceKeepingImages(container, html);
    }

    updateProgress(progress) {
        this.stats.scanned = progress.checked;
        this.inFrame('progress', () => {
            const percentage = progress.percentage;
            this.elements.progressBar.style.width = `${percentage}%`;
            this.elements.progressText.textContent = `${progress.checked} / ${progress.total}`;
            this.elements.progressPercent.textContent = `${Math.round(percentage)}%`;
            this.elements.currentlyChecking.classList.add('hidden');
        });
        this.updateStats();
    }

    updateStats() {
        this.inFrame('stats', () => {
            this.elements.sourcesScanned.textContent = this.stats.scanned;
            this.elements.usernamesFound.textContent = this.stats.found;
            this.elements.totalAccounts.textContent = this.stats.unchecked || 0;
        });
    }

    showProgress() {
        this.elements.progressSection.classList.remove('hidden');
    }

    resetResults() {
        this.frameWork?.clear(); // the previous search's progress, not yet on the page
        this.results = [];
        this.resultsByCategory = {};
        this.stats = { scanned: 0, total: 0, found: 0, unchecked: 0 };
        this.viewMode = 'flat';
        this.activeCategory = 'all';
        masonryLayout(this.elements.resultsMasonry);
        this.elements.groupedResults.innerHTML = '';
        this.elements.resultsMasonry.classList.remove('hidden');
        this.elements.groupedResults.classList.add('hidden');
        this.elements.flatViewBtn.classList.add('active');
        this.elements.groupedViewBtn.classList.remove('active');
        this.elements.currentlyChecking.classList.add('hidden');
        this.elements.categoryStats.classList.add('hidden');
        this.elements.filterSection.classList.add('hidden');
        this.elements.categoryFilter.classList.add('hidden');
        this.elements.treeViewBtn?.classList.remove('active');
        this.elements.treeResults?.classList.add('hidden');
        if (this.elements.treeResults) this.elements.treeResults.innerHTML = '';
        this.clues = new Map();
        this.earlyProfiles = new Map();
        this.treeOpen = new Set();
        this.searchedFilter = 'all';
        this.updateSearchedFilter();
        this.renderClues();
        if (this.elements.overview) this.elements.overview.innerHTML = '';
        this.overviewHtml = '';
        document.getElementById('usernameRetryBox')?.remove(); // belongs to the previous search
        this.resetMailboxes(false);
        this.updateStats();

        this.elements.progressBar.style.width = '0%';
        this.elements.progressText.textContent = '0 / 0';
        this.elements.progressPercent.textContent = '0%';
    }

    // ---------------------------------------------------------------------------
    // Following the clues: a found profile that names another username or links to an
    // account elsewhere leads to that username. The server follows the strong ones (up to
    // its limits) in the same search; the rest are suggested here with a Search button.
    // ---------------------------------------------------------------------------

    // ---------------------------------------------------------------------------
    // The sites: WhatsMyName's, and Maigret's once the self-test saw them work
    // (services/site_health.py). The line under the options says what a search asks.
    // ---------------------------------------------------------------------------

    bindSiteOptions() {
        const box = this.elements.deepSearch;
        if (box) {
            try {
                box.checked = localStorage.getItem('username.deep') === '1';
            } catch (error) {
                // no storage: off
            }
            box.addEventListener('change', () => {
                try {
                    localStorage.setItem('username.deep', box.checked ? '1' : '0');
                } catch (error) {
                    // not remembered, still used for this search
                }
            });
        }
        this.elements.sitesLine?.addEventListener('click', async (event) => {
            if (!event.target.closest('[data-sites-test]')) return;
            try {
                const response = await fetch('/api/username/sites/self-test', { method: 'POST' });
                const data = await response.json();
                showTemporaryNotification(
                    data.started ? `Testing ${data.due} sites in the background` : 'Every site was tested recently',
                    'info'
                );
            } catch (error) {
                showTemporaryNotification("Couldn't start the test", 'error');
            }
            this.loadSites();
        });
        this.loadSites();
    }

    async loadSites() {
        clearTimeout(this.sitesTimer);
        let data;
        try {
            const response = await fetch('/api/username/sites');
            if (!response.ok) return;
            data = await response.json();
        } catch (error) {
            return;
        }
        const c = data.counts || {};
        const n = (key) => c[key] || 0;
        const fmt = (value) => Number(value).toLocaleString('en-US');
        const deep = n('maigret_deep_ok');
        const untested = n('maigret_top_untested') + n('maigret_deep_untested');
        const failed = ['top', 'deep']
            .flatMap((tier) => ['blocked', 'misses', 'yes_to_anything', 'stale'].map((s) => n(`maigret_${tier}_${s}`)))
            .reduce((a, b) => a + b, 0);
        const dropped = n('wmn_stale') + n('wmn_yes_to_anything');
        const test = data.self_test || {};
        const parts = [
            `${fmt(n('wmn'))} WhatsMyName sites` +
                (n('maigret_top_ok') ? ` + ${fmt(n('maigret_top_ok'))} from Maigret` : ''),
            deep && `Deep search adds ${fmt(deep)}`,
            dropped && `${fmt(dropped)} left out (their check no longer works or says yes to any name)`,
            test.running
                ? `testing sites: ${fmt(test.progress.done)} of ${fmt(test.progress.total)}`
                : [
                      untested && data.maigret && `${fmt(untested)} of Maigret's not tested yet`,
                      failed && data.maigret && `${fmt(failed)} of Maigret's failed the test (blocked here, or wrong)`,
                  ]
                      .filter(Boolean)
                      .join(' · '),
            test.last_checked && !test.running && `tested ${timeAgo(test.last_checked * 1000)}`,
        ].filter(Boolean);
        const link =
            !test.running && test.enabled !== false && (untested || dropped)
                ? ` · <button type="button" data-sites-test class="underline hover:text-gray-300">Test sites now</button>`
                : '';
        this.elements.sitesLine.innerHTML = escapeHtml(parts.join(' · ')) + link;
        if (test.running && !document.hidden) this.sitesTimer = setTimeout(() => this.loadSites(), 5000);
    }

    // What this search didn't ask, and why (the sites line says it in general)
    showLeftOut(leftOut, asked) {
        if (!leftOut || !this.elements.sitesLine) return;
        const fmt = (value) => Number(value).toLocaleString('en-US');
        const why = {
            not_allowed: "that don't allow this name",
            false_positive: 'that say yes to any name',
            stale: 'whose check no longer works',
            untested: 'not tested yet',
            failed: 'that failed the test',
            deep: 'small ones (Deep search)',
        };
        const parts = Object.entries(leftOut).map(([key, count]) => `${fmt(count)} ${why[key] || key}`);
        this.elements.sitesLine.textContent = `This search asks ${fmt(asked)} sites; left out: ${parts.join(', ')}`;
    }

    handleSearchCompleted(data) {
        const wasRetry = this.retrying;
        (data.followed || []).forEach((item) =>
            this.updateClue(item.username, { status: 'done', found: item.found, checked: item.checked })
        );
        this.stopSearch();
        const errored = [...new Set(this.erroredSites || [])];
        if (wasRetry) {
            showTemporaryNotification(
                errored.length
                    ? `Retried - ${errored.length} site${errored.length === 1 ? '' : 's'} still couldn't be checked`
                    : 'Retried - every site was checked this time',
                errored.length ? 'info' : 'success'
            );
        }
        if (!errored.length) return;
        // Absence on a site that errored isn't proof the account doesn't exist: offer a re-check
        const box = document.createElement('div');
        box.id = 'usernameRetryBox';
        box.className =
            'mb-4 flex items-center justify-between gap-3 flex-wrap bg-yellow-900/20 border border-yellow-700/50 rounded-lg px-4 py-2 text-sm text-yellow-100';
        box.innerHTML = `
            <span>${errored.length} site${errored.length === 1 ? '' : 's'} couldn't be checked (errors, blocks or rate limits) - no result there isn't proof the account doesn't exist.
                <details class="inline"><summary class="inline cursor-pointer text-yellow-300/80 underline">which</summary>
                <span class="block text-xs text-yellow-200/70 mt-1 space-y-0.5">${errored
                    .map(
                        (name) =>
                            `<span class="block"><b class="text-yellow-100">${escapeHtml(name)}</b>${
                                this.errorReasons[name] ? ` - ${escapeHtml(this.errorReasons[name])}` : ''
                            }</span>`
                    )
                    .join('')}</span></details></span>
            <button type="button" class="px-3 py-1.5 rounded-lg bg-yellow-700/60 hover:bg-yellow-600/70 text-white shrink-0">Retry ${errored.length} site${errored.length === 1 ? '' : 's'}</button>`;
        box.querySelector('button').addEventListener('click', () => this.startSearch(errored));
        // Below the search box and its options, above the counts
        const anchor = document.getElementById('searchOptions') || this.elements.stopBtn.parentElement;
        anchor.insertAdjacentElement('afterend', box);
    }

    stopSearch() {
        if (this.eventSource) {
            this.eventSource.close();
            this.eventSource = null;
        }

        this.searchActive = false;
        this.retrying = false;
        this.finishMailboxes();
        // usernames that were still to be searched when the search stopped
        this.clues.forEach((clue) => {
            if (clue.status === 'searching' || clue.status === 'queued') clue.status = 'stopped';
        });
        this.renderClues();
        this.elements.searchBtn.disabled = false;
        this.elements.searchBtn.innerHTML = '<i class="fas fa-search mr-2"></i>Search username';
        this.elements.stopBtn.classList.add('hidden');
        this.elements.currentlyChecking.classList.add('hidden');
    }
}

document.addEventListener('DOMContentLoaded', () => {
    window.osintSearch = new OSINTSearch();

    window.loadResultIntoView = function (data, record) {
        if (!window.osintSearch) return;

        const search = window.osintSearch;
        search.resetResults();
        search.lastUsername = data.username || '';
        search.rootUsername = data.username || '';
        search.saved = savedResult.fromRecord(record);
        // Email providers checked with this search: found addresses, and the others by domain
        if (data.mailboxes || data.mailbox_checks) {
            search.resetMailboxes(true);
            (data.mailboxes || []).forEach((mailbox) => search.addMailboxResult(mailbox));
            Object.entries(data.mailbox_checks || {}).forEach(([status, entries]) =>
                (entries || []).forEach((entry) =>
                    search.addMailboxResult({
                        provider: entry.provider,
                        email: `${data.username}@${entry.domain}`,
                        status,
                        reason: entry.reason,
                        details: /permission/i.test(entry.reason || '') ? { needs_permission: true } : {},
                    })
                )
            );
            search.finishMailboxes();
            search.loadMailboxStatus().then(() => search.queueMailboxes());
        }

        // Update stats
        if (data.stats) {
            search.stats.total = data.stats.total || 0;
            search.stats.scanned = data.stats.checked || data.stats.scanned || data.stats.total || 0;
            search.stats.unchecked = data.stats.errors || 0;
            search.updateStats();
        }
        const input = document.getElementById('usernameSearchInput');
        if (data.username && input) input.value = data.username;

        // The usernames its clues led to, then the accounts (with their clues)
        (data.followed || []).forEach((item) => {
            const via = item.via || {};
            search.noteClue(
                {
                    value: item.username,
                    kind: via.link ? 'link' : 'username',
                    link: via.link,
                    field: via.field,
                    action: 'follow',
                },
                { searched: via.username, siteName: via.site_name, url: via.url }
            );
            search.updateClue(item.username, { status: 'done', found: item.found, checked: item.checked });
            search.addSearchedOption(item.username);
        });
        if (data.results && Array.isArray(data.results)) {
            data.results.forEach((result) => {
                if (result.status === 'found') {
                    search.handleFoundResult(result);
                }
            });
        }

        // Show results section
        search.elements.resultsContainer.classList.remove('hidden');
        search.elements.categoryStats.classList.remove('hidden');
        search.elements.filterSection.classList.remove('hidden');
    };
});

function usernameBannerFailed(img) {
    img.closest('.username-profile-card')?.classList.remove('has-banner');
    img.parentElement.remove();
}

function usernameAvatarFailed(img) {
    img.closest('.username-profile-pic')?.classList.add('no-avatar');
}

registerActions({ usernameBannerFailed, usernameAvatarFailed });
