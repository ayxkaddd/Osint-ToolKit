// Funstat page (templates/funstat.html)

// Balance badge: refreshed after every Funstat call (the API reports it in each response)
(function () {
    const nativeFetch = window.fetch.bind(window);
    async function refreshBalance() {
        try {
            const t = await nativeFetch('/funstat/bot/balance').then((r) => r.json());
            if (t.balance === null || t.balance === undefined) return;
            document.getElementById('apiBalance').textContent = `${Number(t.balance).toLocaleString(undefined, {
                maximumFractionDigits: 2,
            })} credits`;
            document.getElementById('apiLastCost').textContent = t.last_cost ? `· last request ${t.last_cost}` : '';
        } catch (e) {
            /* badge is informational */
        }
    }
    window.fetch = async (...args) => {
        const response = await nativeFetch(...args);
        const url = String((args[0] && args[0].url) || args[0]);
        if (url.includes('/funstat/') && !url.includes('/balance') && !url.includes('/media')) refreshBalance();
        return response;
    };
    refreshBalance();
})();

// Set current service for result loading
window.currentService = 'funstat';

// Re-open a saved Funstat lookup (from the module history panel), including
// the follow-up data that was fetched for it.
window.loadResultIntoView = function (data, record) {
    const method = record ? record.method_name : null;
    funstatSavedInvestigationId =
        (record && record.investigation_id) || new URLSearchParams(location.search).get('investigation');
    const children = (record && record.children) || [];
    const child = (name) => children.filter((c) => c.method_name === name).pop();

    if (method === 'lookup_user' && Array.isArray(data) && data.length) {
        switchTab('user');
        currentUserId = data[0].id;
        funstatUserResultId = record.result_id;
        const tme = child('tme_profile');
        displayUserBasicInfo(data[0], tme && tme.result);
        enableUserActions();
        const stats = child('stats') || child('stats_min');
        if (stats) displayUserStats(stats.result, stats.method_name === 'stats');
        const minimal = child('stats_min');
        if (minimal) showKnownCounts(minimal.result);
        const reputation = child('reputation');
        if (reputation) showReputation(reputation.result);
        const groups = child('groups');
        if (groups) displayUserGroups(groups.result);
        const all = child('all_messages');
        const page = child('messages');
        if (all) {
            window.allMessages = all.result.messages || [];
            window.messagesAnalysis = all.result.messages_analysis || null;
            if (window.messagesAnalysis) displayMessagesAnalysis(window.messagesAnalysis);
            displayAllMessagesWithFilters(window.allMessages);
        } else if (page) {
            displayUserMessages(page.result);
        }
        const history = child('names_and_usernames_history');
        if (history) renderUserHistoryModal(history.result);
        const people = child('common_groups_stat');
        if (people) displayCommonGroupsStat(people.result);
        children
            .filter((c) => c.method_name === 'common_groups')
            .forEach((c) => {
                const ids = ((c.parameters || {}).kwargs || {}).id || [];
                displaySharedGroups(c.result, ids.find((i) => String(i) !== String(currentUserId)) || '?');
            });
        const stickers = child('stickers');
        if (stickers) displayStickers(stickers.result);
    } else if (method === 'lookup_group') {
        switchTab('group');
        currentGroupId = (record.parameters.kwargs || {}).group_id;
        funstatGroupResultId = record.result_id;
        displayGroupInfo(data);
        document.getElementById('getMembersBtn').disabled = false;
        const members = child('group_members');
        if (members) displayGroupMembers(members.result);
    } else if (method === 'search_text') {
        switchTab('text');
        displayTextResults(data);
    } else if (method === 'username_usage') {
        switchTab('username');
        const username = ((record.parameters || {}).kwargs || {}).username;
        if (username) document.getElementById('usernameSearchInput').value = username;
        displayUsernameResults(data);
    } else {
        window.showSavedResultFallback(record);
    }
};

document.getElementById('userSearchInput').addEventListener('input', detectUserSearchType);

let currentUserId = null;
let currentGroupId = null;

// Saved-result ids of the current user / group lookup. Follow-up lookups send
// them as X-Parent-Result-ID so the investigation keeps one group per target.
let funstatUserResultId = null;
let funstatGroupResultId = null;
// A saved lookup belongs to its own investigation, which may not be the one being recorded:
// its follow-ups are saved there too
let funstatSavedInvestigationId = null;

function funstatFetch(url, parentId) {
    if (!parentId) return fetch(url);
    const headers = { 'X-Parent-Result-ID': parentId };
    if (funstatSavedInvestigationId) headers['X-Investigation-ID'] = funstatSavedInvestigationId;
    return fetch(url, { headers });
}

async function funstatJson(response) {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        // FastAPI validation errors carry a list; proxied API errors can be long
        const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join('; ') : data.detail;
        throw new Error(detail ? String(detail).slice(0, 300) : `Request failed (HTTP ${response.status})`);
    }
    return data;
}
let messagesPaginationState = {
    page: 1,
    pageSize: 20,
    totalPages: 1,
};

// Store all messages globally for filtering
window.allMessages = [];
window.currentUserGroups = [];
window.thumbnailCache = {};

function switchTab(tab) {
    document.querySelectorAll('.tab-content').forEach((el) => el.classList.add('hidden'));
    document.getElementById(`${tab}SearchTab`).classList.remove('hidden');
    document.querySelectorAll('.funstat-tab').forEach((btn) => btn.classList.toggle('active', btn.id === `${tab}Tab`));
}

function showLoading(text = 'Processing request...') {
    document.getElementById('loadingText').textContent = text;
    document.getElementById('loadingIndicator').classList.remove('hidden');
}

function hideLoading() {
    document.getElementById('loadingIndicator').classList.add('hidden');
}

// Media viewer: shows the thumbnail at once, then the original photo or video,
// downloaded by the server through the Telegram session.
let mediaViewToken = 0;

async function openMediaModal({ preview = '', chat, id }) {
    const token = ++mediaViewToken;
    const img = document.getElementById('mediaImage');
    const video = document.getElementById('mediaVideo');
    const status = document.getElementById('mediaStatus');
    const download = document.getElementById('mediaDownload');
    document.getElementById('mediaTelegramLink').href =
        `https://t.me/${encodeURIComponent(chat)}/${encodeURIComponent(id)}`;
    download.classList.add('hidden');
    video.pause();
    video.classList.add('hidden');
    video.removeAttribute('src');
    img.classList.remove('zoomed');
    img.classList.toggle('hidden', !preview);
    if (preview) img.src = preview;
    status.innerHTML = '<i class="fas fa-spinner fa-spin mr-2"></i>Loading the original…';
    document.getElementById('mediaModal').classList.remove('hidden');
    try {
        const response = await fetch(
            `/funstat/media/full?chat_identifier=${encodeURIComponent(chat)}&message_id=${encodeURIComponent(id)}`
        );
        const media = await funstatJson(response);
        if (token !== mediaViewToken) return;
        if (media.media_type === 'video') {
            img.classList.add('hidden');
            video.src = media.url;
            video.classList.remove('hidden');
        } else {
            await new Promise((resolve, reject) => {
                const full = new Image();
                full.onload = resolve;
                full.onerror = () => reject(new Error('The image could not be displayed'));
                full.src = media.url;
            });
            if (token !== mediaViewToken) return;
            img.src = media.url;
            img.classList.remove('hidden');
        }
        download.href = media.url;
        download.classList.remove('hidden');
        status.textContent = `Original · ${(media.file_size / 1024 / 1024).toFixed(media.file_size < 1048576 ? 2 : 1)} MB`;
    } catch (error) {
        if (token !== mediaViewToken) return;
        status.innerHTML = `<span class="text-amber-300"><i class="fas fa-exclamation-triangle mr-1"></i>${escapeHtml(error.message)}</span>${preview ? ' <span class="text-gray-500">- showing the thumbnail</span>' : ''}`;
    }
}

function closeMediaModal() {
    mediaViewToken++;
    const video = document.getElementById('mediaVideo');
    video.pause();
    video.removeAttribute('src');
    document.getElementById('mediaModal').classList.add('hidden');
}

// Media buttons/thumbnails anywhere on the page carry data-media-chat + data-media-id
document.addEventListener('click', (event) => {
    const el = event.target.closest('[data-media-chat]');
    if (el) {
        event.preventDefault();
        openMediaModal({ preview: el.dataset.mediaPreview || '', chat: el.dataset.mediaChat, id: el.dataset.mediaId });
        return;
    }
    const modal = document.getElementById('mediaModal');
    if (modal.classList.contains('hidden')) return;
    if (event.target.id === 'mediaImage') event.target.classList.toggle('zoomed');
    else if (event.target.id === 'mediaStage') closeMediaModal();
});

function closeContextModal() {
    document.getElementById('contextModal').classList.add('hidden');
}

// NEW: Toast notification function
// The shared notification (main.js); kept under this name for the page's many calls
function showToast(message, type = 'info') {
    showTemporaryNotification(message, type === 'success' || type === 'error' ? type : 'info');
}

// NEW: Copy to clipboard function
function copyToClipboard(text, sourceElement) {
    navigator.clipboard
        .writeText(text)
        .then(() => {
            const icon = sourceElement.querySelector('i');
            const originalClass = icon.className;

            icon.className = 'fas fa-check copy-success';

            setTimeout(() => {
                icon.className = originalClass;
            }, 2000);

            showToast('Copied to clipboard', 'success');
        })
        .catch(() => {
            showToast('Failed to copy', 'error');
        });
}

// NEW: Close History Modal
function closeHistoryModal() {
    const modal = document.getElementById('nameHistoryModal');
    modal.classList.add('hidden');
    modal.classList.remove('flex');
}

// NEW: Get username history
// Name history per user id, so reopening the modal doesn't refetch it
const nameHistoryCache = new Map();

async function getUsernameHistory() {
    if (!currentUserId) return;
    if (nameHistoryCache.has(currentUserId)) {
        renderUserHistoryModal(nameHistoryCache.get(currentUserId));
        return;
    }

    const btn = document.getElementById('getUsernameHistoryBtn');
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spinner"></span><span class="ml-2">Loading…</span>';

    try {
        const response = await funstatFetch(`/funstat/users/${currentUserId}/user_names_history`, funstatUserResultId);
        const data = await funstatJson(response);
        nameHistoryCache.set(currentUserId, data);
        renderUserHistoryModal(data);
        showToast('History loaded successfully', 'success');
    } catch (error) {
        console.error('Error fetching username history:', error);
        showToast(error.message || 'Failed to fetch history', 'error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
    }
}

// NEW: Render User History Modal
function renderUserHistoryModal(data) {
    const modal = document.getElementById('nameHistoryModal');
    const content = document.getElementById('historyModalContent');

    if (!data || data.length === 0) {
        content.innerHTML = `
            <div class="empty-state">
                <i class="fas fa-user-slash"></i>
                <p class="text-lg">No username or name history found.</p>
            </div>
        `;
        modal.classList.remove('hidden');
        modal.classList.add('flex');
        return;
    }

    // Sort by date (newest first)
    const sorted = [...data].sort((a, b) => new Date(b.date_time) - new Date(a.date_time));

    // Group by type
    const names = sorted.filter((entry) => entry.type === 'name');
    const usernames = sorted.filter((entry) => entry.type === 'username');

    function formatDate(dateStr) {
        const date = new Date(dateStr);
        const formatted = date.toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
        });

        const now = new Date();
        const diffMs = now - date;
        const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));

        let relative;
        if (diffDays === 0) relative = 'today';
        else if (diffDays === 1) relative = 'yesterday';
        else if (diffDays < 7) relative = `${diffDays} days ago`;
        else if (diffDays < 30) relative = `${Math.floor(diffDays / 7)} weeks ago`;
        else if (diffDays < 365) relative = `${Math.floor(diffDays / 30)} months ago`;
        else relative = `${Math.floor(diffDays / 365)} years ago`;

        return { formatted, relative };
    }

    function renderTimeline(entries, badgeClass, icon) {
        if (entries.length === 0) return '';

        return `
            <div class="timeline-container">
                ${entries
                    .map((entry, index) => {
                        const { formatted, relative } = formatDate(entry.date_time);
                        return `
                        <div class="timeline-entry" style="animation-delay: ${index * 0.1}s">
                            <div class="flex items-start justify-between gap-4">
                                <div class="flex-1">
                                    <div class="flex items-center gap-3 mb-2">
                                        <span class="text-xl font-bold text-white">${escapeHtml(entry.value)}</span>
                                        <span class="${badgeClass}">
                                            <i class="fas ${icon} mr-1"></i>${escapeHtml(entry.type)}
                                        </span>
                                    </div>
                                    <div class="flex items-center gap-2 text-sm text-gray-400">
                                        <i class="fas fa-calendar-alt"></i>
                                        <span>${formatted}</span>
                                        <span class="text-gray-600">•</span>
                                        <span>${relative}</span>
                                    </div>
                                </div>
                                <button
                                    data-click="copyValue" data-args="${clickArgs(entry.value)}"
                                    class="text-gray-500 hover:text-purple-400 transition-colors p-2"
                                    title="Copy to clipboard"
                                >
                                    <i class="fas fa-copy"></i>
                                </button>
                            </div>
                        </div>
                    `;
                    })
                    .join('')}
            </div>
        `;
    }

    content.innerHTML = `
        ${
            names.length > 0
                ? `
            <div class="mb-8">
                <h4 class="text-lg font-bold mb-4 flex items-center text-purple-300">
                    <i class="fas fa-user mr-2"></i>
                    Display Names (${names.length})
                </h4>
                ${renderTimeline(names, 'history-badge-name', 'fa-user')}
            </div>
        `
                : ''
        }

        ${
            usernames.length > 0
                ? `
            <div>
                <h4 class="text-lg font-bold mb-4 flex items-center text-blue-300">
                    <i class="fas fa-at mr-2"></i>
                    Usernames (${usernames.length})
                </h4>
                ${renderTimeline(usernames, 'history-badge-username', 'fa-at')}
            </div>
        `
                : ''
        }
    `;

    modal.classList.remove('hidden');
    modal.classList.add('flex');
}

// NEW: Add Enter key support for search input
document.addEventListener('DOMContentLoaded', function () {
    const searchInput = document.getElementById('userSearchInput');
    if (searchInput) {
        searchInput.addEventListener('keypress', function (e) {
            if (e.key === 'Enter') {
                searchUser();
            }
        });
    }

    const textSearchInput = document.getElementById('textSearchInput');
    if (textSearchInput) {
        textSearchInput.addEventListener('keypress', function (e) {
            if (e.key === 'Enter') {
                searchText();
            }
        });
    }

    const groupIdInput = document.getElementById('groupIdInput');
    if (groupIdInput) {
        groupIdInput.addEventListener('keypress', function (e) {
            if (e.key === 'Enter') {
                searchGroup();
            }
        });
    }

    // ESC key to close modals
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') {
            closeHistoryModal();
            closeContextModal();
            closeMediaModal();
        }
    });

    // Click outside modal to close
    document.getElementById('nameHistoryModal')?.addEventListener('click', function (e) {
        if (e.target.id === 'nameHistoryModal') {
            closeHistoryModal();
        }
    });
});

async function getMessageContext(chatUsername, messageId, contextSize = 5) {
    // Only allow username-based lookups, not group IDs
    if (!chatUsername || chatUsername.trim() === '') {
        showToast('Cannot fetch context: Username is not available for this chat', 'error');
        return;
    }

    // Clean the username (remove @ if present)
    const cleanUsername = chatUsername.replace('@', '').trim();

    if (!cleanUsername) {
        showToast('Cannot fetch context: Invalid username', 'error');
        return;
    }

    showLoading('Fetching conversation context…');

    try {
        const params = new URLSearchParams({
            chat_identifier: cleanUsername,
            message_id: messageId,
            context_size: contextSize,
            fetch_replies: true,
        });

        const response = await fetch(`/funstat/media/context/message?${params}`);

        if (!response.ok) {
            const errorData = await response.json().catch(() => ({}));
            throw new Error(errorData.detail || `Failed to fetch context (${response.status})`);
        }

        const context = await response.json();
        displayContextModal(context, cleanUsername);
    } catch (error) {
        console.error('Error fetching message context:', error);
        showToast(`Error: ${error.message}`, 'error');
    } finally {
        hideLoading();
    }
}

function displayContextModal(context, chatUsername) {
    const modal = document.getElementById('contextModal');
    const content = document.getElementById('contextModalContent');

    const formatContextMessage = (msg, type = 'normal') => {
        if (!msg) return '';

        const date = msg.date ? fmtDateTime(msg.date, true) : '';
        const senderName = msg.sender_name || msg.sender?.first_name || 'Unknown';
        const senderUsername = msg.sender_username || msg.sender?.username || '';
        const text = msg.text || msg.message || '';
        const hasMedia = msg.media_type || msg.media;
        const messageId = msg.message_id || msg.id;
        const messageLink = `https://t.me/${encodeURIComponent(chatUsername)}/${encodeURIComponent(messageId)}`;

        let typeClass = '';
        let typeLabel = '';
        if (type === 'target') {
            typeClass = 'target';
            typeLabel = '<span class="text-xs bg-purple-600 text-white px-2 py-0.5 rounded ml-2">Target</span>';
        } else if (type === 'reply') {
            typeClass = 'reply-chain';
            typeLabel = '<span class="text-xs bg-amber-600 text-white px-2 py-0.5 rounded ml-2">Reply chain</span>';
        }

        return `
            <div class="context-message ${typeClass} p-3 rounded-r-lg">
                <div class="flex justify-between items-start mb-1">
                    <div class="flex items-center gap-2">
                        <span class="font-medium text-purple-400">${escapeHtml(senderName)}</span>
                        ${senderUsername ? `<span class="text-gray-500 text-sm">@${escapeHtml(senderUsername)}</span>` : ''}
                        ${typeLabel}
                    </div>
                    <span class="text-xs text-gray-500">${date}</span>
                </div>
                ${text ? `<p class="text-white text-sm mb-2">${escapeHtml(text)}</p>` : ''}
                ${
                    hasMedia
                        ? `
                    <div class="flex items-center gap-2 mb-2">
                        <span class="text-xs bg-blue-900/50 text-blue-400 px-2 py-1 rounded">
                            <i class="fas fa-paperclip mr-1"></i>${escapeHtml(msg.media_type || 'Media')}
                        </span>
                        ${chatUsername && messageId ? viewMediaButton(chatUsername, messageId) : ''}
                    </div>
                `
                        : ''
                }
                <a href="${escapeAttr(messageLink)}" target="_blank" rel="noopener noreferrer" class="text-xs text-purple-400 hover:text-purple-300">
                    <i class="fas fa-external-link-alt mr-1"></i>Open in Telegram
                </a>
            </div>
        `;
    };

    let html = `
        <div class="mb-4 p-3 bg-gray-800/50 rounded-lg">
            <div class="flex items-center justify-between">
                <div>
                    <span class="text-gray-400 text-sm">Chat:</span>
                    <a href="https://t.me/${escapeAttr(chatUsername)}" target="_blank" class="ml-2 text-purple-400 hover:text-purple-300 font-medium">
                        @${escapeHtml(chatUsername)}
                    </a>
                </div>
                <div class="text-sm text-gray-500">
                    ${escapeHtml(context.total_messages || 0)} messages in context
                </div>
            </div>
        </div>
    `;

    // Reply chain section (if any)
    if (context.reply_chain && context.reply_chain.length > 0) {
        html += `<div class="context-section-header"><i class="fas fa-reply mr-1"></i> Reply chain (${escapeHtml(context.reply_chain.length)})</div>`;
        context.reply_chain.forEach((msg) => {
            html += formatContextMessage(msg, 'reply');
        });
    }

    // Previous messages
    if (context.previous_messages && context.previous_messages.length > 0) {
        html += `<div class="context-section-header"><i class="fas fa-arrow-up mr-1"></i> Previous messages (${escapeHtml(context.previous_messages.length)})</div>`;
        context.previous_messages.forEach((msg) => {
            html += formatContextMessage(msg);
        });
    }

    // Target message
    if (context.target_message) {
        html += `<div class="context-section-header"><i class="fas fa-bullseye mr-1"></i> Target message</div>`;
        html += formatContextMessage(context.target_message, 'target');
    }

    // Next messages
    if (context.next_messages && context.next_messages.length > 0) {
        html += `<div class="context-section-header"><i class="fas fa-arrow-down mr-1"></i> Following Messages (${escapeHtml(context.next_messages.length)})</div>`;
        context.next_messages.forEach((msg) => {
            html += formatContextMessage(msg);
        });
    }

    // No messages found
    if (
        !context.target_message &&
        (!context.previous_messages || context.previous_messages.length === 0) &&
        (!context.next_messages || context.next_messages.length === 0)
    ) {
        html += `
            <p class="text-gray-500 py-4">No messages around it.</p>
        `;
    }

    content.innerHTML = html;
    modal.classList.remove('hidden');
}

// Share links in the messages (a TikTok share link, a Discord invite, a Google Doc...): who
// shared them, read on the server (services/share_links.py) and shown as in the investigation.
// A saved lookup's links are read with it (/for-result, whatever the setting); unsaved, here.
async function processAndEnrichLinks(messages, containerId, response) {
    const text = messages.map((m) => m.text || m.message || '').join('\n');
    const lastCard = document.getElementById(containerId)?.querySelector('.result-card:last-child');
    if (!text.trim() || !lastCard) return;
    const post = (url, body) =>
        fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    try {
        const found = await (await post('/api/share-link/find', { text })).json();
        if (!found.links?.length) return;
        lastCard.querySelector('.share-links-section')?.remove();
        const section = document.createElement('div');
        section.className = 'share-links-section mt-6';
        section.innerHTML = `<div class="loading-line"><i class="fas fa-spinner fa-spin mr-2"></i>Reading ${found.links.length} share link${found.links.length === 1 ? '' : 's'} in the messages…</div>`;
        lastCard.appendChild(section);
        const resultId = response?.headers.get('X-Investigation-Result-ID');
        let results;
        if (resultId) {
            const headers = funstatSavedInvestigationId ? { 'X-Investigation-ID': funstatSavedInvestigationId } : {};
            const answer = await fetch(`/api/share-link/for-result/${encodeURIComponent(resultId)}`, { headers });
            results = (await answer.json()).results || [];
        } else {
            const answer = await post('/api/share-link/lookup', { links: found.links });
            results = answer.ok ? (await answer.json()).results || [] : [];
        }
        section.innerHTML = results.length
            ? `<h5 class="text-lg font-bold mb-4"><i class="fas fa-share-nodes text-purple-400 mr-2"></i>Share links (${results.length})</h5>${renderShareLink({ results })}`
            : '';
    } catch (error) {
        console.error('Error reading share links:', error);
        lastCard.querySelector('.share-links-section')?.remove();
    }
}

function buildTelegramLink(chatId, messageId, username = null) {
    if (username) {
        return `https://t.me/${encodeURIComponent(username)}/${encodeURIComponent(messageId)}`;
    }
    const absId = Math.abs(parseInt(chatId));
    if (String(absId).startsWith('100')) {
        return `https://t.me/c/${String(absId).slice(3)}/${encodeURIComponent(messageId)}`;
    }
    return `https://t.me/${absId}/${encodeURIComponent(messageId)}`;
}

function buildTelegramChatLink(chatId, username = null) {
    if (username) {
        return `https://t.me/${encodeURIComponent(username)}`;
    }
    const absId = Math.abs(parseInt(chatId));
    if (String(absId).startsWith('100')) {
        return `https://t.me/c/${String(absId).slice(3)}`;
    }
    return `https://t.me/${absId}`;
}

// NEW: Inline validation functions
function showInlineError(errorId, message) {
    const errorEl = document.getElementById(errorId);
    errorEl.querySelector('span').textContent = message;
    errorEl.classList.remove('hidden');
}

function hideInlineError(errorId) {
    document.getElementById(errorId).classList.add('hidden');
}

// What was typed or pivoted here decides the search: digits are a user ID, anything else a username
function cleanUserSearch(value) {
    return value
        .trim()
        .replace(/^(https?:\/\/)?(www\.)?(t|telegram)\.me\//i, '')
        .replace(/^@/, '')
        .replace(/\/.*$/, '');
}

function detectUserSearchType() {
    const value = cleanUserSearch(document.getElementById('userSearchInput').value);
    if (value) document.getElementById('userSearchType').value = /^\d+$/.test(value) ? 'id' : 'username';
}

async function searchUser() {
    hideInlineError('userSearchError');

    detectUserSearchType();
    const searchType = document.getElementById('userSearchType').value;
    const searchValue = cleanUserSearch(document.getElementById('userSearchInput').value);

    if (!searchValue) {
        showInlineError('userSearchError', 'Please enter a search value');
        return;
    }

    showLoading('Searching user…');

    try {
        let endpoint;
        let params;

        if (searchType === 'id') {
            endpoint = '/funstat/users/basic_info_by_id';
            params = `id=${encodeURIComponent(searchValue)}`;
        } else {
            endpoint = '/funstat/users/resolve_username';
            params = `name=${encodeURIComponent(searchValue)}`;
        }

        const response = await fetch(`${endpoint}?${params}`);
        const users = await funstatJson(response);

        if (users && users.length > 0) {
            currentUserId = users[0].id;
            funstatUserResultId = window.savedResultId(response);
            funstatSavedInvestigationId = null;
            displayUserBasicInfo(users[0]);
            enableUserActions();

            getUserStatsMin();
            loadReputation();
            showToast('User found successfully', 'success');
        } else {
            displayNoResults('userResults', 'User not found');
            showToast('User not found', 'error');
        }
    } catch (error) {
        console.error('Error searching user:', error);
        displayError('userResults', error.message);
        showToast(error.message || 'Error searching user', 'error');
    } finally {
        hideLoading();
    }
}

async function getUserStatsMin() {
    if (!currentUserId) return;

    try {
        const response = await funstatFetch(`/funstat/users/${currentUserId}/stats_min`, funstatUserResultId);
        const stats = await funstatJson(response);
        displayUserStats(stats);
        showKnownCounts(stats);
    } catch (error) {
        console.error('Error getting user stats:', error);
    }
}

async function getUserStats() {
    if (!currentUserId) return;

    const btn = document.getElementById('getStatsBtn');
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spinner"></span><span class="ml-2">Loading…</span>';

    try {
        const response = await funstatFetch(`/funstat/users/${currentUserId}/stats`, funstatUserResultId);
        const stats = await funstatJson(response);
        displayUserStats(stats, true);
        showToast('Stats loaded successfully', 'success');
    } catch (error) {
        console.error('Error getting user stats:', error);
        displayError('userResults', error.message);
        showToast(error.message || 'Error loading stats', 'error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
    }
}

async function getUserGroups() {
    if (!currentUserId) return;

    const btn = document.getElementById('getGroupsBtn');
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spinner"></span><span class="ml-2">Loading…</span>';

    try {
        const response = await funstatFetch(`/funstat/users/${currentUserId}/groups`, funstatUserResultId);
        const groups = await funstatJson(response);
        displayUserGroups(groups);
        showToast(`Found ${groups.length} groups`, 'success');
    } catch (error) {
        console.error('Error getting user groups:', error);
        displayError('userResults', error.message);
        showToast(error.message || 'Error loading groups', 'error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
    }
}

async function getUserMessages(page = 1) {
    if (!currentUserId) return;

    const btn = document.getElementById('getMessagesBtn');
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spinner"></span><span class="ml-2">Loading…</span>';

    try {
        const response = await funstatFetch(
            `/funstat/users/${currentUserId}/messages?page=${page}&pageSize=20`,
            funstatUserResultId
        );
        const data = await funstatJson(response);

        messagesPaginationState = {
            page: page,
            pageSize: 20,
            totalPages: data.paging?.total_pages || Math.ceil((data.paging?.total || 0) / 20) || 1,
        };

        displayUserMessages(data);

        // Automatically enrich links after messages are loaded
        await processAndEnrichLinks(data.messages || [], 'userResults', response);
        showToast(`Loaded ${data.messages?.length || 0} messages`, 'success');
    } catch (error) {
        console.error('Error getting user messages:', error);
        displayError('userResults', error.message);
        showToast(error.message || 'Error loading messages', 'error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
    }
}

async function getAllUserMessages() {
    if (!currentUserId) return;

    const btn = document.getElementById('getAllMessagesBtn');
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spinner"></span><span class="ml-2">Fetching…</span>';

    try {
        const response = await funstatFetch(`/funstat/users/${currentUserId}/messages/all`, funstatUserResultId);
        const data = await funstatJson(response);

        // Store all messages globally for filtering
        window.allMessages = data.messages || [];

        // Store the messages analysis data
        window.messagesAnalysis = data.messages_analysis || null;

        // Deduplicate groups by ID
        const groupMap = new Map();
        window.allMessages.forEach((msg) => {
            if (msg.group && msg.group.id) {
                groupMap.set(msg.group.id, msg.group);
            }
        });
        window.currentUserGroups = Array.from(groupMap.values());

        // Display the analysis section if available
        if (window.messagesAnalysis) {
            displayMessagesAnalysis(window.messagesAnalysis);
        }

        displayAllMessagesWithFilters(window.allMessages);

        // Automatically enrich links after messages are loaded
        await processAndEnrichLinks(window.allMessages, 'userResults', response);
        showToast(`Loaded all ${window.allMessages.length} messages`, 'success');
    } catch (error) {
        console.error('Error getting all messages:', error);
        displayError('userResults', error.message);
        showToast(error.message || 'Error loading all messages', 'error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
    }
}

async function searchGroup() {
    const groupId = document.getElementById('groupIdInput').value.trim();

    if (!groupId) {
        showToast('Please enter a group ID', 'error');
        return;
    }

    showLoading('Searching group…');

    try {
        const response = await fetch(`/funstat/groups/${encodeURIComponent(groupId)}`);
        const group = await funstatJson(response);

        currentGroupId = groupId;
        funstatGroupResultId = window.savedResultId(response);
        funstatSavedInvestigationId = null;
        displayGroupInfo(group);
        document.getElementById('getMembersBtn').disabled = false;
        showToast('Group found successfully', 'success');
    } catch (error) {
        console.error('Error searching group:', error);
        displayError('groupResults', error.message);
        showToast(error.message || 'Error searching group', 'error');
    } finally {
        hideLoading();
    }
}

async function getGroupMembers() {
    if (!currentGroupId) return;

    showLoading('Getting group members...');

    try {
        const response = await funstatFetch(`/funstat/groups/${currentGroupId}/members`, funstatGroupResultId);
        const members = await funstatJson(response);
        displayGroupMembers(members);
        showToast(`Found ${members.length} members`, 'success');
    } catch (error) {
        console.error('Error getting group members:', error);
        displayError('groupResults', error.message);
        showToast(error.message || 'Error loading members', 'error');
    } finally {
        hideLoading();
    }
}

async function searchText(page = 1) {
    const searchText = document.getElementById('textSearchInput').value.trim();

    if (!searchText) {
        showToast('Please enter text to search', 'error');
        return;
    }

    showLoading('Searching text…');

    try {
        const response = await fetch(
            `/funstat/search/text?input=${encodeURIComponent(searchText)}&page=${page}&pageSize=50`
        );
        const data = await funstatJson(response);
        displayTextResults(data);
        showToast(`Found ${data.total || data.results?.length || 0} results`, 'success');
    } catch (error) {
        console.error('Error searching text:', error);
        displayError('textResults', error.message);
        showToast(error.message || 'Error searching text', 'error');
    } finally {
        hideLoading();
    }
}

async function searchUsernameUsage() {
    const username = document.getElementById('usernameSearchInput').value.trim().replace('@', '');

    if (!username) {
        showToast('Please enter a username', 'error');
        return;
    }

    showLoading('Looking up username…');

    try {
        const response = await fetch(`/funstat/users/username_usage?username=${encodeURIComponent(username)}`);
        const data = await funstatJson(response);
        displayUsernameResults(data);
        showToast('Username lookup complete', 'success');
    } catch (error) {
        console.error('Error searching username:', error);
        displayError('usernameResults', error.message);
        showToast(error.message || 'Error looking up username', 'error');
    } finally {
        hideLoading();
    }
}

const USER_ACTIONS = [
    'getStatsBtn',
    'getGroupsBtn',
    'getMessagesBtn',
    'getAllMessagesBtn',
    'getUsernameHistoryBtn',
    'getCommonGroupsStatBtn',
    'getStickersBtn',
    'sharedWithInput',
    'getSharedGroupsBtn',
];

function enableUserActions() {
    USER_ACTIONS.forEach((id) => {
        document.getElementById(id).disabled = false;
    });
    document.querySelectorAll('[data-known]').forEach((el) => (el.textContent = ''));
}

// The free statistics say how much there is: shown on the paid buttons, and a button
// with nothing behind it is turned off instead of spending credits on an empty answer
function showKnownCounts(stats) {
    const known = (key, count, button, nothing) => {
        const el = document.querySelector(`[data-known="${key}"]`);
        if (el) el.textContent = count ? `· ${Number(count).toLocaleString()}` : '';
        const btn = document.getElementById(button);
        if (btn && !count) {
            btn.disabled = true;
            btn.title = nothing;
        }
    };
    known('groups', stats.total_groups, 'getGroupsBtn', 'Funstat knows no groups of this user');
    known('messages', stats.total_msg_count, 'getMessagesBtn', 'Funstat has no messages of this user');
    if (!stats.total_msg_count) {
        const all = document.getElementById('getAllMessagesBtn');
        all.disabled = true;
        all.title = 'Funstat has no messages of this user';
    }
    const changes = (stats.usernames_count || 0) + (stats.names_count || 0);
    const history = document.querySelector('[data-known="history"]');
    if (history) history.textContent = changes ? `· ${changes}` : '';
}

// Reputation (free): what Funstat says about the user, as it says it
async function loadReputation() {
    const box = document.getElementById('funstatReputation');
    if (!box || !currentUserId) return;
    try {
        const response = await funstatFetch(
            `/funstat/users/reputation?id=${encodeURIComponent(currentUserId)}`,
            funstatUserResultId
        );
        showReputation(await funstatJson(response));
    } catch (error) {
        box.textContent = '';
    }
}

function reputationFacts(data) {
    const body = data && typeof data === 'object' && 'data' in data ? data.data : data;
    if (body === null || body === undefined || body === '') return [];
    if (typeof body !== 'object') return [['Reputation', body]];
    return Object.entries(body)
        .filter(([key, value]) => key !== 'tech' && value !== null && value !== '' && typeof value !== 'object')
        .map(([key, value]) => [key.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/_/g, ' '), value]);
}

function showReputation(data) {
    const box = document.getElementById('funstatReputation');
    if (!box) return;
    const facts = reputationFacts(data);
    box.innerHTML = facts.length
        ? `<div class="flex flex-wrap gap-x-4 gap-y-1 mt-2 text-xs text-gray-400">${facts
              .map(([k, v]) => `<span><span class="text-gray-500">${escapeHtml(k)}:</span> ${escapeHtml(v)}</span>`)
              .join('')}</div>`
        : '';
}

// Paid follow-ups that show a card under the user
async function userFollowUp(buttonId, url, show, done) {
    if (!currentUserId) return;
    const btn = buttonId && document.getElementById(buttonId);
    const originalHtml = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="btn-spinner"></span><span class="ml-2">Loading…</span>';
    }
    try {
        const data = await funstatJson(await funstatFetch(url, funstatUserResultId));
        show(data);
        if (done) showToast(done(data), 'success');
    } catch (error) {
        showToast(error.message || 'The request failed', 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
        }
    }
}

function getCommonGroupsStat() {
    return userFollowUp(
        'getCommonGroupsStatBtn',
        `/funstat/users/${currentUserId}/common_groups_stat`,
        displayCommonGroupsStat,
        (people) => `${people.length} ${people.length === 1 ? 'person' : 'people'} in the same groups`
    );
}

function getUserStickers() {
    return userFollowUp('getStickersBtn', `/funstat/users/${currentUserId}/stickers`, displayStickers, (packs) =>
        packs.length ? `${packs.length} sticker pack${packs.length === 1 ? '' : 's'}` : 'No sticker packs'
    );
}

// Groups the current user and another one are both in (a field, or a row of "People in the same groups")
function getSharedGroups(event, otherId) {
    if (event && event.preventDefault) event.preventDefault();
    const input = document.getElementById('sharedWithInput');
    const other = String(otherId || input.value || '').trim();
    if (!/^\d{3,20}$/.test(other)) {
        showToast("Enter the other user's numeric Telegram ID", 'error');
        return;
    }
    if (String(other) === String(currentUserId)) {
        showToast('That is this user', 'error');
        return;
    }
    return userFollowUp(
        otherId ? null : 'getSharedGroupsBtn',
        `/funstat/groups/common_groups?id=${encodeURIComponent(currentUserId)}&id=${encodeURIComponent(other)}`,
        (groups) => displaySharedGroups(groups, other),
        (groups) => `${groups.length} shared group${groups.length === 1 ? '' : 's'}`
    );
}

function copyValue(text) {
    copyToClipboard(text, this);
}

registerActions({
    switchTab,
    searchUser,
    getUserStats,
    getUserGroups,
    getUserMessages,
    getAllUserMessages,
    getUsernameHistory,
    searchGroup,
    getGroupMembers,
    searchText,
    searchUsernameUsage,
    getMessageContext,
    copyValue,
    closeMediaModal,
    closeContextModal,
    closeHistoryModal,
    getCommonGroupsStat,
    getUserStickers,
    getSharedGroups,
    getSharedGroupsWith,
});

// Already looked up in this investigation (Funstat credits)
const recheckEarlierFunstat = watchEarlierLookups({
    input: document.getElementById('userSearchInput'),
    note: document.getElementById('earlierLookup'),
    type: (value) => (/^\d+$/.test(cleanUserSearch(value)) ? 'telegram_id' : 'telegram_username'),
    counts: (lookup) => lookup.service === 'funstat',
    page: '/funstat',
});
document.getElementById('userSearchType').addEventListener('change', () => recheckEarlierFunstat());
