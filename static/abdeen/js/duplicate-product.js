"use strict";

(() => {
    const modal = document.getElementById("duplicate-product");
    const form = modal.querySelector("form");
    const submit = form.querySelector('[type="submit"]');
    document.addEventListener("click", event => {
        const button = event.target.closest('[data-target="#duplicate-product"]');
        if (!button) return;
        form.action = button.dataset.url;
        form.elements.token.value = button.dataset.token;
        modal.querySelector("strong").textContent = button.dataset.title;
    }, true);
    form.addEventListener("submit", event => {
        if (submit.disabled || !form.elements.token.value) event.preventDefault();
        submit.disabled = true;
    });
    window.addEventListener("pageshow", () => { submit.disabled = false; });
})();
