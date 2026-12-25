// Username search: the username's addresses at the email providers. Methods of OSINTSearch (username.js).

'use strict'; // as in the class these methods belong to

Object.assign(OSINTSearch.prototype, {
    bindMailboxEvents() {
        const box = this.elements.checkMailboxes;
        if (box) {
            try {
                box.checked = localStorage.getItem('username.checkMailboxes') === '1';
            } catch (error) {
                // no storage (private window): the box just starts unticked
            }
            box.addEventListener('change', () => {
                try {
                    localStorage.setItem('username.checkMailboxes', box.checked ? '1' : '0');
                } catch (error) {
                    // not remembered, still used for this search
                }
            });
        }
        this.elements.mailboxes?.addEventListener('click', (event) => {
            if (event.target.closest('[data-mailbox-gmail-allow]')) this.openGmailPermission();
            if (event.target.closest('[data-mailbox-gmail-off]')) this.setGmailPermission(false);
            if (event.target.closest('[data-mailbox-retry]')) this.retryMailboxes();
        });
    },

    resetMailboxes(active = false) {
        this.mailboxRetry?.close(); // a re-check of the previous search's providers
        this.mailboxRetry = null;
        this.mailboxes = { active, running: active, results: [] };
        this.mailboxHtml = '';
        if (this.elements.mailboxes) this.elements.mailboxes.innerHTML = '';
        if (active) this.queueMailboxes();
    },

    addMailboxResult(result) {
        if (!this.mailboxes?.active) return;
        // A re-check (Gmail once allowed) replaces the earlier answer for that address; an error doesn't
        const before = this.mailboxes.results.find((r) => r.email === result.email);
        if (result.status === 'error' && before && before.status !== 'error') return;
        this.mailboxes.results = this.mailboxes.results.filter((r) => r.email !== result.email);
        this.mailboxes.results.push(result);
        this.queueMailboxes();
        if (result.status === 'found') this.queueOverview();
    },

    finishMailboxes() {
        if (!this.mailboxes?.active || !this.mailboxes.running) return;
        this.mailboxes.running = false;
        this.queueMailboxes();
    },

    // Ask again only the providers that couldn't tell (timeouts, rate limits, blocks), as the
    // sites' "Retry" does: the answers replace the earlier ones, and are saved like a search
    retryMailboxes() {
        if (!this.mailboxes?.active || this.mailboxes.running || !this.lastUsername) return;
        const failed = this.mailboxes.results.filter((r) => r.status === 'error');
        const providers = [...new Set(failed.map((r) => r.provider))];
        if (!providers.length) return;
        this.mailboxes.running = true;
        this.queueMailboxes();
        const query = providers.map((name) => `&mailbox_providers=${encodeURIComponent(name)}`).join('');
        const source = new EventSource(
            `/api/username/search/stream?username=${encodeURIComponent(this.lastUsername)}${query}${savedResult.retryQuery(this.saved)}`
        );
        this.mailboxRetry = source;
        savedResult.listen(source, (saved) => {
            if (this.mailboxRetry === source) this.saved = saved;
        });
        const finish = (problem) => {
            source.close();
            if (this.mailboxRetry !== source) return; // a new search took over
            this.mailboxRetry = null;
            this.finishMailboxes();
            const still = this.mailboxes.results.filter((r) => r.status === 'error').length;
            if (problem) showTemporaryNotification(problem, 'error');
            else
                showTemporaryNotification(
                    still
                        ? `Retried - ${still} address${still === 1 ? '' : 'es'} still couldn't be checked`
                        : 'Retried - every address was checked this time',
                    still ? 'info' : 'success'
                );
        };
        source.onmessage = (message) => {
            let event;
            try {
                event = JSON.parse(message.data);
            } catch (error) {
                return;
            }
            if (this.mailboxRetry !== source) return source.close();
            if (event.event_type === 'mailbox_result') this.addMailboxResult(event.data);
            else if (event.event_type === 'search_completed') finish();
            else if (event.event_type === 'error') finish(event.data.message || "Couldn't check the providers again");
        };
        source.onerror = () => finish("Couldn't check the providers again");
    },

    foundMailboxes() {
        return (this.mailboxes?.results || []).filter((r) => r.status === 'found');
    },

    queueMailboxes() {
        if (this.mailboxesQueued) return;
        this.mailboxesQueued = true;
        requestAnimationFrame(() => {
            this.mailboxesQueued = false;
            this.renderMailboxes();
        });
    },

    async loadMailboxStatus() {
        if (this.mailboxStatus) return this.mailboxStatus;
        try {
            const response = await fetch('/api/username/mailboxes/status');
            if (response.ok) this.mailboxStatus = await response.json();
        } catch (error) {
            // the panel works without it; only the Gmail lines need it
        }
        return this.mailboxStatus || {};
    },

    renderMailboxes() {
        const container = this.elements.mailboxes;
        if (!container || !this.mailboxes?.active) return;
        const results = this.mailboxes.results;
        const by = (status) => results.filter((r) => r.status === status);
        const found = by('found');
        const missing = by('not_found');
        const failed = by('error');
        const gmailWaiting = results.find((r) => r.details && r.details.needs_permission);
        const skipped = by('skipped').filter((r) => r !== gmailWaiting);
        const running = this.mailboxes.running;
        const status = running
            ? `<span class="flex items-center gap-2"><i class="fas fa-spinner fa-spin"></i>Checking email providers…</span>`
            : [
                  `${found.length} found`,
                  missing.length && `${missing.length} not registered`,
                  failed.length && `${failed.length} couldn't check`,
              ]
                  .filter(Boolean)
                  .join(' · ');
        const list = (title, items, withReason) =>
            items.length
                ? `<details class="mt-2 text-xs text-gray-400">
                    <summary class="cursor-pointer w-fit hover:text-gray-200">${escapeHtml(title)} (${items.length})</summary>
                    <div class="mt-1.5 space-y-0.5">${items
                        .map(
                            (r) =>
                                `<div class="flex items-center gap-1.5 flex-wrap">${mailboxIcon(r.provider, r.email, 'w-3.5 h-3.5')}<span class="text-gray-300">${escapeHtml(r.email)}</span>${
                                    withReason && r.reason
                                        ? ` <span class="text-gray-500">- ${escapeHtml(r.reason)}</span>`
                                        : ''
                                }</div>`
                        )
                        .join('')}</div>
                </details>`
                : '';
        const permitted = this.mailboxStatus && this.mailboxStatus.gmail_permission;
        const html = `
            <section class="username-category-section p-4 mb-4">
                <div class="flex items-center justify-between gap-3 flex-wrap">
                    <h2 class="flex items-center gap-2 text-sm font-semibold text-white"><i class="fas fa-envelope w-4 text-purple-300 text-[14px] text-center" aria-hidden="true"></i>Email addresses</h2>
                    <span class="text-xs text-gray-400">${status}</span>
                </div>
                ${
                    found.length
                        ? `<div class="flex flex-wrap gap-2 mt-3">${found.map((r) => this.mailboxChip(r)).join('')}</div>`
                        : !running
                          ? '<p class="mt-2 text-sm text-gray-500">No mailbox with this name at the providers that answered.</p>'
                          : ''
                }
                ${
                    gmailWaiting
                        ? `<div class="mt-3 flex items-center justify-between gap-3 flex-wrap bg-yellow-900/20 border border-yellow-700/50 rounded-lg px-4 py-2 text-sm text-yellow-100">
                    <span>Gmail wasn't checked: it needs your permission to use your Google session.</span>
                    <button type="button" data-mailbox-gmail-allow class="px-3 py-1.5 rounded-lg bg-yellow-700/60 hover:bg-yellow-600/70 text-white shrink-0">Allow…</button>
                </div>`
                        : ''
                }
                ${
                    failed.length && !running && this.lastUsername
                        ? `<div class="mt-3 flex items-center justify-between gap-3 flex-wrap bg-yellow-900/20 border border-yellow-700/50 rounded-lg px-4 py-2 text-sm text-yellow-100">
                    <span>${failed.length} address${failed.length === 1 ? '' : 'es'} couldn't be checked (timeouts, blocks or rate limits) - that isn't proof they don't exist.</span>
                    <button type="button" data-mailbox-retry class="px-3 py-1.5 rounded-lg bg-yellow-700/60 hover:bg-yellow-600/70 text-white shrink-0">Retry ${failed.length}</button>
                </div>`
                        : ''
                }
                ${list("Couldn't check", failed, true)}
                ${list('Not registered', missing, false)}
                ${list('Not checked', skipped, true)}
                ${
                    permitted
                        ? `<button type="button" data-mailbox-gmail-off class="mt-3 text-xs text-gray-500 hover:text-gray-300 underline">Gmail is checked with your Google session · turn off</button>`
                        : ''
                }
            </section>`;
        if (html === this.mailboxHtml) return;
        this.mailboxHtml = html;
        replaceKeepingImages(container, html);
    },

    // A found address: provider, the address as a pivot chip, and what Gravatar or Google add
    mailboxChip(result) {
        const details = result.details || {};
        const picture = safeUrl(details.picture);
        const aliases = result.aliases || [];
        return `
            <div class="inline-flex items-center gap-2 max-w-full px-2.5 py-1.5 rounded-lg bg-gray-800/40 border border-gray-800"${
                details.note ? ` title="${escapeAttr(details.note)}"` : ''
            }>
                ${
                    picture
                        ? `<button type="button" data-image-view="${escapeAttr(picture)}" data-image-title="${escapeAttr(result.email)}" class="shrink-0">
                    <img src="${escapeAttr(picture)}" alt="" loading="lazy" referrerpolicy="no-referrer" class="w-6 h-6 rounded-md object-cover"></button>`
                        : ''
                }
                ${mailboxIcon(result.provider, result.email)}
                ${pivotText('email', result.email)}
                ${details.name ? `<span class="text-xs text-gray-300 truncate">${escapeHtml(details.name)}</span>` : ''}
                ${details.gaia_id ? pivotText('gaia_id', details.gaia_id, 'Gaia ID') : ''}
                ${
                    aliases.length
                        ? `<span class="text-xs text-gray-500 shrink-0" title="${escapeAttr(aliases.join(', '))}">+${aliases.length} alias${aliases.length === 1 ? '' : 'es'}</span>`
                        : ''
                }
            </div>`;
    },

    async openGmailPermission() {
        const status = await this.loadMailboxStatus();
        const waiting = (this.mailboxes?.results || []).find((r) => r.details && r.details.needs_permission);
        const email = waiting ? waiting.email : 'an address';
        const modal = document.createElement('div');
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal-content max-w-lg">
                <div class="modal-header">
                    <h2 class="text-lg font-bold text-white">Check Gmail with your Google session?</h2>
                    <button type="button" class="close-modal text-gray-400 hover:text-white" title="Close"><i class="fas fa-times"></i></button>
                </div>
                <div class="modal-body space-y-3 text-sm text-gray-300">
                    <p>To see whether <b class="text-white">${escapeHtml(email)}</b> is a Google account, the toolkit asks Google the way GHunt does: signed in with the Google session GHunt saved on this computer.</p>
                    <ul class="list-disc pl-5 space-y-1">
                        <li>Google sees these lookups on your account. Many of them in a short time can get the session limited or signed out.</li>
                        <li>Your cookies are only sent to Google, directly - never through proxies.</li>
                        <li>Only "does this account exist" is asked; nothing is sent to the address.</li>
                        <li>You can turn it off again below the email addresses.</li>
                    </ul>
                    ${
                        status.ghunt_session === false
                            ? '<p class="text-yellow-200">No GHunt session was found on this computer yet: log in with <code>ghunt login</code>, otherwise Gmail stays unchecked.</p>'
                            : ''
                    }
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn-secondary" data-cancel>Not now</button>
                    <button type="button" class="btn-primary" data-allow>Allow</button>
                </div>
            </div>`;
        const close = () => modal.remove();
        modal.addEventListener('click', (event) => {
            if (event.target === modal || event.target.closest('.close-modal, [data-cancel]')) close();
        });
        modal.querySelector('[data-allow]').addEventListener('click', async () => {
            close();
            await this.setGmailPermission(true);
        });
        document.body.appendChild(modal);
    },

    async setGmailPermission(allow) {
        try {
            const response = await fetch('/api/username/mailboxes/google-permission', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ allow }),
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            this.mailboxStatus = { ...(this.mailboxStatus || {}), gmail_permission: data.gmail_permission };
        } catch (error) {
            showTemporaryNotification("Couldn't save the Gmail setting", 'error');
            return;
        }
        if (!allow) {
            showTemporaryNotification('Gmail is no longer checked with your Google session', 'info');
            this.queueMailboxes();
            return;
        }
        // Allowed: check Gmail now, without running the whole search again
        if (!this.lastUsername || !this.mailboxes?.active) return this.queueMailboxes();
        try {
            const response = await fetch(
                `/api/username/mailboxes/check?username=${encodeURIComponent(this.lastUsername)}&provider=gmail`
            );
            const data = await response.json();
            (data.results || []).forEach((result) => this.addMailboxResult(result));
        } catch (error) {
            showTemporaryNotification("Couldn't check Gmail", 'error');
        }
    },
});
