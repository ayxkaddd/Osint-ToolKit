// Website contacts (/website): who runs a site, from its own pages (GET /api/website/contacts).
// The view is result_renderers.js renderWebsiteContacts, as in the investigation.
window.currentService = 'website';

const websiteEls = {
    form: document.getElementById('websiteForm'),
    input: document.getElementById('websiteInput'),
    submit: document.getElementById('websiteSubmit'),
    loading: document.getElementById('websiteLoading'),
    result: document.getElementById('websiteResult'),
};

function showWebsite(data) {
    websiteEls.result.innerHTML = renderWebsiteContacts(data || {});
    window.refreshIcons?.();
}

async function lookupWebsite() {
    const domain = websiteEls.input.value.trim();
    if (!domain) return;
    websiteEls.loading.classList.remove('hidden');
    websiteEls.result.innerHTML = '';
    websiteEls.submit.disabled = true;
    try {
        const response = await fetch(`/api/website/contacts?domain=${encodeURIComponent(domain)}`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        showWebsite(data);
    } catch (error) {
        websiteEls.result.innerHTML = `<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    } finally {
        websiteEls.loading.classList.add('hidden');
        websiteEls.submit.disabled = false;
    }
}

window.loadResultIntoView = (data) => {
    if (data && data.domain) websiteEls.input.value = data.domain;
    showWebsite(data);
};

websiteEls.form.addEventListener('submit', (e) => {
    e.preventDefault();
    lookupWebsite();
});
