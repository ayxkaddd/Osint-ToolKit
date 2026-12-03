// Icons are Font Awesome 6 Free (static/vendor/fontawesome): <i class="fas fa-<name>">, or
// fab for brands. faIcon(name) gives those classes for a name that comes from data (a
// module, a plugin's `icon:`, a table): plugins written before the switch name Lucide
// icons, which map to the closest Font Awesome one here.

const LUCIDE_TO_FA = {
    'alert-circle': 'circle-exclamation',
    'alert-triangle': 'triangle-exclamation',
    'at-sign': 'at',
    'building-2': 'building',
    'calendar-range': 'calendar-days',
    'check-check': 'check-double',
    'check-circle': 'circle-check',
    'check-circle-2': 'circle-check',
    'chevrons-up-down': 'sort',
    'circle-alert': 'circle-exclamation',
    'circle-user-round': 'circle-user',
    'circle-x': 'circle-xmark',
    'code-2': 'code',
    'corner-down-right': 'turn-down',
    'external-link': 'arrow-up-right-from-square',
    'eye-off': 'eye-slash',
    'file-badge': 'certificate',
    'file-check': 'clipboard-check',
    'file-text': 'file-lines',
    'fold-horizontal': 'compress',
    'folder-input': 'file-import',
    'gamepad-2': 'gamepad',
    'git-branch': 'code-branch',
    'git-commit': 'code-commit',
    'git-fork': 'code-fork',
    'image-plus': 'image',
    'key-round': 'key',
    'layout-grid': 'table-cells-large',
    'loader-2': 'spinner',
    'mail-check': 'envelope-open',
    'map-pin': 'location-dot',
    'maximize-2': 'expand',
    'message-circle': 'comment',
    'message-square': 'message',
    'message-square-quote': 'comment-dots',
    'minimize-2': 'compress',
    'pie-chart': 'chart-pie',
    'radio-tower': 'tower-broadcast',
    'redo-2': 'rotate-right',
    'refresh-cw': 'arrows-rotate',
    'scan-face': 'face-smile',
    send: 'paper-plane',
    'share-2': 'share-nodes',
    'shield-alert': 'shield',
    'shield-check': 'certificate',
    'sliders-horizontal': 'sliders',
    smartphone: 'mobile-screen-button',
    'sticky-note': 'note-sticky',
    'trash-2': 'trash-can',
    'triangle-alert': 'triangle-exclamation',
    type: 'font',
    'undo-2': 'rotate-left',
    'unfold-horizontal': 'expand',
    'upload-cloud': 'cloud-arrow-up',
    'user-round': 'user',
    'zoom-in': 'magnifying-glass-plus',
    'zoom-out': 'magnifying-glass-minus',
    cake: 'cake-candles',
    contact: 'address-book',
    crosshair: 'crosshairs',
    edit: 'pen-to-square',
    hash: 'hashtag',
    history: 'clock-rotate-left',
    info: 'circle-info',
    layers: 'layer-group',
    loader: 'spinner',
    mail: 'envelope',
    network: 'network-wired',
    package: 'box',
    puzzle: 'puzzle-piece',
    radio: 'tower-broadcast',
    scan: 'expand',
    search: 'magnifying-glass',
    send: 'paper-plane',
    smartphone: 'mobile-screen-button',
    sparkles: 'wand-magic-sparkles',
    spline: 'bezier-curve',
    text: 'font',
    type: 'font',
    unlink: 'link-slash',
    x: 'xmark',
};

const BRANDS = new Set(
    `
    42-group 500px accessible-icon accusoft adn adversal affiliatetheme airbnb algolia alipay amazon amazon-pay
    amilia android angellist angrycreative angular app-store app-store-ios apper apple apple-pay artstation
    asymmetrik atlassian audible autoprefixer avianex aviato aws bandcamp battle-net behance behance-square
    bilibili bimobject bitbucket bitcoin bity black-tie blackberry blogger blogger-b bluetooth bluetooth-b
    bootstrap bots btc buffer buromobelexperte buy-n-large buysellads canadian-maple-leaf cc-amazon-pay cc-amex
    cc-apple-pay cc-diners-club cc-discover cc-jcb cc-mastercard cc-paypal cc-stripe cc-visa centercode centos
    chrome chromecast cloudflare cloudscale cloudsmith cloudversify cmplid codepen codiepie confluence
    connectdevelop contao cotton-bureau cpanel creative-commons creative-commons-by creative-commons-nc
    creative-commons-nc-eu creative-commons-nc-jp creative-commons-nd creative-commons-pd creative-commons-pd-
    alt creative-commons-remix creative-commons-sa creative-commons-sampling creative-commons-sampling-plus
    creative-commons-share creative-commons-zero critical-role css3 css3-alt cuttlefish d-and-d d-and-d-beyond
    dailymotion dashcube deezer delicious deploydog deskpro dev deviantart dhl diaspora digg digital-ocean
    discord discourse dochub docker draft2digital dribbble dribbble-square dropbox drupal dyalog earlybirds ebay
    edge edge-legacy elementor ello ember empire envira erlang ethereum etsy evernote expeditedssl facebook
    facebook-f facebook-messenger facebook-square fantasy-flight-games fedex fedora figma firefox firefox-
    browser first-order first-order-alt firstdraft flickr flipboard fly font-awesome fonticons fonticons-fi
    fort-awesome fort-awesome-alt forumbee foursquare free-code-camp freebsd fulcrum galactic-republic galactic-
    senate get-pocket gg gg-circle git git-alt git-square github github-alt github-square gitkraken gitlab
    gitter glide glide-g gofore golang goodreads goodreads-g google google-drive google-pay google-play google-
    plus google-plus-g google-plus-square google-wallet gratipay grav gripfire grunt guilded gulp hacker-news
    hacker-news-square hackerrank hashnode hips hire-a-helper hive hooli hornbill hotjar houzz html5 hubspot
    ideal imdb instagram instagram-square instalod intercom internet-explorer invision ioxhost itch-io itunes
    itunes-note java jedi-order jenkins jira joget joomla js js-square jsfiddle kaggle keybase keycdn
    kickstarter kickstarter-k korvue laravel lastfm lastfm-square leanpub less line linkedin linkedin-in linode
    linux lyft magento mailchimp mandalorian markdown mastodon maxcdn mdb medapps medium medrt meetup megaport
    mendeley microblog microsoft mix mixcloud mixer mizuni modx monero napster neos nimblr node node-js npm ns8
    nutritionix octopus-deploy odnoklassniki odnoklassniki-square old-republic opencart openid opera optin-
    monster orcid osi padlet page4 pagelines palfed patreon paypal perbyte periscope phabricator phoenix-
    framework phoenix-squadron php pied-piper pied-piper-alt pied-piper-hat pied-piper-pp pied-piper-square
    pinterest pinterest-p pinterest-square pix playstation product-hunt pushed python qq quinscape quora
    r-project raspberry-pi ravelry react reacteurope readme rebel red-river reddit reddit-alien reddit-square
    redhat renren replyd researchgate resolving rev rocketchat rockrms rust safari salesforce sass schlix scribd
    searchengin sellcast sellsy servicestack shirtsinbulk shopify shopware simplybuilt sistrix sith sitrox
    sketch skyatlas skype slack slideshare snapchat snapchat-square soundcloud sourcetree speakap speaker-deck
    spotify square-font-awesome square-font-awesome-stroke squarespace stack-exchange stack-overflow stackpath
    staylinked steam steam-square steam-symbol sticker-mule strava stripe stripe-s studiovinari stumbleupon
    stumbleupon-circle superpowers supple suse swift symfony teamspeak telegram tencent-weibo the-red-yeti
    themeco themeisle think-peaks tiktok trade-federation trello tumblr tumblr-square twitch twitter twitter-
    square typo3 uber ubuntu uikit umbraco uncharted uniregistry unity unsplash untappd ups usb usps ussunnah
    vaadin viacoin viadeo viadeo-square viber vimeo vimeo-square vimeo-v vine vk vnv vuejs watchman-monitoring
    waze weebly weibo weixin whatsapp whatsapp-square whmcs wikipedia-w windows wirsindhandwerk wix wizards-of-
    the-coast wodu wolf-pack-battalion wordpress wordpress-simple wpbeginner wpexplorer wpforms wpressr xbox
    xing xing-square y-combinator yahoo yammer yandex yandex-international yarn yelp yoast youtube youtube-
    square zhihu font-awesome-alt font-awesome-flag font-awesome-logo-full innosoft medium-m slack-hash
    snapchat-ghost telegram-plane wsh
`
        .trim()
        .split(/\s+/)
);

// An icon name, Font Awesome or Lucide, as a Font Awesome name ("circle" if it isn't one)
export function faName(name) {
    const n = String(name || '')
        .trim()
        .toLowerCase()
        .replace(/^fa[srb]?\s+/, '')
        .replace(/^fa-/, '');
    if (!/^[a-z0-9-]+$/.test(n)) return 'circle';
    return LUCIDE_TO_FA[n] || n;
}

// The classes of an <i> that shows it
export function faIcon(name) {
    const n = faName(name);
    return `${BRANDS.has(n) ? 'fab' : 'fas'} fa-${n}`;
}
