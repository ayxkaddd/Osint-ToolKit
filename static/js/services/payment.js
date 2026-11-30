// Payment link (/payment): who a payment link pays, without paying (GET /api/payment/link).
// The view is result_renderers.js renderPaymentLink, as in the investigation.
window.currentService = 'payment_link';

const paymentEls = {
    form: document.getElementById('paymentForm'),
    input: document.getElementById('paymentInput'),
    sumupEmail: document.getElementById('paymentSumupEmail'),
    submit: document.getElementById('paymentSubmit'),
    loading: document.getElementById('paymentLoading'),
    result: document.getElementById('paymentResult'),
};

function showPayment(data) {
    paymentEls.result.innerHTML = renderPaymentLink(data || {});
    window.refreshIcons?.();
}

async function lookupPayment() {
    const link = paymentEls.input.value.trim();
    if (!link) return;
    paymentEls.loading.classList.remove('hidden');
    paymentEls.result.innerHTML = '';
    paymentEls.submit.disabled = true;
    try {
        const params = new URLSearchParams({ link });
        if (paymentEls.sumupEmail.checked) params.set('sumup_email', 'true');
        const response = await fetch(`/api/payment/link?${params}`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        showPayment(data);
    } catch (error) {
        paymentEls.result.innerHTML = `<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    } finally {
        paymentEls.loading.classList.add('hidden');
        paymentEls.submit.disabled = false;
    }
}

window.loadResultIntoView = (data) => {
    if (data && data.link) paymentEls.input.value = data.link;
    showPayment(data);
};

paymentEls.form.addEventListener('submit', (e) => {
    e.preventDefault();
    lookupPayment();
});
