"use strict";

// Presentation after Oscar replaces its basket partial; no cart state or totals.
(() => {
    const page = document.querySelector('.abdeen-basket');
    const content = page?.querySelector('#content_inner');
    if (!content || !window.oscar?.basket) return;
    page.classList.add('is-enhanced');

    const refreshPresentation = (announce = false) => {
        content.querySelectorAll('.abdeen-basket-quantity input').forEach(input => {
            input.readOnly = true;
            input.tabIndex = -1;
        });
        const selection = content.querySelector('[data-basket-count]');
        const bag = document.querySelector('.abdeen-bag-link');
        if (selection && bag) {
            bag.querySelector('.abdeen-bag-count').textContent = selection.dataset.basketCount;
            bag.setAttribute('aria-label', selection.dataset.basketLabel);
            if (announce) page.querySelector('[data-basket-status]').textContent = selection.dataset.basketLabel;
        }
        content.querySelectorAll('[data-basket-image-fallback]').forEach((image) => {
            const fallback = image.dataset.basketImageFallback;
            const useFallback = () => {
                image.removeAttribute('srcset');
                if (image.getAttribute('src') !== fallback) image.src = fallback;
            };
            image.addEventListener('error', useFallback, {once: true});
            if (image.complete && !image.naturalWidth) useFallback();
        });
    };
    content.addEventListener('click', async event => {
        const step = event.target.closest('[data-basket-step]');
        const remove = event.target.closest('#basket_formset [data-behaviours="remove"]');
        if (!step && !remove) return;
        const trigger = step || remove;
        const form = trigger.closest('form');
        event.preventDefault();
        event.stopImmediatePropagation();
        if (content.inert) return;
        const data = new FormData(form);
        if (step) {
            const input = step.parentElement.querySelector('input');
            data.set(input.name, Number(input.value) + Number(step.dataset.basketStep));
        } else {
            data.set(form.querySelector(remove.hash).name, 'on');
        }
        const lineId = trigger.closest('article').querySelector('input[type="hidden"]').value;
        content.inert = true;
        content.setAttribute('aria-busy', 'true');
        const updateError = () => window.oscar.messages.error(
            'Could not confirm your bag update. Refresh the page to check your bag.'
        );
        try {
            const response = await fetch(form.action, {
                method: 'POST', body: data, headers: {'X-Requested-With': 'XMLHttpRequest'},
            });
            if (!response.ok) {
                updateError();
                return;
            }
            window.oscar.basket.submitFormSuccess(await response.json());
            const line = [...content.querySelectorAll('#basket_formset article')].find(row =>
                row.querySelector('input[type="hidden"]').value === lineId);
            content.inert = false;
            const next = line?.querySelector('[data-basket-step="' + step?.dataset.basketStep + '"]:enabled')
                || line?.querySelector('[data-basket-step]:enabled')
                || content.querySelector('.abdeen-basket-product a, .abdeen-basket-checkout');
            next?.focus();
        } catch {
            updateError();
        } finally {
            content.inert = false;
            content.removeAttribute('aria-busy');
        }
    }, true);
    refreshPresentation();
    new MutationObserver(() => refreshPresentation(true)).observe(content, {childList: true});
})();
