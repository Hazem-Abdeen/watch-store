// Enhance native forms without changing their submitted fields or button values.
(() => {
    const account = document.querySelector('.account-studio');
    if (!account) return;

    for (const input of account.querySelectorAll('input[type="password"]')) {
        const wrapper = document.createElement('div');
        wrapper.className = 'account-password';
        input.before(wrapper);
        const toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.innerHTML = `
            <svg aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none"
                 stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
                <path d="M2 12Q12 -3 22 12Q12 27 2 12Z"/>
                <circle cx="12" cy="12" r="3"/>
                <path class="eye-slash" d="M3 3L21 21"/>
            </svg>`;
        const fieldName = input.labels[0]?.textContent.trim() || 'password';
        toggle.setAttribute('aria-label', 'Show ' + fieldName);
        toggle.setAttribute('aria-controls', input.id);
        wrapper.append(input, toggle);
        toggle.addEventListener('click', () => {
            const reveal = input.type === 'password';
            input.type = reveal ? 'text' : 'password';
            toggle.setAttribute('aria-label', (reveal ? 'Hide ' : 'Show ') + fieldName);
        });
    }

    account.addEventListener('submit', event => {
        if (event.defaultPrevented) return;
        const form = event.target;
        if (form.getAttribute('aria-busy') === 'true') {
            event.preventDefault();
            return;
        }
        form.setAttribute('aria-busy', 'true');
        if (event.submitter) event.submitter.classList.add('account-pending');
    });
    window.addEventListener('pageshow', () => {
        account.querySelectorAll('form[aria-busy]').forEach(form => form.removeAttribute('aria-busy'));
        account.querySelectorAll('.account-pending').forEach(button => button.classList.remove('account-pending'));
    });
})();
