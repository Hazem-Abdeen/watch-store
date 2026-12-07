"use strict";

(() => {
    const form = document.querySelector("#search_product_form");
    const title = form.elements.namedItem("title");
    const brand = form.elements.namedItem("brand");

    if (brand.options.length > 1) {
        const group = title.closest(".form-group");
        const picker = document.createElement("div");
        picker.id = "product-title-brands";
        picker.className = "dropdown-menu overflow-auto shadow";
        picker.style.maxHeight = "16rem";
        picker.setAttribute("role", "group");
        picker.setAttribute("aria-label", brand.labels[0].textContent.trim());
        title.setAttribute("aria-controls", picker.id);
        group.classList.add("position-relative");
        group.append(picker);

        for (const option of brand.options) {
            const button = document.createElement("button");
            button.className = "dropdown-item";
            button.type = "button";
            button.textContent = option.text;
            button.classList.toggle("active", option.selected);
            button.addEventListener("click", () => {
                brand.value = option.value;
                form.requestSubmit();
            });
            picker.append(button);
        }

        const open = () => picker.classList.add("show");
        const close = () => picker.classList.remove("show");
        title.addEventListener("focus", open);
        title.addEventListener("click", open);
        title.addEventListener("input", close);
        group.addEventListener("focusout", event => {
            if (!group.contains(event.relatedTarget)) close();
        });
        group.addEventListener("keydown", event => {
            if (event.key === "Escape" && picker.classList.contains("show")) {
                event.preventDefault();
                title.focus();
                close();
            } else if (event.key === "ArrowDown" && event.target === title) {
                event.preventDefault();
                open();
                picker.querySelector("button").focus();
            }
        });
    }

    const results = document.querySelector("#product-results");
    const scrollingKey = "dashboard-product-scroll:" + location.pathname + "?" + new URLSearchParams(location.search);

    function rememberScroll() {
        try {
            sessionStorage.setItem(scrollingKey, JSON.stringify({
                left: window.scrollX,
                resultsTop: results.getBoundingClientRect().top,
            }));
        } catch {
            // The results anchor also works when storage is unavailable.
        }
    }

    results?.addEventListener("click", event => {
        if (event.target.closest("[data-product-delete]")) rememberScroll();
    });
    results?.closest("form").addEventListener("submit", event => {
        if (event.currentTarget.elements.namedItem("action")?.value === "delete_products") rememberScroll();
    });

    if (results && location.hash === "#product-results") {
        try {
            const position = JSON.parse(sessionStorage.getItem(scrollingKey));
            sessionStorage.removeItem(scrollingKey);
            if (position) {
                window.addEventListener("load", async () => {
                    history.replaceState(history.state, "", location.pathname + location.search);
                    await document.fonts.ready;
                    requestAnimationFrame(() => {
                        const top = window.scrollY + results.getBoundingClientRect().top - position.resultsTop;
                        window.scrollTo({left: position.left, top, behavior: "instant"});
                    });
                }, {once: true});
            }
        } catch {
            // Leave the browser at the results anchor.
        }
    }
})();
