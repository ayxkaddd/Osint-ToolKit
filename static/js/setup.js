// First start (setup.html): create the login, then sign in with it
const setupForm = document.getElementById('setupForm');
const setupButton = document.getElementById('setupButton');
const passwordInput = document.getElementById('password');
const showButton = document.getElementById('showPassword');

function showError(message) {
    const line = document.getElementById('errorMessage');
    line.textContent = message;
    line.classList.toggle('hidden', !message);
}

showButton.addEventListener('click', () => {
    const show = passwordInput.type === 'password';
    passwordInput.type = show ? 'text' : 'password';
    showButton.textContent = show ? 'Hide' : 'Show';
    showButton.setAttribute('aria-pressed', String(show));
});

setupForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    showError('');
    setupButton.disabled = true;
    setupButton.textContent = 'Creating…';
    const email = document.getElementById('email').value.trim();
    const password = passwordInput.value;
    try {
        const response = await fetch('/setup/admin', { method: 'POST', body: new FormData(setupForm) });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            showError(typeof data.detail === 'string' ? data.detail : 'The login could not be created.');
            return;
        }
        const login = await fetch('/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password }),
        }).catch(() => null);
        // made but not signed in: the sign-in page
        window.location.href = login?.ok ? '/dashboard' : '/';
    } catch {
        showError('Could not reach the server.');
    } finally {
        setupButton.disabled = false;
        setupButton.textContent = 'Create and start';
    }
});
