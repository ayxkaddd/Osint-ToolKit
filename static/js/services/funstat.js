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

// Platform patterns for link detection
const PLATFORM_PATTERNS = [
    { pattern: /(vm\.tiktok\.com|vt\.tiktok\.com|tiktok\.com\/t)\/[A-Za-z0-9]+/, platform: 'tiktok' },
    { pattern: /chatgpt\.com\/share\/[a-f0-9-]+/, platform: 'chatgpt' },
    { pattern: /(discord\.com\/invite|discord\.gg)\/[a-zA-Z0-9]+/, platform: 'discord' },
    { pattern: /instagram\.com\/(reel|p)\/[A-Za-z0-9_-]+/, platform: 'instagram' },
    { pattern: /sharepoint\.com\/:[a-z]:\/g\/personal\/[^\/]+\//, platform: 'microsoft' },
    { pattern: /perplexity\.ai\/search\/[A-Za-z0-9._-]+/, platform: 'perplexity' },
    { pattern: /pin\.it\/[A-Za-z0-9]+/, platform: 'pinterest' },
    { pattern: /substack\.com\/@[^\/]+\/note\//, platform: 'substack' },
    { pattern: /suno\.com\/s\/[A-Za-z0-9]+/, platform: 'suno' },
    { pattern: /t\.me\/joinchat\/[A-Za-z0-9_-]+/, platform: 'telegram' },
];

// Store enriched links data
window.enrichedLinksData = [];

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

// Extract matching links from messages
function extractLinksFromMessages(messages) {
    const links = new Set();
    const urlRegex = /https?:\/\/[^\s<>"{}|\\^`\[\]]+/gi;

    messages.forEach((msg) => {
        const text = msg.text || msg.message || '';
        const matches = text.match(urlRegex) || [];

        matches.forEach((url) => {
            for (const { pattern, platform } of PLATFORM_PATTERNS) {
                if (pattern.test(url)) {
                    links.add(url);
                    break;
                }
            }
        });
    });

    return Array.from(links);
}

// Enrich links via API
async function enrichLinks(links) {
    if (!links || links.length === 0) return [];

    try {
        // Group the enrichment under the Funstat user it came from
        const headers = { 'Content-Type': 'application/json' };
        if (funstatUserResultId) headers['X-Parent-Result-ID'] = funstatUserResultId;
        if (funstatUserResultId && funstatSavedInvestigationId)
            headers['X-Investigation-ID'] = funstatSavedInvestigationId;
        const response = await fetch('/api/sharetrace/enrich_links', {
            method: 'POST',
            headers,
            body: JSON.stringify(links),
        });

        if (!response.ok) {
            throw new Error(`Failed to enrich links: ${response.status}`);
        }

        const data = await response.json();
        return data.results || [];
    } catch (error) {
        console.error('Error enriching links:', error);
        return [];
    }
}

// Format large numbers
// HTML: a count from a scraped profile may be any text
function formatNumber(num) {
    if (num >= 1000000) return (num / 1000000).toFixed(1) + 'M';
    if (num >= 1000) return (num / 1000).toFixed(1) + 'K';
    return escapeHtml(num?.toString() || '0');
}

// Display enriched links section
function displayEnrichedLinks(results) {
    window.enrichedLinksData = results;

    if (!results || results.length === 0) {
        return '';
    }

    // Group results by platform
    const groupedByPlatform = {};
    results.forEach((result) => {
        const platform = result.platform || 'unknown';
        if (!groupedByPlatform[platform]) {
            groupedByPlatform[platform] = [];
        }
        groupedByPlatform[platform].push(result);
    });

    let html = `
        <div class="link-enrichment-section">
            <h5 class="text-lg font-bold mb-4 flex items-center">
                <i class="fas fa-link text-purple-400 mr-2"></i>
                Enriched Links (${results.length})
            </h5>
            <div class="space-y-4">
    `;

    for (const [platform, platformResults] of Object.entries(groupedByPlatform)) {
        html += `
            <div class="mb-4">
                <div class="flex items-center gap-2 mb-3">
                    <span class="platform-badge platform-${escapeAttr(platform)}">
                        <i class="${escapeAttr(getPlatformIcon(platform))} mr-1"></i>${escapeHtml(platform)}
                    </span>
                    <span class="text-sm text-gray-500">(${platformResults.length} links)</span>
                </div>
                <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        `;

        platformResults.forEach((result) => {
            html += renderEnrichedCard(result);
        });

        html += `
                </div>
            </div>
        `;
    }

    html += `
            </div>
        </div>
    `;

    return html;
}

function getPlatformIcon(platform) {
    const icons = {
        tiktok: 'fab fa-tiktok',
        instagram: 'fab fa-instagram',
        discord: 'fab fa-discord',
        telegram: 'fab fa-telegram',
        pinterest: 'fab fa-pinterest',
        chatgpt: 'fas fa-robot',
        perplexity: 'fas fa-brain',
        microsoft: 'fab fa-microsoft',
        substack: 'fas fa-newspaper',
        suno: 'fas fa-music',
    };
    return icons[platform] || 'fas fa-link';
}

function renderEnrichedCard(result) {
    const data = result.data || {};
    const platform = result.platform || 'unknown';

    if (platform === 'tiktok') {
        return renderTikTokCard(data);
    } else if (platform === 'instagram') {
        return renderInstagramCard(data);
    } else if (platform === 'discord') {
        return renderDiscordCard(data);
    } else if (platform === 'telegram') {
        return renderTelegramCard(data);
    } else {
        return renderGenericCard(data, platform);
    }
}

function renderTikTokCard(data) {
    return `
        <div class="enriched-link-card rounded-lg p-4">
            <div class="flex items-start gap-4">
                ${
                    data.avatar_url
                        ? `
                    <img src="${escapeAttr(safeUrl(data.avatar_url))}" alt="${escapeAttr(data.username)}" data-image-view="" class="enriched-avatar" data-img-error="hideImage">
                `
                        : `
                    <div class="enriched-avatar bg-gray-800 flex items-center justify-center text-2xl">
                        <i class="fab fa-tiktok"></i>
                    </div>
                `
                }
                <div class="flex-1 min-w-0">
                    <div class="flex items-center gap-2 mb-1">
                        <h6 class="font-bold text-white truncate">${escapeHtml(data.nickname || data.username || 'Unknown')}</h6>
                        ${data.private_account ? '<i class="fas fa-lock text-gray-500 text-xs" title="Private account"></i>' : ''}
                    </div>
                    <span class="text-sm text-purple-400 hover:text-purple-300">${data.username ? pivotText('username', data.username, '@' + data.username) : '@unknown'}</span>
                        <a href="${escapeAttr(safeUrl(data.profile || '#'))}" target="_blank" rel="noopener noreferrer" class="text-sm text-purple-400 hover:text-purple-300 ml-1" title="Open profile"><i class="fas fa-external-link-alt text-[10px]"></i></a>
                    ${
                        data.country
                            ? `
                        <div class="flex items-center gap-1 mt-1 text-xs text-gray-500">
                            <i class="fas fa-map-marker-alt"></i>
                            <span>${escapeHtml(data.country)}</span>
                        </div>
                    `
                            : ''
                    }
                    ${
                        data.signature
                            ? `
                        <p class="text-sm text-gray-400 mt-2 line-clamp-2">${escapeHtml(data.signature)}</p>
                    `
                            : ''
                    }
                </div>
            </div>
            
            <div class="flex flex-wrap gap-2 mt-4">
                <div class="enriched-stat">
                    <span class="enriched-stat-value">${formatNumber(data.follower_count)}</span>
                    <span class="enriched-stat-label">Followers</span>
                </div>
                <div class="enriched-stat">
                    <span class="enriched-stat-value">${formatNumber(data.following_count)}</span>
                    <span class="enriched-stat-label">Following</span>
                </div>
                <div class="enriched-stat">
                    <span class="enriched-stat-value">${formatNumber(data.heart_count)}</span>
                    <span class="enriched-stat-label">Likes</span>
                </div>
                <div class="enriched-stat">
                    <span class="enriched-stat-value">${formatNumber(data.video_count)}</span>
                    <span class="enriched-stat-label">Videos</span>
                </div>
            </div>

            ${
                data.device || data.share_method || data.shared_at
                    ? `
                <div class="mt-4 pt-3 border-t border-gray-700/50 flex flex-wrap gap-3 text-xs text-gray-500">
                    ${data.device ? `<span><i class="fas fa-mobile-alt mr-1"></i>${escapeHtml(data.device)}</span>` : ''}
                    ${data.share_method ? `<span><i class="fas fa-share mr-1"></i>${escapeHtml(data.share_method)}</span>` : ''}
                    ${data.shared_at ? `<span><i class="fas fa-clock mr-1"></i>${fmtDateTime(data.shared_at, true)}</span>` : ''}
                </div>
            `
                    : ''
            }
            
            ${
                data.dm_available !== undefined
                    ? `
                <div class="mt-2 text-xs">
                    ${
                        data.dm_available
                            ? '<span class="text-green-400"><i class="fas fa-envelope mr-1"></i>DMs open</span>'
                            : '<span class="text-gray-500"><i class="fas fa-comment-slash mr-1"></i>DMs closed</span>'
                    }
                </div>
            `
                    : ''
            }
        </div>
    `;
}

function renderInstagramCard(data) {
    return `
        <div class="enriched-link-card rounded-lg p-4">
            <div class="flex items-start gap-4">
                ${
                    data.avatar_url || data.profile_pic_url
                        ? `
                    <img src="${escapeAttr(safeUrl(data.avatar_url || data.profile_pic_url))}" alt="${escapeAttr(data.username)}" data-image-view="" class="enriched-avatar" data-img-error="hideImage">
                `
                        : `
                    <div class="enriched-avatar bg-gray-800 flex items-center justify-center text-2xl">
                        <i class="fab fa-instagram"></i>
                    </div>
                `
                }
                <div class="flex-1 min-w-0">
                    <h6 class="font-bold text-white truncate">${data.full_name ? pivotText('name', data.full_name) : escapeHtml(data.username || 'Unknown')}</h6>
                    <span class="text-sm text-purple-400 hover:text-purple-300">${data.username ? pivotText('username', data.username, '@' + data.username) : '@unknown'}</span>
                        <a href="https://instagram.com/${escapeAttr(data.username)}" target="_blank" rel="noopener noreferrer" class="text-sm text-purple-400 hover:text-purple-300 ml-1" title="Open profile"><i class="fas fa-external-link-alt text-[10px]"></i></a>
                    ${
                        data.biography || data.bio
                            ? `
                        <p class="text-sm text-gray-400 mt-2 line-clamp-2">${escapeHtml(data.biography || data.bio)}</p>
                    `
                            : ''
                    }
                </div>
            </div>
            
            <div class="flex flex-wrap gap-2 mt-4">
                ${
                    data.follower_count !== undefined
                        ? `
                    <div class="enriched-stat">
                        <span class="enriched-stat-value">${formatNumber(data.follower_count)}</span>
                        <span class="enriched-stat-label">Followers</span>
                    </div>
                `
                        : ''
                }
                ${
                    data.following_count !== undefined
                        ? `
                    <div class="enriched-stat">
                        <span class="enriched-stat-value">${formatNumber(data.following_count)}</span>
                        <span class="enriched-stat-label">Following</span>
                    </div>
                `
                        : ''
                }
                ${
                    data.media_count !== undefined
                        ? `
                    <div class="enriched-stat">
                        <span class="enriched-stat-value">${formatNumber(data.media_count)}</span>
                        <span class="enriched-stat-label">Posts</span>
                    </div>
                `
                        : ''
                }
            </div>
        </div>
    `;
}

function renderDiscordCard(data) {
    return `
        <div class="enriched-link-card rounded-lg p-4">
            <div class="flex items-start gap-4">
                ${
                    data.icon_url || data.avatar_url
                        ? `
                    <img src="${escapeAttr(safeUrl(data.icon_url || data.avatar_url))}" alt="${escapeAttr(data.name)}" data-image-view="" class="enriched-avatar" data-img-error="hideImage">
                `
                        : `
                    <div class="enriched-avatar bg-[#5865f2] flex items-center justify-center text-2xl">
                        <i class="fab fa-discord"></i>
                    </div>
                `
                }
                <div class="flex-1 min-w-0">
                    <h6 class="font-bold text-white truncate">${escapeHtml(data.name || data.guild_name || 'Unknown server')}</h6>
                    ${
                        data.description
                            ? `
                        <p class="text-sm text-gray-400 mt-2 line-clamp-2">${escapeHtml(data.description)}</p>
                    `
                            : ''
                    }
                </div>
            </div>
            
            <div class="flex flex-wrap gap-2 mt-4">
                ${
                    data.member_count !== undefined
                        ? `
                    <div class="enriched-stat">
                        <span class="enriched-stat-value">${formatNumber(data.member_count)}</span>
                        <span class="enriched-stat-label">Members</span>
                    </div>
                `
                        : ''
                }
                ${
                    data.online_count !== undefined
                        ? `
                    <div class="enriched-stat">
                        <span class="enriched-stat-value">${formatNumber(data.online_count)}</span>
                        <span class="enriched-stat-label">Online</span>
                    </div>
                `
                        : ''
                }
            </div>
        </div>
    `;
}

function renderTelegramCard(data) {
    return `
        <div class="enriched-link-card rounded-lg p-4">
            <div class="flex items-start gap-4">
                ${
                    data.avatar_url || data.photo_url
                        ? `
                    <img src="${escapeAttr(safeUrl(data.avatar_url || data.photo_url))}" alt="${escapeAttr(data.title)}" data-image-view="" class="enriched-avatar" data-img-error="hideImage">
                `
                        : `
                    <div class="enriched-avatar bg-[#0088cc] flex items-center justify-center text-2xl">
                        <i class="fab fa-telegram"></i>
                    </div>
                `
                }
                <div class="flex-1 min-w-0">
                    <h6 class="font-bold text-white truncate">${escapeHtml(data.title || data.name || 'Unknown')}</h6>
                    ${
                        data.username
                            ? `
                        <span class="text-sm text-purple-400 hover:text-purple-300">${pivotText('telegram_username', data.username, '@' + data.username)}</span>
                            <a href="https://t.me/${escapeAttr(data.username)}" target="_blank" rel="noopener noreferrer" class="text-sm text-purple-400 hover:text-purple-300 ml-1" title="Open profile"><i class="fas fa-external-link-alt text-[10px]"></i></a>
                    `
                            : ''
                    }
                    ${
                        data.description || data.about
                            ? `
                        <p class="text-sm text-gray-400 mt-2 line-clamp-2">${escapeHtml(data.description || data.about)}</p>
                    `
                            : ''
                    }
                </div>
            </div>
            
            <div class="flex flex-wrap gap-2 mt-4">
                ${
                    data.member_count !== undefined
                        ? `
                    <div class="enriched-stat">
                        <span class="enriched-stat-value">${formatNumber(data.member_count)}</span>
                        <span class="enriched-stat-label">Members</span>
                    </div>
                `
                        : ''
                }
            </div>
        </div>
    `;
}

function renderGenericCard(data, platform) {
    const title = data.title || data.name || data.username || 'Unknown';
    const description = data.description || data.bio || data.about || data.signature || '';
    const url = data.url || data.profile || data.link || '#';

    return `
        <div class="enriched-link-card rounded-lg p-4">
            <div class="flex items-start gap-4">
                ${
                    data.avatar_url || data.icon_url || data.image_url
                        ? `
                    <img src="${escapeAttr(safeUrl(data.avatar_url || data.icon_url || data.image_url))}" alt="${escapeAttr(title)}" data-image-view="" class="enriched-avatar" data-img-error="hideImage">
                `
                        : `
                    <div class="enriched-avatar bg-gray-700 flex items-center justify-center text-2xl">
                        <i class="${getPlatformIcon(platform)}"></i>
                    </div>
                `
                }
                <div class="flex-1 min-w-0">
                    <h6 class="font-bold text-white truncate">${escapeHtml(title)}</h6>
                    ${
                        url !== '#'
                            ? `
                        <a href="${escapeAttr(safeUrl(url))}" target="_blank" class="text-sm text-purple-400 hover:text-purple-300 truncate block">
                            <i class="fas fa-external-link-alt mr-1"></i>View
                        </a>
                    `
                            : ''
                    }
                    ${
                        description
                            ? `
                        <p class="text-sm text-gray-400 mt-2 line-clamp-2">${escapeHtml(description)}</p>
                    `
                            : ''
                    }
                </div>
            </div>
        </div>
    `;
}

// Show enrichment loading state
function showEnrichmentLoading(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    const loadingDiv = document.createElement('div');
    loadingDiv.id = 'enrichmentLoadingIndicator';
    loadingDiv.className = 'link-enrichment-section';
    loadingDiv.innerHTML = `
        <div class="enrichment-loading">
            <div class="spinner"></div>
            <span>Analyzing and enriching links...</span>
        </div>
    `;

    const lastCard = container.querySelector('.result-card:last-child');
    if (lastCard) {
        lastCard.appendChild(loadingDiv);
    }
}

// Remove enrichment loading state
function hideEnrichmentLoading() {
    const loadingIndicator = document.getElementById('enrichmentLoadingIndicator');
    if (loadingIndicator) {
        loadingIndicator.remove();
    }
}

// Process messages and enrich links automatically
async function processAndEnrichLinks(messages, containerId) {
    const links = extractLinksFromMessages(messages);

    if (links.length === 0) {
        return;
    }

    showEnrichmentLoading(containerId);

    try {
        const results = await enrichLinks(links);
        hideEnrichmentLoading();

        if (results && results.length > 0) {
            const enrichedHtml = displayEnrichedLinks(results);
            const container = document.getElementById(containerId);
            const lastCard = container?.querySelector('.result-card:last-child');

            if (lastCard && enrichedHtml) {
                lastCard.insertAdjacentHTML('beforeend', enrichedHtml);
            }
        }
    } catch (error) {
        console.error('Error processing links:', error);
        hideEnrichmentLoading();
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
        await processAndEnrichLinks(data.messages || [], 'userResults');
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
        await processAndEnrichLinks(window.allMessages, 'userResults');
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

function displayCommonGroupsStat(people) {
    const rows = (people || [])
        .map(
            (u) => `
        <div class="flex items-center justify-between gap-3 py-2 border-t border-gray-800 first:border-t-0">
            <div class="min-w-0">
                <div class="text-white">${telegramName(u) || '<span class="text-gray-500">No name</span>'}${u.is_user_active ? '' : ' <span class="tag">inactive</span>'}</div>
                <div class="text-xs text-gray-400 flex flex-wrap gap-x-3">
                    <span>ID ${pivotText('telegram_id', u.user_id)}</span>
                    ${u.username ? pivotText('telegram_username', u.username, '@' + u.username) : ''}
                </div>
            </div>
            <div class="flex items-center gap-3 shrink-0">
                <span class="text-sm text-gray-300 tabular-nums">${escapeHtml(u.common_groups)} shared</span>
                <button type="button" class="btn-ghost text-xs" data-click="getSharedGroupsWith" data-args="${clickArgs(u.user_id)}" title="Which groups: 0.5 credits">Which groups</button>
            </div>
        </div>`
        )
        .join('');
    appendResultCard(
        'userResults',
        `<div class="result-card border border-gray-800 rounded-lg p-6 mt-6" data-funstat-card="common_groups_stat">
            <h4 class="text-lg font-semibold mb-1 flex items-center gap-2"><i class="fas fa-user-group text-purple-400"></i>People in the same groups (${(people || []).length})</h4>
            <p class="text-xs text-gray-500 mb-3">Most shared groups first. Many shared groups can mean the same circle, or a second account of the same person.</p>
            ${rows ? `<div class="max-h-[28rem] overflow-y-auto custom-scrollbar pr-1">${rows}</div>` : '<p class="text-gray-400 text-sm">Nobody found.</p>'}
        </div>`
    );
}

function getSharedGroupsWith(otherId) {
    return getSharedGroups(null, otherId);
}

function displaySharedGroups(groups, other) {
    const rows = (groups || [])
        .map(
            (g) => `
        <div class="flex items-center justify-between gap-3 py-2 border-t border-gray-800 first:border-t-0">
            <div class="min-w-0">
                <div class="text-white">${escapeHtml(g.title)} ${g.is_channel ? '<span class="tag">channel</span>' : ''}</div>
                <div class="text-xs text-gray-400 flex flex-wrap gap-x-3">
                    <span>ID ${escapeHtml(g.id)}</span>
                    ${g.username ? `${pivotText('telegram_username', g.username, '@' + g.username)} <a href="https://t.me/${escapeAttr(g.username)}" target="_blank" rel="noopener noreferrer" class="text-purple-300" title="Open in Telegram"><i class="fas fa-external-link-alt text-[10px]"></i></a>` : ''}
                </div>
            </div>
        </div>`
        )
        .join('');
    appendResultCard(
        'userResults',
        `<div class="result-card border border-gray-800 rounded-lg p-6 mt-6">
            <h4 class="text-lg font-semibold mb-3 flex items-center gap-2"><i class="fas fa-users text-purple-400"></i>Groups shared with ${pivotText('telegram_id', other)} (${(groups || []).length})</h4>
            ${rows || '<p class="text-gray-400 text-sm">No shared groups known.</p>'}
        </div>`
    );
}

function displayStickers(packs) {
    const rows = (packs || [])
        .map(
            (p) => `
        <div class="flex items-center justify-between gap-3 py-2 border-t border-gray-800 first:border-t-0">
            <div class="min-w-0">
                <div class="text-white">${escapeHtml(p.title || p.short_name || 'Untitled pack')}</div>
                <div class="text-xs text-gray-400 flex flex-wrap gap-x-3">
                    ${p.short_name ? `<a href="https://t.me/addstickers/${encodeURIComponent(p.short_name)}" target="_blank" rel="noopener noreferrer" class="text-purple-300 hover:text-purple-200">t.me/addstickers/${escapeHtml(p.short_name)}</a>` : ''}
                    ${p.stickers_count ? `<span>${escapeHtml(p.stickers_count)} stickers</span>` : ''}
                    ${p.min_seen ? `<span>seen ${escapeHtml(fmtDate(p.min_seen))} – ${escapeHtml(fmtDate(p.last_seen))}</span>` : ''}
                </div>
            </div>
        </div>`
        )
        .join('');
    appendResultCard(
        'userResults',
        `<div class="result-card border border-gray-800 rounded-lg p-6 mt-6">
            <h4 class="text-lg font-semibold mb-1 flex items-center gap-2"><i class="fas fa-note-sticky text-purple-400"></i>Sticker packs made (${(packs || []).length})</h4>
            <p class="text-xs text-gray-500 mb-3">A pack's name often carries the maker's nickname or another account.</p>
            ${rows || '<p class="text-gray-400 text-sm">No sticker packs made by this user.</p>'}
        </div>`
    );
}

function displayUserBasicInfo(user, savedTmeProfile = null) {
    const html = `
        <div class="result-card border border-gray-800 rounded-lg p-6 card-hover fade-in">
            <div class="flex items-start justify-between mb-4">
                <div class="flex items-center space-x-4">
                    <div id="tmeAvatar" class="bg-gray-800 text-gray-400 rounded-full w-16 h-16 shrink-0 overflow-hidden flex items-center justify-center text-2xl">
                        <i class="fas ${user.is_bot ? 'fa-robot' : 'fa-user'}"></i>
                    </div>
                    <div>
                        <h3 class="text-2xl font-bold text-white">
                            ${telegramName(user)}
                        </h3>
                        ${user.username ? `<p class="text-purple-400">${pivotText('telegram_username', user.username, '@' + user.username)}</p>` : ''}
                        <div id="tmeProfile" class="text-sm"></div>
                        <div id="funstatReputation"></div>
                        <div class="flex items-center gap-2 mt-1">
                            <p class="text-gray-500 text-sm">ID: ${pivotText('telegram_id', user.id)}</p>
                            <button type="button" data-click="copyValue" data-args="${clickArgs(user.id)}" class="text-gray-500 hover:text-purple-400 transition-colors text-sm" title="Copy ID">
                                <i class="fas fa-copy"></i>
                            </button>
                        </div>
                    </div>
                </div>
                <div class="flex flex-col gap-2">
                    ${user.is_active ? '<span class="stat-badge px-3 py-1 rounded text-xs text-green-400">Active</span>' : '<span class="stat-badge px-3 py-1 rounded text-xs text-red-400">Inactive</span>'}
                    ${user.has_premium ? '<span class="stat-badge px-3 py-1 rounded text-xs text-yellow-400">Premium</span>' : ''}
                    ${user.is_bot ? '<span class="stat-badge px-3 py-1 rounded text-xs text-blue-400">Bot</span>' : ''}
                </div>
            </div>
        </div>
    `;

    document.getElementById('userResults').innerHTML = html;
    if (savedTmeProfile) showTmeProfile(savedTmeProfile);
    else if (user.username) loadTmeProfile(user.username);
}

// Public profile from t.me/<username>: current avatar, display name and bio
async function loadTmeProfile(username) {
    const box = document.getElementById('tmeProfile');
    box.innerHTML = '<span class="text-gray-500"><i class="fas fa-spinner fa-spin mr-1"></i>t.me profile…</span>';
    try {
        const response = await funstatFetch(
            `/funstat/users/tme_profile?username=${encodeURIComponent(username)}`,
            funstatUserResultId
        );
        const profile = await funstatJson(response);
        if (!document.body.contains(box)) return; // another user was searched meanwhile
        showTmeProfile(profile);
    } catch (error) {
        if (document.body.contains(box))
            box.innerHTML = `<span class="text-gray-500">t.me profile unavailable: ${escapeHtml(error.message)}</span>`;
    }
}

function showTmeProfile(profile) {
    const box = document.getElementById('tmeProfile');
    if (!profile.exists) {
        box.innerHTML = '<span class="text-gray-500">t.me: no public profile for this username</span>';
        return;
    }
    if (profile.avatar_url) {
        document.getElementById('tmeAvatar').innerHTML = `<img src="${escapeAttr(profile.avatar_url)}" alt="Avatar"
            class="w-full h-full object-cover" title="Preview the avatar"
            data-image-view="" data-image-title="Telegram avatar">`;
    }
    box.innerHTML = `
        <div class="text-gray-300 mt-1"><span class="text-gray-500">t.me name:</span> ${escapeHtml(profile.name || '')}</div>
        ${profile.bio ? `<div class="text-gray-300 whitespace-pre-wrap break-words max-w-xl"><span class="text-gray-500">Bio:</span> ${escapeHtml(profile.bio)}</div>` : ''}`;
}

// What the user put on their profile (full statistics): about, birthday, own channel
function profileFactsHtml(stats) {
    const birthday = [stats.birth_day, stats.birth_month, stats.birth_year].some(Boolean)
        ? [stats.birth_day, stats.birth_month, stats.birth_year].map((v) => v || '?').join('.')
        : '';
    const facts = [
        ['About', stats.about],
        ['Birthday (day.month.year)', birthday],
        ['Personal channel ID', stats.personal_channel_id],
        ['Gifts', stats.gift_count],
    ].filter(([, v]) => v !== null && v !== undefined && v !== '');
    if (!facts.length) return '';
    return `<div class="mt-6 grid grid-cols-1 md:grid-cols-2 gap-3 text-sm">${facts
        .map(
            ([k, v]) =>
                `<div class="min-w-0"><div class="text-xs text-gray-500">${escapeHtml(k)}</div><div class="text-gray-200 whitespace-pre-wrap break-words">${k === 'About' ? pivotInText(String(v)) : escapeHtml(v)}</div></div>`
        )
        .join('')}</div>`;
}

function displayUserStats(stats, full = false) {
    const existingCard = document.querySelector('#userResults .result-card');

    const statsHtml = `
        <div class="result-card border border-gray-800 rounded-lg p-6 mt-6 fade-in">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-chart-bar text-purple-400 mr-2"></i>
                ${full ? 'Full statistics' : 'Basic statistics'}
            </h4>

            <div class="grid grid-cols-2 md:grid-cols-4 gap-4">
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-purple-400">${escapeHtml(stats.total_msg_count || 0)}</div>
                    <div class="text-xs text-gray-400 mt-1">Total messages</div>
                </div>
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-blue-400">${escapeHtml(stats.total_groups || 0)}</div>
                    <div class="text-xs text-gray-400 mt-1">Total groups</div>
                </div>
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-green-400">${escapeHtml(stats.adm_in_groups || 0)}</div>
                    <div class="text-xs text-gray-400 mt-1">Admin groups</div>
                </div>
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-yellow-400">${escapeHtml(stats.usernames_count || 0)}</div>
                    <div class="text-xs text-gray-400 mt-1">Usernames used</div>
                </div>
            </div>

            ${full ? profileFactsHtml(stats) : ''}

            ${
                full && stats.favorite_chat
                    ? `
                <div class="mt-6 p-4 bg-gray-800/50 rounded-lg">
                    <p class="text-sm text-gray-400 mb-2">Favorite chat:</p>
                    <p class="text-white font-medium">${escapeHtml(stats.favorite_chat.title)}</p>
                </div>
            `
                    : ''
            }

            ${
                stats.first_msg_date
                    ? `
                <div class="mt-4 grid grid-cols-2 gap-4">
                    <div class="text-sm">
                        <span class="text-gray-400">First message:</span>
                        <span class="ml-2 text-white">${fmtDate(stats.first_msg_date)}</span>
                    </div>
                    <div class="text-sm">
                        <span class="text-gray-400">Last message:</span>
                        <span class="ml-2 text-white">${fmtDate(stats.last_msg_date)}</span>
                    </div>
                </div>
            `
                    : ''
            }
        </div>
    `;

    if (existingCard) {
        existingCard.insertAdjacentHTML('afterend', statsHtml);
    } else {
        document.getElementById('userResults').innerHTML = statsHtml;
    }
}

function displayUserGroups(groups) {
    const html = `
        <div class="result-card border border-gray-800 rounded-lg p-6 mt-6 fade-in">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-users text-purple-400 mr-2"></i>
                Groups (${groups.length})
            </h4>

            <div class="space-y-3 max-h-96 overflow-y-auto custom-scrollbar">
                ${groups
                    .map(
                        (g) => `
                    <div class="bg-gray-800/50 p-4 rounded-lg hover:bg-gray-800 transition">
                        <div class="flex justify-between items-start">
                            <div class="flex-1">
                                <p class="font-semibold text-white">${escapeHtml(g.chat.title)}</p>
                                ${
                                    g.chat.username
                                        ? `
                                    <span class="text-sm text-purple-400 hover:text-purple-300">${pivotText('telegram_username', g.chat.username, '@' + g.chat.username)}</span>
                                        <a href="https://t.me/${escapeAttr(g.chat.username)}" target="_blank" rel="noopener noreferrer" class="text-sm text-purple-400 hover:text-purple-300 ml-1" title="Open profile"><i class="fas fa-external-link-alt text-[10px]"></i></a>
                                `
                                        : ''
                                }
                                <p class="text-xs text-gray-500">ID: ${escapeHtml(g.chat.id)}</p>
                                <div class="flex items-center gap-4 mt-2 text-xs text-gray-400">
                                    <span><i class="fas fa-comments mr-1"></i>${escapeHtml(g.messages_count || 0)} messages</span>
                                    ${g.is_admin ? '<span class="text-green-400"><i class="fas fa-crown mr-1"></i>Admin</span>' : ''}
                                    ${g.is_left ? '<span class="text-red-400"><i class="fas fa-door-open mr-1"></i>Left</span>' : ''}
                                </div>
                            </div>
                        </div>
                    </div>
                `
                    )
                    .join('')}
            </div>
        </div>
    `;

    appendResultCard('userResults', html);
}

function displayUserMessages(data) {
    const messages = data.messages || [];
    const paging = data.paging || {};
    const totalPages = paging.total_pages || Math.ceil((paging.total || 0) / (paging.page_size || 20)) || 1;

    const html = `
        <div id="pagedMessagesCard" class="result-card border border-gray-800 rounded-lg p-6 mt-6">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-comments text-purple-400 mr-2"></i>
                Messages (${paging.total || messages.length})
            </h4>

            <div class="space-y-3 max-h-96 overflow-y-auto custom-scrollbar">
                ${messages.map(messageRowHtml).join('') || '<p class="text-gray-500">No messages</p>'}
            </div>

            ${
                totalPages > 1
                    ? `
                <div class="mt-4 flex justify-center items-center gap-2">
                    <button type="button" data-click="getUserMessages" data-args="${clickArgs(Math.max(1, messagesPaginationState.page - 1))}"
                            class="pagination-btn" ${messagesPaginationState.page === 1 ? 'disabled' : ''}>
                        <i class="fas fa-chevron-left mr-1"></i>Previous
                    </button>
                    <span class="text-sm text-gray-400">
                        Page <span class="font-bold">${messagesPaginationState.page}</span> of <span class="font-bold">${totalPages}</span>
                    </span>
                    <button type="button" data-click="getUserMessages" data-args="${clickArgs(Math.min(totalPages, messagesPaginationState.page + 1))}"
                            class="pagination-btn" ${messagesPaginationState.page === totalPages ? 'disabled' : ''}>
                        Next<i class="fas fa-chevron-right ml-1"></i>
                    </button>
                </div>
            `
                    : ''
            }
        </div>
    `;

    document.getElementById('pagedMessagesCard')?.remove();
    appendResultCard('userResults', html);
    const card = document.getElementById('pagedMessagesCard');
    card.addEventListener('click', (event) => {
        const contextBtn = event.target.closest('[data-context-chat]');
        if (contextBtn) getMessageContext(contextBtn.dataset.contextChat, Number(contextBtn.dataset.contextId));
    });
    card.querySelectorAll('[data-thumb-chat][data-thumb-id]').forEach(queueThumbnail);
}

// ==================== ALL MESSAGES LIST ====================
// A user can have thousands of messages. Rendering them as one HTML string
// froze the page, so: filter on the data, render rows in chunks as the list
// scrolls, and fetch media thumbnails only for rows that become visible.
const MESSAGE_CHUNK = 60;
const messageList = { all: [], filtered: [], rendered: 0, query: '', listObserver: null, thumbObserver: null };
const messageSearchText = new WeakMap();
const messageDateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'short', timeStyle: 'short' });
const thumbQueue = new Map(); // chat username -> Set(message ids)
let thumbFlushTimer = null;

function formatMessageDate(value) {
    const date = new Date(value);
    return isNaN(date) ? '' : messageDateFormat.format(date);
}

function thumbKey(chat, messageId) {
    return `${chat}:${messageId}`;
}

function highlightText(text, query) {
    if (!query) return escapeHtml(text);
    const re = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
    let out = '',
        last = 0,
        match;
    while ((match = re.exec(text))) {
        out +=
            escapeHtml(text.slice(last, match.index)) +
            `<mark class="bg-yellow-600/40 text-yellow-100 rounded px-0.5">${escapeHtml(match[0])}</mark>`;
        last = match.index + match[0].length;
        if (!match[0].length) re.lastIndex++;
    }
    return out + escapeHtml(text.slice(last));
}

// Emails, phones, @usernames and t.me links inside a message, as pivot chips
// (built on first use, after main.js has defined TEXT_IDENTIFIER_RE)
let messageIdentifierRe = null;

function messageTextHtml(text, query = '') {
    messageIdentifierRe ||= new RegExp(
        `${TEXT_IDENTIFIER_RE.source}|(?<![\\w@.])@[A-Za-z]\\w{3,31}\\b|(?<![\\w.])(?:https?:\\/\\/)?t\\.me\\/(?!joinchat\\b|addstickers\\b|share\\b|proxy\\b)[A-Za-z]\\w{3,31}\\b`,
        'gi'
    );
    const source = String(text ?? '');
    let out = '';
    let last = 0;
    for (const match of source.matchAll(messageIdentifierRe)) {
        const found = match[0];
        out += highlightText(source.slice(last, match.index), query);
        const handle = found.match(/^@(.+)$|t\.me\/(.+)$/i);
        if (handle) out += pivotText('telegram_username', handle[1] || handle[2], found);
        else
            out += found.includes('@')
                ? pivotText('email', found)
                : pivotText('phone', found.replace(/[\s().-]/g, ''), found);
        last = match.index + found.length;
    }
    return out + highlightText(source.slice(last), query);
}

function thumbnailImg(url, chat, id) {
    return `<img src="${escapeAttr(url)}" alt="Media preview" loading="lazy" class="media-thumbnail cursor-pointer" title="Open the original"
        data-media-preview="${escapeAttr(url)}" data-media-chat="${escapeAttr(chat)}" data-media-id="${escapeAttr(id)}">`;
}

function viewMediaButton(chat, id) {
    return `<button type="button" class="text-xs text-blue-400 hover:text-blue-300 ml-auto" data-media-chat="${escapeAttr(chat)}" data-media-id="${escapeAttr(id)}"><i class="fas fa-expand mr-1"></i>View</button>`;
}

function messageRowHtml(msg) {
    const group = msg.group || {};
    const hasMedia = msg.media_code !== null && msg.media_code !== undefined;
    const messageLink = buildTelegramLink(group.id, msg.message_id, group.username);
    const chatLink = buildTelegramChatLink(group.id, group.username);

    let media = '';
    if (hasMedia) {
        const cached = group.username && window.thumbnailCache[thumbKey(group.username, msg.message_id)];
        const label = `<i class="fas fa-image text-blue-400"></i><span class="text-sm text-gray-400">${escapeHtml(msg.media_name || 'Media')}</span>`;
        if (cached) {
            media = `<div class="mb-3">${thumbnailImg(cached, group.username, msg.message_id)}</div>`;
        } else if (group.username) {
            media = `<div class="mb-3"><div class="bg-gray-900/50 p-3 rounded-lg flex items-center gap-2" data-thumb-chat="${escapeAttr(group.username)}" data-thumb-id="${escapeAttr(msg.message_id)}">${label}</div></div>`;
        } else {
            media = `<div class="mb-3"><div class="bg-gray-900/50 p-3 rounded-lg flex items-center gap-2">${label}</div></div>`;
        }
    }

    return `
        <div class="bg-gray-800/50 p-4 rounded-lg hover:bg-gray-800">
            <div class="flex justify-between items-start gap-3 mb-2">
                <div class="min-w-0">
                    <a href="${escapeAttr(chatLink)}" target="_blank" rel="noopener noreferrer" class="text-sm font-medium text-purple-400 hover:text-purple-300 break-words">${escapeHtml(group.title || 'Unknown chat')}</a>
                    <p class="text-xs text-gray-500">ID: ${escapeHtml(group.id)}${group.username ? ` · ${pivotText('telegram_username', group.username, '@' + group.username)}` : ''}</p>
                </div>
                <span class="text-xs text-gray-500 shrink-0">${escapeHtml(formatMessageDate(msg.date))}</span>
            </div>
            ${media}
            ${msg.text ? `<p class="text-white mb-2 whitespace-pre-wrap break-words">${messageTextHtml(msg.text, messageList.query)}</p>` : ''}
            <div class="flex items-center gap-3">
                <a href="${escapeAttr(messageLink)}" target="_blank" rel="noopener noreferrer" class="text-xs text-purple-400 hover:text-purple-300">
                    <i class="fas fa-external-link-alt mr-1"></i>Open in Telegram
                </a>
                ${
                    group.username
                        ? `
                    <button type="button" data-context-chat="${escapeAttr(group.username)}" data-context-id="${escapeAttr(msg.message_id)}"
                        class="context-btn text-xs text-blue-400 hover:text-blue-300 bg-blue-900/30 px-2 py-1 rounded">
                        <i class="fas fa-comments mr-1"></i>Get context
                    </button>
                `
                        : `
                    <span class="text-xs text-gray-600" title="Context unavailable - no public username">
                        <i class="fas fa-comments mr-1"></i>No context
                    </span>
                `
                }
            </div>
        </div>`;
}

function renderMessageChunk() {
    const list = document.getElementById('messageList');
    if (!list || messageList.rendered >= messageList.filtered.length) return;

    const end = Math.min(messageList.rendered + MESSAGE_CHUNK, messageList.filtered.length);
    let html = '';
    for (let i = messageList.rendered; i < end; i++) html += messageRowHtml(messageList.filtered[i]);

    const template = document.createElement('template');
    template.innerHTML = html;
    const placeholders = template.content.querySelectorAll('[data-thumb-id]');
    list.appendChild(template.content);
    placeholders.forEach((el) => messageList.thumbObserver.observe(el));
    messageList.rendered = end;

    // IntersectionObserver only reports changes: if the sentinel is still in
    // view after this chunk, re-observing it fires again and loads the next one.
    const sentinel = document.getElementById('messageListSentinel');
    if (messageList.listObserver && sentinel) {
        messageList.listObserver.unobserve(sentinel);
        messageList.listObserver.observe(sentinel);
    }
}

function applyMessageFilters() {
    const list = document.getElementById('messageList');
    if (!list) return;
    const query = (document.getElementById('messageKeywordSearch').value || '').trim();
    const needle = query.toLowerCase();
    const groupId = document.getElementById('messageGroupFilter').value;
    const mediaType = document.getElementById('messageMediaFilter').value;

    messageList.query = query;
    messageList.filtered = messageList.all.filter((msg) => {
        if (groupId && String(msg.group && msg.group.id) !== groupId) return false;
        const hasMedia = msg.media_code !== null && msg.media_code !== undefined;
        if (mediaType === 'no-media' && hasMedia) return false;
        if (mediaType && mediaType !== 'no-media' && String(msg.media_code) !== mediaType) return false;
        return !needle || messageSearchText.get(msg).includes(needle);
    });

    messageList.rendered = 0;
    list.innerHTML = '';
    document.getElementById('filteredMessagesContainer').scrollTop = 0;
    document.getElementById('messageListCount').textContent =
        messageList.filtered.length === messageList.all.length
            ? `${messageList.all.length.toLocaleString()} messages`
            : `${messageList.filtered.length.toLocaleString()} of ${messageList.all.length.toLocaleString()} messages`;

    if (messageList.filtered.length) renderMessageChunk();
    else list.innerHTML = '<p class="text-center text-gray-500 py-8">No messages match the filters</p>';
}

function queueThumbnail(el) {
    messageList.thumbObserver?.unobserve(el);
    const chat = el.dataset.thumbChat;
    const id = el.dataset.thumbId;
    if (!thumbQueue.has(chat)) thumbQueue.set(chat, new Set());
    thumbQueue.get(chat).add(id);
    el.classList.add('animate-pulse');
    clearTimeout(thumbFlushTimer);
    thumbFlushTimer = setTimeout(flushThumbnails, 250);
}

// Thumbnails are produced by the server downloading Telegram media, so only
// request what is on screen, in small sequential batches (flood limits).
async function flushThumbnails() {
    const batches = Array.from(thumbQueue.entries());
    thumbQueue.clear();
    for (const [chat, idSet] of batches) {
        const ids = Array.from(idSet);
        for (let i = 0; i < ids.length; i += 20) {
            const chunk = ids.slice(i, i + 20);
            let results = [];
            try {
                const response = await fetch(
                    `/funstat/media/thumbnail/batch?chat_identifier=${encodeURIComponent(chat)}&${chunk.map((id) => `message_ids=${encodeURIComponent(id)}`).join('&')}`,
                    { method: 'POST' }
                );
                if (response.ok) results = await response.json();
            } catch (err) {
                console.error(`Thumbnail batch failed for ${chat}:`, err);
            }
            const found = new Map(
                (Array.isArray(results) ? results : [])
                    .filter((r) => r && r.thumbnail_url)
                    .map((r) => [String(r.message_id), r.thumbnail_url])
            );
            chunk.forEach((id) => {
                const url = found.get(String(id));
                if (url) window.thumbnailCache[thumbKey(chat, id)] = url;
                document
                    .querySelectorAll(
                        `[data-thumb-chat="${CSS.escape(chat)}"][data-thumb-id="${CSS.escape(String(id))}"]`
                    )
                    .forEach((el) => {
                        if (url) {
                            el.outerHTML = thumbnailImg(url, chat, id);
                        } else {
                            // No preview (e.g. a video without one) - the original may still open
                            el.classList.remove('animate-pulse');
                            el.removeAttribute('data-thumb-id');
                            el.insertAdjacentHTML(
                                'beforeend',
                                `<span class="text-xs text-gray-600">no preview</span>${viewMediaButton(chat, id)}`
                            );
                        }
                    });
            });
        }
    }
}

function displayAllMessagesWithFilters(messages) {
    messageList.all = messages || [];
    messageList.all.forEach((msg) => {
        const group = msg.group || {};
        messageSearchText.set(
            msg,
            `${msg.text || ''}\n${group.title || ''}\n${group.username || ''}\n${msg.media_name || ''}`.toLowerCase()
        );
    });
    const groups = window.currentUserGroups || [];

    const html = `
        <div id="allMessagesCard" class="result-card border border-gray-800 rounded-lg p-6 mt-6">
            <h4 class="text-xl font-bold mb-4 flex items-center justify-between gap-3">
                <span><i class="fas fa-comments text-purple-400 mr-2"></i>All messages</span>
                <span id="messageListCount" class="text-sm font-normal text-gray-400"></span>
            </h4>

            <div class="mb-4 border-b border-gray-700 pb-4">
                <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <div>
                        <label class="block text-sm font-medium text-gray-400 mb-2" for="messageKeywordSearch">Search</label>
                        <input type="search" id="messageKeywordSearch" placeholder="Text, chat name, @username..." autocomplete="off"
                            class="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-purple-500">
                    </div>
                    <div>
                        <label class="block text-sm font-medium text-gray-400 mb-2" for="messageGroupFilter">Group</label>
                        <select id="messageGroupFilter"
                            class="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-purple-500">
                            <option value="">All groups</option>
                            ${groups
                                .slice()
                                .sort((a, b) => String(a.title || '').localeCompare(String(b.title || '')))
                                .map((g) => `<option value="${escapeAttr(g.id)}">${escapeHtml(g.title)}</option>`)
                                .join('')}
                        </select>
                    </div>
                    <div>
                        <label class="block text-sm font-medium text-gray-400 mb-2" for="messageMediaFilter">Media type</label>
                        <select id="messageMediaFilter"
                            class="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-purple-500">
                            <option value="">All types</option>
                            <option value="4">Images</option>
                            <option value="1">Videos</option>
                            <option value="8">GIFs</option>
                            <option value="10">Stickers</option>
                            <option value="no-media">Text only</option>
                        </select>
                    </div>
                </div>
            </div>

            <div id="filteredMessagesContainer" class="max-h-[70vh] overflow-y-auto custom-scrollbar pr-1">
                <div id="messageList" class="space-y-3"></div>
                <div id="messageListSentinel" class="h-px"></div>
            </div>
        </div>
    `;

    document.getElementById('allMessagesCard')?.remove();
    if (messageList.listObserver) messageList.listObserver.disconnect();
    if (messageList.thumbObserver) messageList.thumbObserver.disconnect();

    appendResultCard('userResults', html);

    const container = document.getElementById('filteredMessagesContainer');
    messageList.listObserver = new IntersectionObserver(
        (entries) => {
            if (entries[0].isIntersecting) renderMessageChunk();
        },
        { root: container, rootMargin: '400px' }
    );
    messageList.listObserver.observe(document.getElementById('messageListSentinel'));
    messageList.thumbObserver = new IntersectionObserver(
        (entries) => {
            entries.forEach((entry) => {
                if (entry.isIntersecting) queueThumbnail(entry.target);
            });
        },
        { root: container, rootMargin: '200px' }
    );

    let searchTimer = null;
    document.getElementById('messageKeywordSearch').addEventListener('input', () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(applyMessageFilters, 150);
    });
    document.getElementById('messageGroupFilter').addEventListener('change', applyMessageFilters);
    document.getElementById('messageMediaFilter').addEventListener('change', applyMessageFilters);
    container.addEventListener('click', (event) => {
        const contextBtn = event.target.closest('[data-context-chat]');
        if (contextBtn) return getMessageContext(contextBtn.dataset.contextChat, Number(contextBtn.dataset.contextId));
    });

    applyMessageFilters();
}

// What the analyzer's data types can be pivoted as
const ANALYSIS_PIVOT_TYPES = {
    email: 'email',
    phone: 'phone',
    domain: 'domain',
    url: 'url',
    telegram_username: 'telegram_username',
    fragment_username: 'telegram_username',
    btc_wallet: 'crypto_btc',
    eth_wallet: 'crypto_eth',
};

function analysisPivotHtml(type, value) {
    const telegram = type === 'url' && String(value).match(/t\.me\/([A-Za-z]\w{3,31})\/?$/i);
    const html = telegram
        ? pivotText('telegram_username', telegram[1], String(value))
        : ANALYSIS_PIVOT_TYPES[type]
          ? pivotText(ANALYSIS_PIVOT_TYPES[type], value)
          : '';
    return html.startsWith('<button') ? html : '';
}

function analysisValueHtml(type, value) {
    return (
        analysisPivotHtml(type, value) ||
        `<span class="text-xs bg-gray-700 px-2 py-1 rounded text-gray-300 break-all">${escapeHtml(value)}</span>`
    );
}

// Long lists draw in chunks as they scroll into view, so everything is reachable without freezing the page
function appendRowsOnScroll(scroller, list, items, rowHtml, size) {
    let done = 0;
    const sentinel = document.createElement('div');
    sentinel.className = 'h-px w-full';
    scroller.appendChild(sentinel);
    const more = () => {
        const template = document.createElement('template');
        template.innerHTML = items
            .slice(done, done + size)
            .map(rowHtml)
            .join('');
        list.appendChild(template.content);
        done += size;
        observer.unobserve(sentinel);
        if (done >= items.length) {
            observer.disconnect();
            sentinel.remove();
        } else {
            observer.observe(sentinel);
        }
    };
    const observer = new IntersectionObserver(
        (entries) => {
            if (entries.some((e) => e.isIntersecting)) more();
        },
        { root: scroller, rootMargin: '200px' }
    );
    more();
}

function analysisMessageHtml(msg, riskClass, formatDataType) {
    const messageLink = buildTelegramLink(msg.group?.id, msg.message_id, msg.group?.username);
    const chatLink = buildTelegramChatLink(msg.group?.id, msg.group?.username);
    const textHtml = msg.text ? messageTextHtml(msg.text) : '<i class="text-gray-500">No text</i>';
    const chips = [
        ...new Set(
            Object.entries(msg.extracted_data || {}).flatMap(([type, values]) =>
                (values || []).map((v) => analysisPivotHtml(type, v)).filter(Boolean)
            )
        ),
    ]
        // Not what the text below already shows as a chip
        .filter((chip) => !textHtml.includes(chip.match(/data-pivot-value="[^"]*"/)[0]));
    return `
        <div class="bg-gray-800/50 p-3 rounded-lg sensitive-message-card hover:bg-gray-800 transition">
            <div class="flex justify-between items-start mb-2">
                <div class="flex-1">
                    <a href="${escapeAttr(chatLink)}" target="_blank" rel="noopener noreferrer" class="text-sm font-medium text-purple-400 hover:text-purple-300">
                        ${escapeHtml(msg.group?.title || 'Unknown group')}
                    </a>
                    <div class="flex items-center gap-2 mt-1">
                        <span class="px-2 py-0.5 rounded text-xs ${riskClass(msg.risk_level)}">
                            ${escapeHtml(msg.risk_level?.toUpperCase() || 'LOW')} (Score: ${escapeHtml(msg.risk_score || 0)})
                        </span>
                    </div>
                </div>
                <span class="text-xs text-gray-500">${escapeHtml(msg.date ? fmtDateTime(msg.date, true) : '')}</span>
            </div>
            <p class="text-sm text-white mb-2 whitespace-pre-wrap break-words">${textHtml}</p>
            <div class="flex flex-wrap items-center gap-1 mb-2">
                ${(msg.data_types_found || [])
                    .map(
                        (t) => `
                    <span class="text-xs bg-purple-900/30 text-purple-300 px-2 py-0.5 rounded">${escapeHtml(formatDataType(t))}</span>
                `
                    )
                    .join('')}
                ${chips.join('')}
            </div>
            <a href="${escapeAttr(messageLink)}" target="_blank" rel="noopener noreferrer" class="text-xs text-purple-400 hover:text-purple-300">
                <i class="fas fa-external-link-alt mr-1"></i>Open in Telegram
            </a>
        </div>`;
}

function displayMessagesAnalysis(analysis) {
    if (!analysis) return;

    const riskSummary = analysis.risk_summary || {};
    const dataTypeFreq = analysis.data_type_frequency || {};
    const aggregatedData = analysis.aggregated_data || {};
    const messageAnalyses = analysis.message_analyses || [];

    // Format data type names for display
    const formatDataType = (type) => {
        return type.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
    };

    // Get risk level color class
    const getRiskBadgeClass = (level) => {
        switch (level) {
            case 'critical':
                return 'risk-badge-critical';
            case 'high':
                return 'risk-badge-high';
            case 'medium':
                return 'risk-badge-medium';
            case 'low':
                return 'risk-badge-low';
            default:
                return 'risk-badge-low';
        }
    };

    const html = `
        <div id="messagesAnalysisCard" class="result-card border border-gray-800 rounded-lg p-6 mt-6">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-shield-alt text-purple-400 mr-2"></i>
                Messages Analysis
                ${analysis.has_sensitive_data ? '<span class="ml-2 px-2 py-1 text-xs rounded bg-yellow-900/30 text-yellow-400 border border-yellow-700">Contains sensitive data</span>' : '<span class="ml-2 px-2 py-1 text-xs rounded bg-green-900/30 text-green-400 border border-green-700">No sensitive data</span>'}
            </h4>

            <!-- Summary Stats -->
            <div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-white">${analysis.total_messages || 0}</div>
                    <div class="text-xs text-gray-400 mt-1">Total messages</div>
                </div>
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-yellow-400">${analysis.messages_with_sensitive_data || 0}</div>
                    <div class="text-xs text-gray-400 mt-1">With sensitive data</div>
                </div>
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-green-400">${(((analysis.total_messages - analysis.messages_with_sensitive_data) / analysis.total_messages) * 100).toFixed(1)}%</div>
                    <div class="text-xs text-gray-400 mt-1">Clean messages</div>
                </div>
                <div class="stat-badge p-4 rounded-lg text-center">
                    <div class="text-3xl font-bold text-purple-400">${Object.keys(dataTypeFreq).length}</div>
                    <div class="text-xs text-gray-400 mt-1">Data types found</div>
                </div>
            </div>

            <!-- Risk summary -->
            <div class="mb-6">
                <h5 class="text-sm font-semibold text-gray-300 mb-3 flex items-center">
                    <i class="fas fa-exclamation-triangle mr-2 text-yellow-500"></i>
                    Risk summary
                </h5>
                <div class="grid grid-cols-4 gap-3">
                    <div class="p-3 rounded-lg bg-red-900/20 border border-red-900/50 text-center">
                        <div class="text-2xl font-bold text-red-400">${riskSummary.critical || 0}</div>
                        <div class="text-xs text-gray-400">Critical</div>
                    </div>
                    <div class="p-3 rounded-lg bg-orange-900/20 border border-orange-900/50 text-center">
                        <div class="text-2xl font-bold text-orange-400">${riskSummary.high || 0}</div>
                        <div class="text-xs text-gray-400">High</div>
                    </div>
                    <div class="p-3 rounded-lg bg-yellow-900/20 border border-yellow-900/50 text-center">
                        <div class="text-2xl font-bold text-yellow-400">${riskSummary.medium || 0}</div>
                        <div class="text-xs text-gray-400">Medium</div>
                    </div>
                    <div class="p-3 rounded-lg bg-green-900/20 border border-green-900/50 text-center">
                        <div class="text-2xl font-bold text-green-400">${riskSummary.low || 0}</div>
                        <div class="text-xs text-gray-400">Low</div>
                    </div>
                </div>
            </div>

            <!-- Data Type Frequency -->
            ${
                Object.keys(dataTypeFreq).length > 0
                    ? `
                <div class="mb-6">
                    <h5 class="text-sm font-semibold text-gray-300 mb-3 flex items-center">
                        <i class="fas fa-tags mr-2 text-blue-500"></i>
                        Data types found
                    </h5>
                    <div class="flex flex-wrap gap-2">
                        ${Object.entries(dataTypeFreq)
                            .map(
                                ([type, count]) => `
                            <span class="analysis-tag">
                                ${formatDataType(type)}: <strong>${count}</strong>
                            </span>
                        `
                            )
                            .join('')}
                    </div>
                </div>
            `
                    : ''
            }

            <!-- Aggregated Data -->
            ${
                Object.keys(aggregatedData).length > 0
                    ? `
                <div class="mb-6">
                    <h5 class="text-sm font-semibold text-gray-300 mb-3 flex items-center">
                        <i class="fas fa-database mr-2 text-green-500"></i>
                        Extracted data summary
                    </h5>
                    <div class="space-y-3">
                        ${Object.entries(aggregatedData)
                            .map(
                                ([type, values]) => `
                            <div class="bg-gray-800/50 p-3 rounded-lg">
                                <div class="text-xs text-gray-400 mb-2 font-semibold uppercase">${formatDataType(type)} (${values.length})</div>
                                <div class="max-h-56 overflow-y-auto custom-scrollbar" data-analysis-values="${escapeAttr(type)}">
                                    <div class="flex flex-wrap items-center gap-1"></div>
                                </div>
                            </div>
                        `
                            )
                            .join('')}
                    </div>
                </div>
            `
                    : ''
            }

            <!-- Sensitive Messages List -->
            ${
                messageAnalyses.length > 0
                    ? `
                <div>
                    <h5 class="text-sm font-semibold text-gray-300 mb-3 flex items-center">
                        <i class="fas fa-list mr-2 text-yellow-500"></i>
                        Messages with Sensitive Data (${messageAnalyses.length})
                    </h5>
                    <div class="max-h-[32rem] overflow-y-auto custom-scrollbar" id="analysisMessagesScroller">
                        <div class="space-y-2" id="analysisMessages"></div>
                    </div>
                </div>
            `
                    : ''
            }
        </div>
    `;

    document.getElementById('messagesAnalysisCard')?.remove();
    appendResultCard('userResults', html);

    const card = document.getElementById('messagesAnalysisCard');
    card.querySelectorAll('[data-analysis-values]').forEach((scroller) => {
        const type = scroller.dataset.analysisValues;
        appendRowsOnScroll(
            scroller,
            scroller.firstElementChild,
            aggregatedData[type],
            (v) => analysisValueHtml(type, v),
            100
        );
    });
    const scroller = document.getElementById('analysisMessagesScroller');
    if (scroller) {
        appendRowsOnScroll(
            scroller,
            document.getElementById('analysisMessages'),
            messageAnalyses,
            (msg) => analysisMessageHtml(msg, getRiskBadgeClass, formatDataType),
            50
        );
    }
}

function displayGroupInfo(group) {
    const data = group.data || group;

    const html = `
        <div class="result-card border border-gray-800 rounded-lg p-6">
            <div class="flex items-start justify-between mb-4">
                <div class="flex items-center space-x-4">
                    <div class="bg-gray-800 text-gray-400 rounded-full w-16 h-16 flex items-center justify-center text-2xl">
                        <i class="fas fa-users"></i>
                    </div>
                    <div>
                        <h3 class="text-2xl font-bold text-white">${escapeHtml(data.title || 'Unknown group')}</h3>
                        ${
                            data.username
                                ? `
                            <span class="text-blue-400 hover:text-blue-300">${pivotText('telegram_username', data.username, '@' + data.username)}</span>
                                <a href="https://t.me/${escapeAttr(data.username)}" target="_blank" rel="noopener noreferrer" class="text-blue-400 hover:text-blue-300 ml-1" title="Open profile"><i class="fas fa-external-link-alt text-[10px]"></i></a>
                        `
                                : ''
                        }
                        <p class="text-gray-500 text-sm">ID: ${escapeHtml(currentGroupId)}</p>
                    </div>
                </div>
            </div>

            ${
                data.description
                    ? `
                <div class="mt-4 p-4 bg-gray-800/50 rounded-lg">
                    <p class="text-sm text-gray-300">${escapeHtml(data.description)}</p>
                </div>
            `
                    : ''
            }

            ${
                data.stats
                    ? `
                <div class="mt-4 grid grid-cols-3 gap-4">
                    <div class="stat-badge p-3 rounded-lg text-center">
                        <div class="text-2xl font-bold text-purple-400">${escapeHtml(data.stats.members || 0)}</div>
                        <div class="text-xs text-gray-400">Members</div>
                    </div>
                    <div class="stat-badge p-3 rounded-lg text-center">
                        <div class="text-2xl font-bold text-blue-400">${escapeHtml(data.stats.today_messages || 0)}</div>
                        <div class="text-xs text-gray-400">Today's messages</div>
                    </div>
                    <div class="stat-badge p-3 rounded-lg text-center">
                        <div class="text-2xl font-bold text-green-400">${escapeHtml(data.stats.active_members || 0)}</div>
                        <div class="text-xs text-gray-400">Active members</div>
                    </div>
                </div>
            `
                    : ''
            }
        </div>
    `;

    document.getElementById('groupResults').innerHTML = html;
}

function displayGroupMembers(members) {
    const html = `
        <div class="result-card border border-gray-800 rounded-lg p-6 mt-6">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-user-friends text-purple-400 mr-2"></i>
                Group Members (${members.length})
            </h4>

            <div class="space-y-2 max-h-96 overflow-y-auto custom-scrollbar">
                ${members
                    .map(
                        (member) => `
                    <div class="bg-gray-800/50 p-3 rounded-lg hover:bg-gray-800 transition flex justify-between items-center">
                        <div class="flex items-center space-x-3">
                            <div class="w-10 h-10 bg-gray-800 text-gray-400 rounded-full flex items-center justify-center" title="${member.is_admin ? 'Admin' : 'Member'}">
                                <i class="fas ${member.is_admin ? 'fa-crown text-amber-300' : 'fa-user'}"></i>
                            </div>
                            <div>
                                <p class="font-medium text-white">
                                    ${telegramName(member)}
                                </p>
                                ${
                                    member.username
                                        ? `
                                    <span class="text-sm text-purple-400 hover:text-purple-300">${pivotText('telegram_username', member.username, '@' + member.username)}</span>
                                        <a href="https://t.me/${escapeAttr(member.username)}" target="_blank" rel="noopener noreferrer" class="text-sm text-purple-400 hover:text-purple-300 ml-1" title="Open profile"><i class="fas fa-external-link-alt text-[10px]"></i></a>
                                `
                                        : ''
                                }
                            </div>
                        </div>
                        <div class="flex items-center gap-2">
                            ${member.is_admin ? '<span class="stat-badge px-2 py-1 rounded text-xs text-yellow-400">Admin</span>' : ''}
                            ${member.has_prem ? '<span class="stat-badge px-2 py-1 rounded text-xs text-blue-400">Premium</span>' : ''}
                            <span class="text-xs text-gray-400">${escapeHtml(member.today_msg || 0)} msgs today</span>
                        </div>
                    </div>
                `
                    )
                    .join('')}
            </div>
        </div>
    `;

    appendResultCard('groupResults', html);
}

function displayTextResults(data) {
    const results = data.results || [];

    const html = `
        <div class="result-card border border-gray-800 rounded-lg p-6">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-file-alt text-purple-400 mr-2"></i>
                Search Results (${escapeHtml(data.total || results.length)})
            </h4>

            <div class="space-y-3 max-h-[600px] overflow-y-auto custom-scrollbar">
                ${results
                    .map((result) => {
                        const messageLink = result.group
                            ? buildTelegramLink(result.group.id, result.message_id, result.group.username)
                            : '#';
                        const chatLink = result.group
                            ? buildTelegramChatLink(result.group.id, result.group.username)
                            : '#';

                        return `
                        <div class="bg-gray-800/50 p-4 rounded-lg hover:bg-gray-800 transition">
                            <div class="flex justify-between items-start mb-2">
                                <div class="flex items-center gap-2">
                                    ${result.username ? `<span class="text-purple-400">${pivotText('telegram_username', result.username, '@' + result.username)}</span>` : ''}
                                    ${result.name ? `<span class="text-white">${escapeHtml(result.name)}</span>` : ''}
                                </div>
                                <span class="text-xs text-gray-500">${escapeHtml(result.date ? fmtDateTime(result.date, true) : '')}</span>
                            </div>

                            ${
                                result.group
                                    ? `
                                <p class="text-sm text-gray-400 mb-2">
                                    <i class="fas fa-users mr-1"></i>
                                    <a href="${escapeAttr(chatLink)}" target="_blank" rel="noopener noreferrer" class="hover:text-purple-400">
                                        ${escapeHtml(result.group.title)}
                                    </a>
                                </p>
                            `
                                    : ''
                            }

                            <p class="text-white bg-gray-900/50 p-3 rounded mb-2 whitespace-pre-wrap break-words">${messageTextHtml(result.text || '')}</p>

                            ${
                                result.group
                                    ? `
                                <div class="flex items-center gap-3">
                                    <a href="${escapeAttr(messageLink)}" target="_blank" rel="noopener noreferrer" class="text-xs text-purple-400 hover:text-purple-300">
                                        <i class="fas fa-external-link-alt mr-1"></i>Open in Telegram
                                    </a>
                                    ${
                                        result.group.username
                                            ? `
                                        <button type="button" data-click="getMessageContext" data-args="${clickArgs(result.group.username, Number(result.message_id))}"
                                            class="context-btn text-xs text-blue-400 hover:text-blue-300 bg-blue-900/30 px-2 py-1 rounded">
                                            <i class="fas fa-comments mr-1"></i>Get context
                                        </button>
                                    `
                                            : `
                                        <span class="text-xs text-gray-600" title="Context unavailable - no public username">
                                            <i class="fas fa-comments mr-1"></i>No context
                                        </span>
                                    `
                                    }
                                </div>
                            `
                                    : ''
                            }
                        </div>
                    `;
                    })
                    .join('')}
            </div>

            ${
                data.totalPages > 1
                    ? `
                <div class="mt-4 flex justify-center items-center gap-2">
                    <button type="button" data-click="searchText" data-args="${clickArgs(Number(data.currentPage) - 1)}" class="pagination-btn" ${data.currentPage === 1 ? 'disabled' : ''}>
                        <i class="fas fa-chevron-left mr-1"></i>Previous
                    </button>
                    <span class="text-sm text-gray-400">Page ${escapeHtml(data.currentPage)} of ${escapeHtml(data.totalPages)}</span>
                    <button type="button" data-click="searchText" data-args="${clickArgs(Number(data.currentPage) + 1)}" class="pagination-btn" ${data.isLastPage ? 'disabled' : ''}>
                        Next<i class="fas fa-chevron-right ml-1"></i>
                    </button>
                </div>
            `
                    : ''
            }
        </div>
    `;

    document.getElementById('textResults').innerHTML = html;
}

function displayUsernameResults(data) {
    const html = `
        <div class="result-card border border-gray-800 rounded-lg p-6">
            <h4 class="text-xl font-bold mb-4 flex items-center">
                <i class="fas fa-at text-purple-400 mr-2"></i>
                Username usage results
            </h4>

            ${
                data.actual_users && data.actual_users.length > 0
                    ? `
                <div class="mb-6">
                    <h5 class="text-lg font-semibold mb-3 text-green-400">Current users</h5>
                    <div class="space-y-2">
                        ${data.actual_users
                            .map(
                                (user) => `
                            <div class="bg-gray-800/50 p-3 rounded-lg flex justify-between items-center">
                                <div>
                                    <p class="font-medium text-white">${telegramName(user)}</p>
                                    <p class="text-sm text-gray-400">ID: ${pivotText('telegram_id', user.id)}</p>
                                </div>
                                ${user.is_active ? '<span class="stat-badge px-2 py-1 rounded text-xs text-green-400">Active</span>' : ''}
                            </div>
                        `
                            )
                            .join('')}
                    </div>
                </div>
            `
                    : ''
            }

            ${
                data.usage_by_users_in_the_past && data.usage_by_users_in_the_past.length > 0
                    ? `
                <div class="mb-6">
                    <h5 class="text-lg font-semibold mb-3 text-yellow-400">Previously used by</h5>
                    <div class="space-y-2">
                        ${data.usage_by_users_in_the_past
                            .map(
                                (user) => `
                            <div class="bg-gray-800/50 p-3 rounded-lg">
                                <p class="font-medium text-white">${telegramName(user)}</p>
                                <p class="text-sm text-gray-400">ID: ${pivotText('telegram_id', user.id)}</p>
                            </div>
                        `
                            )
                            .join('')}
                    </div>
                </div>
            `
                    : ''
            }

            ${
                data.actual_groups_or_channels && data.actual_groups_or_channels.length > 0
                    ? `
                <div class="mb-6">
                    <h5 class="text-lg font-semibold mb-3 text-blue-400">Groups and channels</h5>
                    <div class="space-y-2">
                        ${data.actual_groups_or_channels
                            .map(
                                (group) => `
                            <div class="bg-gray-800/50 p-3 rounded-lg">
                                <a href="https://t.me/${escapeAttr(group.username)}" target="_blank" class="font-medium text-white hover:text-purple-400">
                                    ${escapeHtml(group.title)}
                                </a>
                                ${group.username ? `<p class="text-sm text-purple-400">${pivotText('telegram_username', group.username, '@' + group.username)}</p>` : ''}
                            </div>
                        `
                            )
                            .join('')}
                    </div>
                </div>
            `
                    : ''
            }

            ${
                !data.actual_users?.length &&
                !data.usage_by_users_in_the_past?.length &&
                !data.actual_groups_or_channels?.length
                    ? `
                <p class="text-center text-gray-500 py-8">No usage found for this username</p>
            `
                    : ''
            }
        </div>
    `;

    document.getElementById('usernameResults').innerHTML = html;
}

function displayNoResults(containerId, message) {
    document.getElementById(containerId).innerHTML = `
        <p class="card text-gray-400">${escapeHtml(message)}</p>
    `;
}

// Add a card after the last result card, or into the empty panel (an earlier error may have cleared it)
function appendResultCard(containerId, html) {
    const container = document.getElementById(containerId);
    const lastCard = container.querySelector('.result-card:last-child');
    if (lastCard) lastCard.insertAdjacentHTML('afterend', html);
    else container.insertAdjacentHTML('beforeend', html);
}

function displayError(containerId, message) {
    document.getElementById(containerId).innerHTML = `
        <p class="bg-red-900/20 border border-red-800 rounded-lg px-4 py-3 text-red-300 break-words">${escapeHtml(message)}</p>
    `;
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
