// Username search: reading a found profile (what each field is, how it is shown). Methods of OSINTSearch
// (username.js).

'use strict'; // as in the class these methods belong to

Object.assign(OSINTSearch.prototype, {
    extractKeyInfo(profileData) {
        if (!profileData) return {};

        const info = {
            username: null,
            fullName: null,
            bio: null,
            profileImage: null,
            followers: null,
            following: null,
            posts: null,
            reputation: null,
            createdAt: null,
            lastActive: null,
            verified: null,
            genres: [],
            skills: [],
            country: null,
            gender: null,
            website: null,
            socialLinks: [],
            numericStats: [],
            otherFields: [],
            socialProfiles: {},
        };

        const usernameFields = [
            'username',
            'user_name',
            'userName',
            'disqus_username',
            'imgur_username',
            'name',
            'handle',
            'login',
            'screen_name',
            'screenName',
            'display',
            'nickname',
            'nick',
            'account_name',
        ];
        for (const field of usernameFields) {
            if (profileData[field]) {
                info.username = profileData[field];
                break;
            }
        }
        // A handle has no spaces ("This username already exists" is a site's message;
        // "Drain God" in a name field is a display name, picked up below)
        const handle = String(info.username ?? '')
            .trim()
            .replace(/^@/, '');
        info.username = /^[\w.-]{1,64}$/u.test(handle) ? handle : null;

        const nameFields = [
            'fullname',
            'full_name',
            'fullName',
            'displayName',
            'display_name',
            'realName',
            'real_name',
            'name',
        ];
        for (const field of nameFields) {
            if (profileData[field] && profileData[field] !== info.username) {
                info.fullName = profileData[field];
                break;
            }
        }

        const bioFields = [
            'bio',
            'description',
            'about',
            'aboutMe',
            'about_me',
            'motto',
            'statusMessage',
            'status_message',
            'blurb',
            'note',
            'summary',
            'headline',
            'tagline',
        ];
        for (const field of bioFields) {
            if (profileData[field]) {
                info.bio = profileData[field];
                break;
            }
        }

        const imageFields = [
            'profileImageUrl',
            'profile_image_url',
            'profilePic',
            'profile_pic',
            'image',
            'avatar',
            'avatar_static',
            'avatar_url',
            'icon_img',
            'logo',
            'logoUrl',
            'pic_url',
            'photo',
            'photo_url',
            'picture',
        ];
        for (const field of imageFields) {
            if (profileData[field]) {
                if (typeof profileData[field] === 'object' && profileData[field].url) {
                    info.profileImage = profileData[field].url;
                } else if (typeof profileData[field] === 'string') {
                    info.profileImage = profileData[field];
                }
                if (info.profileImage) break;
            }
        }
        // A site's stand-in picture says nothing about the person
        if (info.profileImage && DEFAULT_PICTURE.test(String(info.profileImage))) info.profileImage = null;

        const bannerFields = [
            'image_bg',
            'banner',
            'banner_url',
            'bannerUrl',
            'banner_image',
            'profile_banner_url',
            'cover',
            'cover_url',
            'coverPhoto',
            'cover_photo',
            'header_image',
            'backgroundPicture',
        ];
        for (const field of bannerFields) {
            const value = profileData[field];
            const url = value && typeof value === 'object' ? value.url : value;
            if (typeof url === 'string' && /^(https?:)?\/\//.test(url) && !DEFAULT_PICTURE.test(url)) {
                info.banner = url;
                break;
            }
        }

        const countryFields = [
            'country',
            'country_code',
            'countryCode',
            'location',
            'city',
            'place',
            'nationality',
            'region',
            'area',
            'locale',
        ];
        for (const field of countryFields) {
            if (profileData[field]) {
                if (typeof profileData[field] === 'object') {
                    info.country = profileData[field].name || profileData[field].code || null;
                } else {
                    info.country = profileData[field];
                }
                if (info.country) break;
            }
        }
        info.country = this.countryName(info.country);

        const genderFields = ['gender', 'genderVerbal', 'gender_verbal', 'sex'];
        for (const field of genderFields) {
            if (profileData[field]) {
                info.gender = profileData[field];
                break;
            }
        }

        const followerFields = [
            'follower_count',
            'followers_count',
            'followersCount',
            'followerCount',
            'followers',
            'subscriber_count',
            'subscribers',
            'fans',
        ];
        for (const field of followerFields) {
            if (profileData[field] !== undefined && profileData[field] !== null) {
                info.followers = parseInt(profileData[field]);
                break;
            }
        }
        if (profileData.counters && profileData.counters.followers !== undefined) {
            info.followers = parseInt(profileData.counters.followers);
        }
        if (profileData.stats && profileData.stats.followers) {
            if (typeof profileData.stats.followers === 'object' && profileData.stats.followers.value !== undefined) {
                info.followers = parseInt(profileData.stats.followers.value);
            } else {
                info.followers = parseInt(profileData.stats.followers);
            }
        }

        const followingFields = [
            'following_count',
            'follows_count',
            'followsCount',
            'followingCount',
            'following',
            'followeeCount',
            'followees',
            'subscriptions',
        ];
        for (const field of followingFields) {
            if (profileData[field] !== undefined && profileData[field] !== null) {
                info.following = parseInt(profileData[field]);
                break;
            }
        }
        if (profileData.counters && profileData.counters.following !== undefined) {
            info.following = parseInt(profileData.counters.following);
        }
        if (profileData.stats && profileData.stats.following) {
            if (typeof profileData.stats.following === 'object' && profileData.stats.following.value !== undefined) {
                info.following = parseInt(profileData.stats.following.value);
            } else {
                info.following = parseInt(profileData.stats.following);
            }
        }

        const postsFields = [
            'posts',
            'post_count',
            'postCount',
            'statuses_count',
            'statusesCount',
            'tweets',
            'updates',
            'contributions',
            'cloudcast_count',
            'videos',
            'photos',
        ];
        for (const field of postsFields) {
            if (profileData[field] !== undefined && profileData[field] !== null) {
                info.posts = parseInt(profileData[field]);
                break;
            }
        }
        if (profileData.counters && profileData.counters.posts !== undefined) {
            info.posts = parseInt(profileData.counters.posts);
        }

        const reputationFields = ['reputation', 'karma', 'total_karma', 'points', 'score', 'rating'];
        for (const field of reputationFields) {
            if (profileData[field] !== undefined && profileData[field] !== null) {
                info.reputation = parseInt(profileData[field]);
                break;
            }
        }
        if (profileData.data && profileData.data.total_karma !== undefined) {
            info.reputation = parseInt(profileData.data.total_karma);
        }

        const dateFields = [
            'created_at',
            'createdAt',
            'createdOn',
            'created',
            'memberSince',
            'member_since',
            'createdDate',
            'created_date',
            'joined',
            'joinedAt',
            'joined_at',
            'registered',
            'signup_date',
        ];
        for (const field of dateFields) {
            if (profileData[field]) {
                const date = this.toDate(profileData[field]);
                if (date) {
                    info.createdDate = date;
                    break;
                }
            }
        }
        if (profileData.data && profileData.data.created_utc) {
            info.createdDate = this.toDate(Number(profileData.data.created_utc)) || info.createdDate;
        }
        info.createdAt = info.createdDate ? this.formatDay(info.createdDate) : null;

        const lastActiveFields = [
            'latest_activity_at',
            'last_activity_at',
            'lastActivityAt',
            'last_active',
            'lastActive',
            'last_seen',
            'lastSeen',
            'updated_at',
            'updatedAt',
            'last_login',
            'lastLogin',
            'last_online',
            'lastOnline',
            'lastOnlineAt',
            'online_at',
        ];
        for (const field of lastActiveFields) {
            if (profileData[field]) {
                const date = this.toDate(profileData[field]);
                if (date) {
                    info.lastActiveDate = date;
                    break;
                }
            }
        }
        info.lastActive = info.lastActiveDate ? this.formatDay(info.lastActiveDate) : null;

        const verifiedFields = [
            'verified',
            'isVerified',
            'is_verified',
            'is_twitter_verified',
            'verified_account',
            'badge',
        ];
        for (const field of verifiedFields) {
            if (
                profileData[field] === true ||
                profileData[field] === 'True' ||
                profileData[field] === 'true' ||
                profileData[field] === 1
            ) {
                info.verified = true;
                break;
            }
        }

        const websiteFields = ['website', 'url', 'homepage', 'blog', 'site', 'web'];
        for (const field of websiteFields) {
            if (profileData[field] && typeof profileData[field] === 'string' && profileData[field].startsWith('http')) {
                info.website = profileData[field];
                break;
            }
        }

        const socialFields = ['social_links', 'socialLinks', 'links', 'urls'];
        for (const field of socialFields) {
            if (profileData[field]) {
                if (Array.isArray(profileData[field])) {
                    info.socialLinks = profileData[field].filter(
                        (link) => typeof link === 'string' && link.startsWith('http')
                    );
                } else if (typeof profileData[field] === 'object') {
                    info.socialLinks = Object.values(profileData[field]).filter(
                        (link) => typeof link === 'string' && link.startsWith('http')
                    );
                }
                if (info.socialLinks.length > 0) break;
            }
        }

        const socialPlatforms = [
            'youtube',
            'twitter',
            'twitch',
            'instagram',
            'facebook',
            'tiktok',
            'snapchat',
            'linkedin',
            'github',
            'gitlab',
        ];
        for (const platform of socialPlatforms) {
            if (profileData[platform] && profileData[platform] !== null) {
                info.socialProfiles[platform] = profileData[platform];
            }
        }

        const alreadyCaptured = ['followers', 'following', 'posts', 'reputation'];
        const skipFields = [
            ...usernameFields,
            ...nameFields,
            ...bioFields,
            ...imageFields,
            ...countryFields,
            ...genderFields,
            ...followerFields,
            ...followingFields,
            ...postsFields,
            ...reputationFields,
            ...dateFields,
            ...lastActiveFields,
            ...verifiedFields,
            ...websiteFields,
            ...socialFields,
            ...socialPlatforms,
            ...bannerFields,
            'data',
            'counters',
            'stats',
            'picture',
            'backgroundPicture',
            'links',
            // How the data was read, not what it says
            '_extractor',
            'extracted_from',
        ];
        // A page's own title next to OpenGraph data repeats the site's name, not the person's
        if (profileData.extracted_from) skipFields.push('title');

        for (const [key, value] of Object.entries(profileData)) {
            if (skipFields.includes(key) || typeof value === 'object') continue;
            if (/is_?default/i.test(key)) continue; // "default picture: yes" and the like

            // Counts often come as text ("4"): still counts
            const count = typeof value === 'string' && /^\d+$/.test(value.trim()) && this.shouldCompactNumber(key);
            if ((typeof value === 'number' || count) && !alreadyCaptured.includes(key)) {
                const formattedKey = this.formatFieldLabel(key);

                if (this.shouldCompactNumber(key)) {
                    info.numericStats.push({ key: formattedKey, rawKey: key, value: Number(value) });
                } else {
                    info.otherFields.push({ key: formattedKey, rawKey: key, value: value });
                }
            } else if (
                (typeof value === 'string' || typeof value === 'boolean') &&
                !key.toLowerCase().includes('id') &&
                !key.toLowerCase().includes('color') &&
                !key.toLowerCase().includes('col') &&
                value !== '' &&
                value !== null
            ) {
                info.otherFields.push({ key: this.formatFieldLabel(key), rawKey: key, value: value });
            }
        }

        return info;
    },

    formatFieldLabel(key) {
        return String(key)
            .replace(/([A-Z])/g, ' $1')
            .replace(/_/g, ' ')
            .trim()
            .split(' ')
            .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
            .join(' ');
    },

    normalizeFieldKey(key) {
        return String(key)
            .replace(/([a-z])([A-Z])/g, '$1_$2')
            .replace(/[\s-]+/g, '_')
            .toLowerCase();
    },

    isDateLikeField(key) {
        const normalized = this.normalizeFieldKey(key);
        return /(date|time|timestamp|created|joined|registered|updated|active|seen|online|login|last_online|member_since)/.test(
            normalized
        );
    },

    isIdentifierField(key) {
        const normalized = this.normalizeFieldKey(key);
        return (
            /(^|_)(id|uid|uuid|guid|sid)$/.test(normalized) ||
            /(user_id|userid|player_id|playerid|account_id|accountid|profile_id|profileid|steam_id|steamid|member_id|memberid)/.test(
                normalized
            )
        );
    },

    shouldCompactNumber(key) {
        const normalized = this.normalizeFieldKey(key);

        if (this.isIdentifierField(normalized) || this.isDateLikeField(normalized)) return false;
        if (/(rank|level|tier|xp|experience|year|age|percent|percentage|ratio)/.test(normalized)) return false;

        return /(count|total|followers?|following|followees?|subscribers?|subscriptions?|fans?|posts?|statuses?|tweets?|updates?|contributions?|videos?|photos?|views?|likes?|comments?|reputation|karma|points|score|rating)/.test(
            normalized
        );
    },

    formatFieldValue(key, value, options = {}) {
        if (value === null || value === undefined) return '';

        if (typeof value === 'boolean') {
            return value ? 'Yes' : 'No';
        }

        if (typeof value === 'number') {
            if (this.isDateLikeField(key)) {
                const date = this.parseDate(value);
                if (date) return date;
            }

            if (options.compactCounts && this.shouldCompactNumber(key)) {
                return this.formatNumber(value);
            }

            return this.formatPlainNumber(value);
        }

        if (typeof value === 'string') {
            const trimmed = value.trim();
            const numericValue = Number(trimmed);
            const isNumericString = trimmed !== '' && Number.isFinite(numericValue);

            if (isNumericString && this.isDateLikeField(key)) {
                const date = this.parseDate(numericValue);
                if (date) return date;
            }

            if (isNumericString && !this.isIdentifierField(key)) {
                return this.formatPlainNumber(numericValue);
            }
        }

        return String(value);
    },

    // A Date from what sites send: ISO, "2020-12-23 01:50:14 UTC", "...49.477000+00:00",
    // RFC 2822, or unix seconds / milliseconds. Null for anything else, and for 0 or
    // placeholder dates (before 1990).
    toDate(value) {
        if (value === null || value === undefined || value === '' || typeof value === 'boolean') return null;
        let date;
        const text = String(value).trim();
        if (typeof value === 'number' || /^\d{9,13}$/.test(text)) {
            const n = Number(value);
            date = new Date(n > 1e11 ? n : n * 1000);
        } else {
            const iso = text
                .replace(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/, '$1T$2')
                .replace(/(\.\d{3})\d+/, '$1')
                .replace(/\s*UTC$/i, 'Z')
                .replace(/\s+([+-]\d{2}:?\d{2})$/, '$1');
            date = new Date(iso);
            if (isNaN(date.getTime())) date = new Date(text);
        }
        if (isNaN(date.getTime())) return null;
        const year = date.getFullYear();
        return year >= 1990 && year <= new Date().getFullYear() + 1 ? date : null;
    },

    formatDay(date) {
        return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
    },

    parseDate(value) {
        const date = this.toDate(value);
        return date ? this.formatDay(date) : null;
    },

    // "US" -> "United States"; anything else as it is
    countryName(value) {
        if (!value) return null;
        const text = String(value).trim();
        if (/^[A-Za-z]{2}$/.test(text)) {
            try {
                return new Intl.DisplayNames(undefined, { type: 'region' }).of(text.toUpperCase()) || text;
            } catch (error) {
                return text;
            }
        }
        return text;
    },

    formatNumber(num) {
        if (num === null || num === undefined) return '0';
        if (num >= 1000000) return (num / 1000000).toFixed(1) + 'M';
        if (num >= 1000) return (num / 1000).toFixed(1) + 'K';
        return num.toString();
    },

    formatPlainNumber(num) {
        if (num === null || num === undefined) return '';
        return new Intl.NumberFormat(undefined, {
            maximumFractionDigits: Number.isInteger(num) ? 0 : 2,
        }).format(num);
    },

    renderFullProfileData(profileData) {
        if (!profileData || Object.keys(profileData).length === 0) return '';

        let html = '<div class="text-xs text-gray-400 mb-2 font-semibold">Full profile data:</div>';

        for (const [key, value] of Object.entries(profileData)) {
            if (value === null || value === undefined || value === '') continue;

            const formattedKey = key
                .replace(/_/g, ' ')
                .split(' ')
                .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
                .join(' ');

            html += this.renderValue(formattedKey, value);
        }

        return html;
    },

    renderValue(key, value, indent = 0) {
        const indentClass = indent > 0 ? `ml-${indent * 4}` : '';
        let html = '';

        if (value === null || value === undefined || value === '') {
            return '';
        }

        if (Array.isArray(value)) {
            if (value.length === 0) return '';

            html += `
                <div class="${indentClass} mb-2">
                    <span class="text-gray-400 text-sm font-medium">${escapeHtml(key)}:</span>
            `;

            value.forEach((item, index) => {
                if (typeof item === 'object' && item !== null) {
                    html += `<div class="ml-4 mt-1 p-2 bg-gray-800/50 rounded border border-gray-700">`;
                    for (const [subKey, subValue] of Object.entries(item)) {
                        html += this.renderValue(subKey, subValue, indent + 1);
                    }
                    html += `</div>`;
                } else {
                    html += `<div class="ml-4 text-white text-sm">${pivotField(key, item)}</div>`;
                }
            });

            html += `</div>`;
            return html;
        }

        if (typeof value === 'object' && value !== null) {
            const entries = Object.entries(value);
            if (entries.length === 0) return '';

            html += `
                <div class="${indentClass} mb-2">
                    <span class="text-gray-400 text-sm font-medium">${escapeHtml(key)}:</span>
                    <div class="ml-4 mt-1 p-2 bg-gray-800/50 rounded border border-gray-700">
            `;

            for (const [subKey, subValue] of entries) {
                html += this.renderValue(subKey, subValue, indent + 1);
            }

            html += `</div></div>`;
            return html;
        }

        if (typeof value === 'string' && (value.startsWith('http://') || value.startsWith('https://'))) {
            return `
                <div class="${indentClass} flex justify-between items-start gap-4 mb-2">
                    <span class="text-gray-400 text-sm whitespace-nowrap">${escapeHtml(key)}</span>
                    <a href="${escapeHtml(safeUrl(value))}" target="_blank" rel="noopener noreferrer" class="text-purple-400 hover:text-purple-300 hover:underline text-sm text-right break-all">${escapeHtml(this.truncateUrl(value))}</a>
                </div>
            `;
        }

        if (typeof value === 'boolean' || value === 'True' || value === 'False') {
            const boolValue = value === true || value === 'True';
            return `
                <div class="${indentClass} flex justify-between items-start gap-4 mb-2">
                    <span class="text-gray-400 text-sm whitespace-nowrap">${escapeHtml(key)}</span>
                    <span class="px-2 py-0.5 rounded ${boolValue ? 'bg-green-900 text-green-300' : 'bg-red-900 text-red-300'} text-xs">${boolValue ? 'Yes' : 'No'}</span>
                </div>
            `;
        }

        if (
            typeof value === 'string' &&
            (value.match(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/) || value.match(/^\d{4}-\d{2}-\d{2}/))
        ) {
            const date = new Date(value);
            if (!isNaN(date.getTime())) {
                const formattedValue =
                    fmtDate(date) +
                    (value.includes('T') ? ' ' + date.toLocaleTimeString([], { timeStyle: 'short' }) : '');
                return `
                    <div class="${indentClass} flex justify-between items-start gap-4 mb-2">
                        <span class="text-gray-400 text-sm whitespace-nowrap">${escapeHtml(key)}</span>
                        <span class="text-white text-sm text-right">${escapeHtml(formattedValue)}</span>
                    </div>
                `;
            }
        }

        return `
            <div class="${indentClass} flex justify-between items-start gap-4 mb-2">
                <span class="text-gray-400 text-sm whitespace-nowrap">${escapeHtml(key)}</span>
                <span class="text-white text-sm text-right break-words">${pivotField(key, value)}</span>
            </div>
        `;
    },

    truncateUrl(url) {
        if (url.length <= 40) return url;
        return url.substring(0, 37) + '...';
    },

    getTimeAgo(timestamp) {
        const now = new Date();
        const time = new Date(timestamp);
        const diffInSeconds = Math.floor((now - time) / 1000);

        if (diffInSeconds < 60) return 'Just now';
        if (diffInSeconds < 3600) return `${Math.floor(diffInSeconds / 60)}m ago`;
        if (diffInSeconds < 86400) return `${Math.floor(diffInSeconds / 3600)}h ago`;
        return fmtDate(time);
    },
});
