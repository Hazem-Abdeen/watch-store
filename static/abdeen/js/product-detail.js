"use strict";

// Native details/summary remains keyboard-operable even without JavaScript.
document.querySelectorAll('[data-specifications]').forEach((disclosure) => {
    const summary = disclosure.querySelector('summary');
    const sync = () => summary.setAttribute('aria-expanded', String(disclosure.open));
    disclosure.addEventListener('toggle', sync);
    sync();
});

// Enhance Oscar's number input only. Its form owns quantity, options, CSRF,
// basket totals and stock validation; inventory counts are never sent to JS.
document.querySelectorAll('[data-detail-quantity]').forEach((control) => {
    const input = control.querySelector('input[type="number"]');
    if (!input) return;
    const buttons = [...control.querySelectorAll('[data-quantity-step]')];
    const sync = () => {
        const value = input.valueAsNumber;
        buttons.forEach((button) => {
            const decreasing = Number(button.dataset.quantityStep) < 0;
            button.disabled = input.disabled || input.readOnly || (Number.isFinite(value) &&
                (decreasing ? input.min !== '' && value <= Number(input.min)
                    : input.max !== '' && value >= Number(input.max)));
        });
    };
    buttons.forEach((button) => {
        button.hidden = false;
        button.addEventListener('click', () => {
            if (Number(button.dataset.quantityStep) < 0) input.stepDown();
            else input.stepUp();
            input.dispatchEvent(new Event('input', {bubbles: true}));
            input.dispatchEvent(new Event('change', {bubbles: true}));
        });
    });
    input.addEventListener('input', sync);
    input.addEventListener('change', sync);
    control.dataset.enhanced = '';
    sync();
});

document.querySelectorAll("[data-detail-gallery]").forEach((gallery) => {
    const image = gallery.querySelector("[data-gallery-image]");
    const fullSize = gallery.querySelector("[data-gallery-link]");
    const thumbnails = [...gallery.querySelectorAll("[data-gallery-thumbnail]")];
    const status = gallery.querySelector("[data-gallery-status]");
    const fallback = image.dataset.detailFallback;
    const useFallback = () => {
        image.removeAttribute('srcset');
        if (image.getAttribute("src") === fallback) return;
        if (image.src !== fullSize.href) {
            image.src = fullSize.href;
        } else {
            image.src = fallback;
            fullSize.href = fallback;
        }
    };
    image.addEventListener("error", useFallback);
    if (image.complete && !image.naturalWidth) useFallback();

    const select = (thumbnail) => {
        if (thumbnail.dataset.gallerySrcset) {
            image.sizes = thumbnail.dataset.gallerySizes;
            image.srcset = thumbnail.dataset.gallerySrcset;
        } else {
            image.removeAttribute('srcset');
            image.removeAttribute('sizes');
        }
        image.src = thumbnail.dataset.gallerySrc;
        image.alt = thumbnail.dataset.galleryAlt;
        fullSize.href = thumbnail.href;
        thumbnails.forEach((item) => {
            if (item === thumbnail) item.setAttribute("aria-current", "true");
            else item.removeAttribute("aria-current");
        });
        status.textContent = thumbnail.dataset.galleryStatusText;
    };
    gallery.querySelectorAll("[data-gallery-step]").forEach((button) => {
        button.addEventListener("click", () => {
            const current = thumbnails.findIndex((item) => item.hasAttribute("aria-current"));
            const next = (current + Number(button.dataset.galleryStep) + thumbnails.length) % thumbnails.length;
            select(thumbnails[next]);
        });
        button.hidden = false;
    });
    thumbnails.forEach((thumbnail, index) => {
        thumbnail.addEventListener("click", (event) => {
            // Keep modified clicks and the no-JS links to the original image.
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            select(thumbnail);
        });
        thumbnail.addEventListener("keydown", (event) => {
            const targets = {ArrowRight: (index + 1) % thumbnails.length,
                ArrowLeft: (index - 1 + thumbnails.length) % thumbnails.length,
                Home: 0, End: thumbnails.length - 1};
            if (!(event.key in targets)) return;
            event.preventDefault();
            const next = thumbnails[targets[event.key]];
            select(next);
            next.focus();
        });
    });
});

// Only the server's public, canonical Product JSON-LD receives this marker.
(async function registerProductDetails() {
    const context = document.modelContext;
    if (typeof context?.registerTool !== 'function') return;
    const source = document.head.querySelector('script[type="application/ld+json"][data-webmcp-product]');
    if (!source || source.dataset.webmcpProduct === 'registered') return;

    // Reserve the registration before awaiting Chrome (including duplicate script loads).
    source.dataset.webmcpProduct = 'registered';
    try {
        const product = JSON.parse(source.textContent);
        const canonical = document.head.querySelector('link[rel="canonical"]')?.href;
        if (product['@type'] !== 'Product' || !canonical || product.url !== canonical) return;
        const details = {
            name: product.name,
            brand: product.brand?.name,
            sku: product.sku,
            url: canonical,
            image: product.image,
            note: 'Pricing and availability reflect the currently rendered product page.',
        };
        const offer = product.offers;
        if (offer?.['@type'] === 'Offer') {
            details.price = offer.price;
            details.currency = offer.priceCurrency;
            const availability = {
                'https://schema.org/InStock': 'In stock',
                'https://schema.org/OutOfStock': 'Out of stock',
                'https://schema.org/LimitedAvailability': 'Available to order; availability confirmed before dispatch',
            };
            details.availability = availability[offer.availability];
            const regular = offer.priceSpecification;
            if (regular?.priceType === 'https://schema.org/StrikethroughPrice' &&
                regular.priceCurrency === offer.priceCurrency) {
                details.regularPrice = regular.price;
                const badge = document.querySelector('.abdeen-detail-pricing [data-discount-percent]');
                if (badge) details.discountPercent = Number(badge.dataset.discountPercent);
            }
        }
        const result = JSON.stringify(details);
        await context.registerTool({
            name: 'get_product_details',
            description: 'Read the public details of the watch or product shown on this page. Prices and availability reflect this page.',
            inputSchema: {type: 'object', properties: {}, additionalProperties: false},
            annotations: {readOnlyHint: true, untrustedContentHint: true},
            execute(input = {}) {
                if (!input || typeof input !== 'object' || Array.isArray(input) || Object.keys(input).length) {
                    throw new TypeError('This tool takes no arguments.');
                }
                return result;
            },
        });
    } catch {
        // Registration is optional. The native product page remains usable.
        source.dataset.webmcpProduct = '';
    }
})();
