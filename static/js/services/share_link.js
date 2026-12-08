// Share link (/share-link): who shared a link or owns what it points to (GET or POST
// /api/share-link/lookup). The view is result_renderers.js renderShareLink, as in the investigation.
window.currentService = 'share_link';

const shareLinkEls = {
    form: document.getElementById('shareLinkForm'),
    input: document.getElementById('shareLinkInput'),
    submit: document.getElementById('shareLinkSubmit'),
    loading: document.getElementById('shareLinkLoading'),
    result: document.getElementById('shareLinkResult'),
};

function showShareLinks(data) {
    shareLinkEls.result.innerHTML = renderShareLink(data || {});
}

async function lookupShareLinks() {
    const links = [
        ...new Set(
            shareLinkEls.input.value
                .split(/\s+/)
                .map((l) => l.trim())
                .filter(Boolean)
        ),
    ];
    if (!links.length) return;
    shareLinkEls.loading.classList.remove('hidden');
    shareLinkEls.result.innerHTML = '';
    shareLinkEls.submit.disabled = true;
    try {
        const response =
            links.length === 1
                ? await fetch(`/api/share-link/lookup?${new URLSearchParams({ link: links[0] })}`)
                : await fetch('/api/share-link/lookup', {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify({ links }),
                  });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(shareLinkErrorText(data, response.status));
        showShareLinks(data);
    } catch (error) {
        shareLinkEls.result.innerHTML = `<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    } finally {
        shareLinkEls.loading.classList.add('hidden');
        shareLinkEls.submit.disabled = false;
    }
}

function shareLinkErrorText(data, status) {
    if (typeof data.detail === 'string') return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg || '').join(', ');
    return `HTTP ${status}`;
}

window.loadResultIntoView = (data) => {
    const links = Array.isArray(data?.results) ? data.results.map((r) => r.link || r.url) : [data?.link || data?.url];
    shareLinkEls.input.value = links.filter(Boolean).join('\n');
    showShareLinks(data);
};

shareLinkEls.form.addEventListener('submit', (e) => {
    e.preventDefault();
    lookupShareLinks();
});
// Enter looks up; Shift+Enter adds a line for another link
shareLinkEls.input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        lookupShareLinks();
    }
});
