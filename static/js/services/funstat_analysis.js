// Funstat page: what the message analyzer found.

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
