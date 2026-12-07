// Country flags: flag-icons' SVGs (MIT, static/vendor/flags), served here so no flag site
// learns which countries are being looked at.
//   countryFlag('UA'), countryFlag('Ukraine') -> a small <img>, '' when it isn't a country
//   countryText('Ukraine') -> the flag and the value as written
import { escapeAttr, escapeHtml } from './dom.js';

const FLAG_CODES = new Set(
    'ad ae af ag ai al am ao aq ar as at au aw ax az ba bb bd be bf bg bh bi bj bl bm bn bo bq br bs bt bv bw by bz ca cc cd cf cg ch ci ck cl cm cn co cp cr cu cv cw cx cy cz de dg dj dk dm do dz ec ee eg eh er es et eu fi fj fk fm fo fr ga gb gd ge gf gg gh gi gl gm gn gp gq gr gs gt gu gw gy hk hm hn hr ht hu ic id ie il im in io iq ir is it je jm jo jp ke kg kh ki km kn kp kr kw ky kz la lb lc li lk lr ls lt lu lv ly ma mc md me mf mg mh mk ml mm mn mo mp mq mr ms mt mu mv mw mx my mz na nc ne nf ng ni nl no np nr nu nz om pa pc pe pf pg ph pk pl pm pn pr ps pt pw py qa re ro rs ru rw sa sb sc sd se sg sh si sj sk sl sm sn so sr ss st sv sx sy sz tc td tf tg th tj tk tl tm tn to tr tt tv tw tz ua ug um un us uy uz va vc ve vg vi vn vu wf ws xk ye yt za zm zw'.split(
        ' '
    )
);

// Other ways sites write a country (English names come from the browser)
const NAME_ALIASES = {
    uk: 'gb',
    'great britain': 'gb',
    england: 'gb',
    usa: 'us',
    'united states of america': 'us',
    america: 'us',
    'russian federation': 'ru',
    russia: 'ru',
    'korea, republic of': 'kr',
    'south korea': 'kr',
    'north korea': 'kp',
    'czech republic': 'cz',
    turkey: 'tr',
    'viet nam': 'vn',
    'iran, islamic republic of': 'ir',
    'moldova, republic of': 'md',
    'taiwan, province of china': 'tw',
    'hong kong sar china': 'hk',
    macedonia: 'mk',
    'ivory coast': 'ci',
    "cote d'ivoire": 'ci',
};

let names = null;

function namesToCodes() {
    if (names) return names;
    names = { ...NAME_ALIASES };
    try {
        const display = new Intl.DisplayNames(['en'], { type: 'region' });
        FLAG_CODES.forEach((code) => {
            const name = display.of(code.toUpperCase());
            if (name && name.toLowerCase() !== code) names[name.toLowerCase()] = code;
        });
    } catch (e) {
        /* an old browser: codes and the aliases only */
    }
    return names;
}

// 'UA', 'ua', 'Ukraine' -> 'ua'; null when it isn't a country with a flag
export function countryCode(value) {
    const text = String(value ?? '')
        .trim()
        .toLowerCase();
    if (!text) return null;
    if (/^[a-z]{2}$/.test(text)) return FLAG_CODES.has(text) ? text : null;
    const code = namesToCodes()[text.replace(/\s+/g, ' ')];
    return code && FLAG_CODES.has(code) ? code : null;
}

function countryName(code) {
    try {
        return new Intl.DisplayNames(['en'], { type: 'region' }).of(code.toUpperCase()) || code.toUpperCase();
    } catch (e) {
        return code.toUpperCase();
    }
}

export function countryFlag(value) {
    const code = countryCode(value);
    if (!code) return '';
    const name = countryName(code);
    return `<img src="/static/vendor/flags/${code}.svg" alt="${escapeAttr(name)}" title="${escapeAttr(name)}" class="country-flag" loading="lazy">`;
}

export function countryText(value) {
    const flag = countryFlag(value);
    return flag ? `<span class="whitespace-nowrap">${flag} ${escapeHtml(value)}</span>` : escapeHtml(value ?? '');
}
