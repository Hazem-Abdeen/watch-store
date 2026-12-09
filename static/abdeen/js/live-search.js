document.querySelectorAll('[data-suggestions-url]').forEach((panel) => {
    const form = panel.querySelector('form');
    const input = form.elements.q;
    const clear = panel.querySelector('[data-search-clear]');
    const close = panel.querySelector('[data-search-close]');
    const status = panel.querySelector('[role="status"]');
    const list = panel.querySelector('[role="listbox"]');
    const all = panel.querySelector('.abdeen-search-all');
    const surface = panel.querySelector('.abdeen-search-panel');
    let timer;
    let request;
    let active;

    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-controls', list.id);
    input.setAttribute('aria-expanded', 'false');
    close.hidden = false;

    function announce(message, screenReaderOnly = false) {
        status.classList.toggle('tw:sr-only', screenReaderOnly);
        status.textContent = message;
    }

    function resetResults() {
        clearTimeout(timer);
        request?.abort();
        active = null;
        input.removeAttribute('aria-activedescendant');
        input.setAttribute('aria-expanded', 'false');
        list.replaceChildren();
        list.hidden = true;
    }

    async function load(query) {
        const controller = new AbortController();
        request = controller;
        const url = new URL(panel.dataset.suggestionsUrl, location.origin);
        url.searchParams.set('q', query);
        announce('Searching…');
        const html = await fetch(url, {signal: controller.signal})
            .then(response => response.ok ? response.text() : null)
            .catch(() => null);
        if (controller.signal.aborted || !panel.open) return;
        if (html === null) {
            announce('Suggestions are unavailable. View all results to continue.');
            return;
        }
        // Django renders and escapes each row using the catalogue price template.
        list.innerHTML = html;
        const count = list.childElementCount;
        list.hidden = !count;
        input.setAttribute('aria-expanded', String(count > 0));
        if (count) {
            announce(count === 1 ? '1 product suggested.' : count + ' products suggested.', true);
        } else {
            announce('No results found.');
        }
    }

    function search() {
        resetResults();
        const query = input.value.trim();
        clear.hidden = !input.value;
        all.hidden = !panel.open || query.length < 2;
        if (all.hidden) {
            announce(panel.open && query ? 'Type one more character to search.' : '');
            return;
        }
        const url = new URL(form.action);
        url.searchParams.set('q', query);
        all.href = url.href;
        announce('');
        timer = setTimeout(() => load(query), 300);
    }

    input.addEventListener('input', search);
    form.addEventListener('submit', () => {
        clearTimeout(timer);
        request?.abort();
    });
    // Mobile keyboards can reduce the visual viewport without changing 100dvh.
    const viewport = window.visualViewport;
    function fitPanel() {
        if (!viewport || !panel.open) return;
        const available = viewport.offsetTop + viewport.height - surface.getBoundingClientRect().top;
        surface.style.setProperty('--search-available-height', Math.max(0, available) + 'px');
    }
    viewport?.addEventListener('resize', fitPanel);
    panel.addEventListener('toggle', () => {
        fitPanel();
        search();
    });
    clear.addEventListener('click', () => {
        input.value = '';
        input.focus();
        search();
    });
    close.addEventListener('click', () => {
        panel.open = false;
        panel.querySelector('summary').focus();
    });
    list.addEventListener('error', (event) => {
        const image = event.target;
        if (image.dataset?.imageFallback) {
            image.removeAttribute('srcset');
            image.src = image.dataset.imageFallback;
            delete image.dataset.imageFallback;
        }
    }, true);

    input.addEventListener('keydown', (event) => {
        if (event.isComposing || list.hidden) return;
        if (event.key === 'Enter' && active) {
            event.preventDefault();
            active.click();
            return;
        }
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        const options = Array.from(list.querySelectorAll('[role="option"]'));
        const step = event.key === 'ArrowDown' ? 1 : -1;
        let index = options.indexOf(active);
        if (index < 0 && step < 0) index = 0;
        active?.setAttribute('aria-selected', 'false');
        active = options[(index + step + options.length) % options.length];
        active.setAttribute('aria-selected', 'true');
        input.setAttribute('aria-activedescendant', active.id);
        active.scrollIntoView({block: 'nearest'});
    });
});
