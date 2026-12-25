// Username search: the accounts' cards, categories and details window. Methods of OSINTSearch (username.js).

'use strict'; // as in the class these methods belong to

Object.assign(OSINTSearch.prototype, {
    getCategoryColor(category) {
        const colors = {
            social: 'bg-blue-500',
            gaming: 'bg-purple-500',
            forums: 'bg-green-500',
            developer: 'bg-orange-500',
            marketplace: 'bg-yellow-500',
            streaming: 'bg-pink-500',
            adult: 'bg-red-500',
            miscellaneous: 'bg-gray-500',
            default: 'bg-gray-500',
        };

        return colors[category.toLowerCase()] || colors['default'];
    },

    addResultCard(result) {
        const card = this.createResultCard(result);

        if (this.viewMode === 'grouped') {
            const group = this.getGroupedCategory(result.category);
            masonryAppend(group.querySelector('.username-category-results'), card);
            this.updateGroupedCategoryCount(result.category);
            this.filterByCategory(this.activeCategory);
        } else {
            masonryAppend(this.elements.resultsMasonry, card);
        }
    },

    replaceResultCard(result) {
        const existingCard = this.findResultCard(result);
        const newCard = this.createResultCard(result);
        newCard.classList.remove('fade-in');

        if (existingCard) {
            newCard.dataset.order = existingCard.dataset.order;
            // The site icon and anything else already loaded carry over without reloading
            keepLoadedImages(existingCard, newCard);
            existingCard.replaceWith(newCard);
            return;
        }

        this.addResultCard(result);
    },

    findResultCard(result) {
        const cards = this.elements.resultsContainer.querySelectorAll('.username-result-card');
        return Array.from(cards).find(
            (card) => card.dataset.resultUrl === result.url && card.dataset.siteName === result.siteName
        );
    },

    // A found account, led by who it is: picture, name, @handle, then what the profile
    // says (bio, counts, dates, place). The rest of the data is behind the footer button.
    createResultCard(result) {
        const info = this.extractKeyInfo(result.profileData);
        const handle = info.username || result.searched || '';
        const domain = this.getDomainFromUrl(result.url);
        const faviconUrl = domain ? this.getFaviconUrl(domain) : '';
        const avatar = info.profileImage ? safeUrl(this.getAbsoluteUrl(info.profileImage)) : '';
        const banner = info.banner ? safeUrl(this.getAbsoluteUrl(info.banner)) : '';
        const profileUrl = safeUrl(result.url);
        const stats = this.getStatChips(info);
        const shownStats = stats.slice(0, 5);
        const facts = this.getFactRows(info);
        const moreFields = stats.length - shownStats.length + facts.hidden;
        const hasProfileData = result.profileData && Object.keys(result.profileData).length > 0;
        const site = escapeAttr(result.siteName);
        const verified = info.verified
            ? '<i class="fas fa-check-circle username-profile-verified" title="Verified"></i>'
            : '';

        const card = document.createElement('div');
        card.className = `result-card username-result-card username-profile-card fade-in${banner ? ' has-banner' : ''}`;
        card.dataset.resultUrl = result.url;
        card.dataset.siteName = result.siteName;
        card.dataset.category = result.category;

        card.innerHTML = `
            ${
                banner
                    ? `<button type="button" class="username-card-banner" data-image-view="${escapeAttr(banner)}" data-image-title="${site}" data-image-note="Profile banner" title="Preview banner">
                <img src="${escapeAttr(banner)}" alt="" loading="lazy" referrerpolicy="no-referrer"
                    data-img-error="usernameBannerFailed">
            </button>`
                    : ''
            }
            <div class="username-profile-head">
                <div class="username-profile-pic${avatar ? '' : ' no-avatar'}">
                    ${
                        avatar
                            ? `<button type="button" class="username-avatar-preview-btn" data-image-view="${escapeAttr(avatar)}" data-image-title="${site}" data-image-note="Profile picture" title="Preview profile picture">
                        <img src="${escapeAttr(avatar)}" alt="" loading="lazy" referrerpolicy="no-referrer" class="username-profile-avatar"
                            data-img-error="usernameAvatarFailed">
                    </button>
                    <div class="username-reverse-search" aria-label="Reverse image search">
                        ${this.getReverseImageSearchLinks(avatar)
                            .map(
                                (link) => `
                            <a href="${escapeAttr(link.url)}" target="_blank" rel="noopener noreferrer" title="${escapeAttr(link.label)} reverse image search"><i class="${escapeAttr(link.icon)}"></i></a>`
                            )
                            .join('')}
                    </div>`
                            : ''
                    }
                    ${this.siteMarkHtml(result, faviconUrl)}
                </div>
                <div class="username-profile-ident">
                    <div class="username-profile-site">
                        ${faviconUrl ? `<img src="${escapeAttr(faviconUrl)}" alt="" loading="lazy" class="username-profile-favicon" data-img-error="siteIconFailed">` : ''}
                        <span>${escapeHtml(result.siteName)}</span>
                        ${result.category ? `<span class="username-profile-cat">${escapeHtml(result.category)}</span>` : ''}
                        ${this.viaTagHtml(result)}
                    </div>
                    ${
                        info.fullName
                            ? `<h3 class="username-profile-name" title="${escapeAttr(String(info.fullName))}">${pivotText('name', String(info.fullName))}${verified}</h3>`
                            : ''
                    }
                    ${
                        handle
                            ? `<div class="username-profile-handle">
                        ${pivotText('username', handle, '@' + handle)}${info.fullName ? '' : verified}
                        <button type="button" class="copy-username-btn" data-username="${escapeAttr(handle)}" title="Copy username"><i class="fas fa-copy"></i></button>
                    </div>`
                            : ''
                    }
                </div>
            </div>

            ${this.clueLinesHtml(result)}

            ${info.bio ? `<p class="username-card-bio" title="${escapeAttr(String(info.bio))}">${pivotInText(String(info.bio))}</p>` : ''}

            ${
                shownStats.length
                    ? `<div class="username-profile-stats">${shownStats
                          .map(
                              (stat) =>
                                  `<span title="${escapeAttr(stat.full)}"><strong>${escapeHtml(stat.value)}</strong>${escapeHtml(stat.label)}</span>`
                          )
                          .join('')}</div>`
                    : ''
            }

            ${facts.html ? `<div class="username-card-content">${facts.html}</div>` : ''}

            ${
                info.socialLinks && info.socialLinks.length > 0
                    ? `<div class="username-link-strip">${info.socialLinks
                          .map((link) => safeUrl(link))
                          .filter(Boolean)
                          .slice(0, 5)
                          .map(
                              (link) =>
                                  `<a href="${escapeAttr(link)}" target="_blank" rel="noopener noreferrer" title="${escapeAttr(link)}"><i class="fas fa-link"></i></a>`
                          )
                          .join('')}</div>`
                    : ''
            }

            <div class="username-card-actions">
                ${
                    profileUrl
                        ? `<a href="${escapeAttr(profileUrl)}" target="_blank" rel="noopener noreferrer" title="${escapeAttr(result.url)}">
                    <i class="fas fa-external-link-alt"></i><span>View</span></a>${proofButton(result.url, result.siteName || '', null, '')}`
                        : '<span></span>'
                }
                ${
                    hasProfileData
                        ? `<button type="button" class="expand-btn" title="All profile data">
                    <i class="fas fa-code"></i><span>${moreFields > 0 ? `+${moreFields} field${moreFields === 1 ? '' : 's'}` : 'Data'}</span>
                </button>`
                        : ''
                }
            </div>
        `;

        const copyUsernameBtn = card.querySelector('.copy-username-btn');
        if (copyUsernameBtn) {
            copyUsernameBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                this.copyToClipboard(copyUsernameBtn.dataset.username, copyUsernameBtn);
            });
        }

        const expandBtn = card.querySelector('.expand-btn');
        if (expandBtn) {
            expandBtn.addEventListener('click', () => {
                this.openModal(result);
            });
        }

        return card;
    },

    // The site's icon (or two letters when it doesn't load): stands in for a missing picture
    siteMarkHtml(result, faviconUrl) {
        const platform = this.getPlatformIcon(result.siteName, result.category);
        const fallback = `<div class="platform-icon ${platform.class}${faviconUrl ? ' username-site-mark-fallback' : ''}">${escapeHtml(platform.icon)}</div>`;
        return `<div class="username-site-mark">${
            faviconUrl
                ? `<img src="${escapeAttr(faviconUrl)}" alt="" loading="lazy" data-img-error="siteIconFailed">`
                : ''
        }${fallback}</div>`;
    },

    // Counts as "8 followers", "4 likes": followers/following/posts first, then the rest
    getStatChips(info) {
        const chips = [];
        const add = (label, value) => {
            if (!Number.isFinite(value)) return;
            chips.push({ label, value: this.formatNumber(value), full: `${value.toLocaleString()} ${label}` });
        };
        add('followers', info.followers);
        add('following', info.following);
        add('posts', info.posts);
        add('reputation', info.reputation);
        (info.numericStats || []).forEach((stat) => add(this.statLabel(stat.key), Number(stat.value)));
        return chips;
    },

    statLabel(key) {
        const label = String(key)
            .replace(/\b(count|total|number of|num)\b/gi, '')
            .replace(/\s+/g, ' ')
            .trim()
            .toLowerCase();
        return label || String(key).toLowerCase();
    },

    // Dates, place and a few other fields as label/value rows; how many more are in "Data"
    getFactRows(info) {
        const rows = [];
        const add = (label, value) => {
            if (value !== null && value !== undefined && value !== '') rows.push([label, value]);
        };
        add('Joined', info.createdAt);
        add('Last active', info.lastActive);
        add('Location', info.country);
        add('Gender', info.gender);
        add('Website', info.website);
        const other = (info.otherFields || []).map((field) => [
            field.key,
            this.formatFieldValue(field.rawKey || field.key, field.value),
        ]);
        const shownOther = other.slice(0, Math.min(3, Math.max(0, 6 - rows.length)));
        return {
            html: [...rows, ...shownOther]
                .map(
                    ([label, value]) => `
                <div class="username-data-row">
                    <strong>${escapeHtml(label)}</strong>
                    <span title="${escapeAttr(String(value))}">${pivotField(label, value)}</span>
                </div>`
                )
                .join(''),
            hidden: other.length - shownOther.length,
        };
    },
    getDomainFromUrl(url) {
        try {
            return new URL(url, window.location.origin).hostname.replace(/^www\./, '');
        } catch (error) {
            return '';
        }
    },

    getFaviconUrl(domain) {
        // Through the toolkit's own icon cache (icon.horse, crisp and usually transparent), so the
        // icon is fetched once and no request goes straight to Google.
        return `/api/oi/icon/${encodeURIComponent(domain)}`;
    },

    getAbsoluteUrl(url) {
        try {
            return new URL(url, window.location.href).href;
        } catch (error) {
            return url;
        }
    },

    getReverseImageSearchLinks(imageUrl) {
        const encodedUrl = encodeURIComponent(imageUrl);
        return [
            {
                label: 'Google',
                icon: 'fab fa-google',
                url: `https://lens.google.com/uploadbyurl?url=${encodedUrl}`,
            },
            {
                label: 'Yandex',
                icon: 'fas fa-search',
                url: `https://yandex.com/images/search?rpt=imageview&url=${encodedUrl}`,
            },
        ];
    },

    handleProfileExtracted(data) {
        const result = this.results.find((item) => item.url === data.url && item.siteName === data.site_name);

        if (!result) {
            // the profile came before its site's result (both go out as soon as they are ready)
            this.earlyProfiles = this.earlyProfiles || new Map();
            this.earlyProfiles.set(`${data.site_name}\n${data.url}`, data);
            return;
        }

        result.profileData = data.profile_data;
        if (data.clues) {
            result.clues = data.clues;
            result.clues.forEach((clue) => this.noteClue(clue, result));
        }
        if (this.shows(result)) this.replaceResultCard(result);
        this.queueOverview();
        this.queueTree();
    },

    copyToClipboard(text, button) {
        navigator.clipboard
            .writeText(text)
            .then(() => {
                const originalHTML = button.innerHTML;
                button.innerHTML = '<i class="fas fa-check text-xs"></i>';
                button.classList.add('text-green-400');

                setTimeout(() => {
                    button.innerHTML = originalHTML;
                    button.classList.remove('text-green-400');
                }, 1500);
            })
            .catch((err) => {
                console.error('Failed to copy:', err);
            });
    },

    updateCategoryCount(category) {
        const section = Array.from(this.elements.groupedResults.querySelectorAll('[data-category]')).find(
            (item) => item.dataset.category === category
        );
        if (section) {
            const count = this.resultsByCategory[category].length;
            const countElement = section.querySelector('.category-count');
            if (countElement) {
                countElement.textContent = count;
            }
        }
    },

    updateGroupedCategoryCount(category) {
        this.updateCategoryCount(category);
    },

    updateCategoryStats() {
        this.inFrame('categories', () => this.renderCategoryStats());
    },

    renderCategoryStats() {
        const categories = Object.keys(this.resultsByCategory);

        if (categories.length > 0) {
            this.elements.categoryStats.classList.remove('hidden');
            this.elements.filterSection.classList.remove('hidden');

            this.elements.categoryStatsGrid.innerHTML = categories
                .map((category) => {
                    const count = this.resultsByCategory[category].length;
                    return `
                    <button type="button" class="username-category-pill" data-category="${escapeHtml(category)}">
                        <span>${escapeHtml(category)}</span>
                        <strong>${count}</strong>
                    </button>
                `;
                })
                .join('');

            this.elements.categoryStatsGrid.querySelectorAll('.username-category-pill').forEach((button) => {
                button.addEventListener('click', () => {
                    this.switchView('grouped');
                    this.filterByCategory(button.dataset.category);
                });
            });

            this.updateCategoryFilter();
        }
    },

    updateCategoryFilter() {
        const categories = Object.keys(this.resultsByCategory).sort();
        const currentValue = this.elements.categoryFilter.value;

        this.elements.categoryFilter.innerHTML =
            '<option value="all">All categories</option>' +
            categories
                .map(
                    (category) =>
                        `<option value="${escapeAttr(category)}" ${currentValue === category ? 'selected' : ''}>${escapeHtml(category.charAt(0).toUpperCase() + category.slice(1))}</option>`
                )
                .join('');
    },

    filterByCategory(category) {
        this.activeCategory = category;
        if (this.viewMode === 'tree') this.queueTree();
        const sections = this.elements.groupedResults.querySelectorAll('[data-category]');

        sections.forEach((section) => {
            if (category === 'all' || section.dataset.category === category) {
                section.style.display = 'block';
            } else {
                section.style.display = 'none';
            }
        });
    },

    switchView(viewMode) {
        this.viewMode = viewMode;
        this.elements.flatViewBtn.classList.toggle('active', viewMode === 'flat');
        this.elements.groupedViewBtn.classList.toggle('active', viewMode === 'grouped');
        this.elements.treeViewBtn?.classList.toggle('active', viewMode === 'tree');
        this.elements.categoryFilter.classList.toggle('hidden', viewMode === 'flat');
        this.elements.resultsMasonry.classList.toggle('hidden', viewMode !== 'flat');
        this.elements.groupedResults.classList.toggle('hidden', viewMode !== 'grouped');
        this.elements.treeResults?.classList.toggle('hidden', viewMode !== 'tree');
        this.renderResults();
    },

    renderResults() {
        if (!this.elements.resultsMasonry || !this.elements.groupedResults) return;

        // Cards are rebuilt for the other layout: their loaded pictures move with them
        const previous = new Map();
        this.elements.resultsContainer.querySelectorAll('.username-result-card').forEach((card) => {
            previous.set(`${card.dataset.siteName}\n${card.dataset.resultUrl}`, card);
        });
        const createCard = (result) => {
            const card = this.createResultCard(result);
            const old = previous.get(`${result.siteName}\n${result.url}`);
            if (old) keepLoadedImages(old, card);
            return card;
        };

        masonryLayout(this.elements.resultsMasonry);
        this.elements.groupedResults.innerHTML = '';

        if (this.viewMode === 'tree') {
            this.renderTree();
        } else if (this.viewMode === 'grouped') {
            Object.keys(this.resultsByCategory)
                .sort()
                .forEach((category) => {
                    const shown = this.resultsByCategory[category].filter((result) => this.shows(result));
                    if (!shown.length) return;
                    const section = this.createGroupedCategory(category);
                    const grid = section.querySelector('.username-category-results');
                    shown.forEach((result) => {
                        masonryAppend(grid, createCard(result));
                    });
                    this.elements.groupedResults.appendChild(section);
                });
            this.filterByCategory(this.activeCategory);
        } else {
            this.results
                .filter((result) => this.shows(result))
                .forEach((result) => {
                    masonryAppend(this.elements.resultsMasonry, createCard(result));
                });
        }
    },

    getGroupedCategory(category) {
        let section = Array.from(this.elements.groupedResults.querySelectorAll('[data-category]')).find(
            (item) => item.dataset.category === category
        );
        if (!section) {
            section = this.createGroupedCategory(category);
            this.elements.groupedResults.appendChild(section);
        }
        return section;
    },

    createGroupedCategory(category) {
        const section = document.createElement('section');
        section.className = 'username-category-section fade-in';
        section.dataset.category = category;
        section.innerHTML = `
            <div class="username-category-heading">
                <h2>${escapeHtml(category)}</h2>
                <span class="category-count">${this.resultsByCategory[category]?.length || 0}</span>
            </div>
            <div class="username-category-results"></div>
        `;
        return section;
    },

    openModal(result) {
        const modal = document.createElement('div');
        modal.className = 'modal-overlay';
        modal.innerHTML = `
            <div class="modal-content">
                <div class="modal-header">
                    <div>
                        <h2 class="text-xl font-bold text-white">${escapeHtml(result.siteName)}</h2>
                        <p class="text-sm text-gray-400 mt-1">Full profile data</p>
                    </div>
                    <button class="close-modal text-gray-400 hover:text-white transition-colors">
                        <i class="fas fa-times text-xl"></i>
                    </button>
                </div>
                <div class="modal-body">
                    <pre class="text-sm text-gray-300 whitespace-pre-wrap break-words" id="modalContent">${this.renderFullProfileData(result.profileData)}</pre>
                </div>
                <div class="modal-footer">
                    <button class="copy-btn bg-purple-600 hover:bg-purple-700 text-white" data-format="json">
                        <i class="fas fa-copy mr-2"></i>Copy as JSON
                    </button>
                    <button class="copy-btn bg-gray-800 hover:bg-gray-700 border border-gray-700 text-white" data-format="text">
                        <i class="fas fa-copy mr-2"></i>Copy as text
                    </button>
                </div>
            </div>
        `;

        document.body.appendChild(modal);

        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                document.body.removeChild(modal);
            }
        });

        modal.querySelector('.close-modal').addEventListener('click', () => {
            document.body.removeChild(modal);
        });

        modal.querySelectorAll('.copy-btn').forEach((btn) => {
            btn.addEventListener('click', () => {
                const format = btn.dataset.format;
                let textToCopy = '';

                if (format === 'json') {
                    textToCopy = JSON.stringify(result.profileData, null, 2);
                } else {
                    textToCopy = this.convertToPlainText(result.profileData);
                }

                navigator.clipboard.writeText(textToCopy).then(() => {
                    const originalHTML = btn.innerHTML;
                    btn.innerHTML = '<i class="fas fa-check mr-2"></i>Copied!';
                    btn.classList.add('success');

                    setTimeout(() => {
                        btn.innerHTML = originalHTML;
                        btn.classList.remove('success');
                    }, 2000);
                });
            });
        });

        const escapeHandler = (e) => {
            if (e.key === 'Escape') {
                document.body.removeChild(modal);
                document.removeEventListener('keydown', escapeHandler);
            }
        };
        document.addEventListener('keydown', escapeHandler);
    },

    convertToPlainText(data, indent = 0) {
        let text = '';
        const spaces = '  '.repeat(indent);

        for (const [key, value] of Object.entries(data)) {
            if (value === null || value === undefined || value === '') continue;

            const formattedKey = key
                .replace(/_/g, ' ')
                .split(' ')
                .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
                .join(' ');

            text += this.renderValue(formattedKey, value, indent);
        }

        return text;
    },
});
