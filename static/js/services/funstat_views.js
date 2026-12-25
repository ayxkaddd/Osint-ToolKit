// Funstat page: the cards of a user, a group and search results.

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
