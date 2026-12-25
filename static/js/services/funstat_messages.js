// Funstat page: a user's messages, thousands of them, drawn in chunks as they scroll into view.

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
