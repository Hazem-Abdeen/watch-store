"use strict";

// An incomplete media restore may leave a valid index but a missing preview.
// Retry the original once before the component's normal error UI takes over.
function recoverHomeImage(image) {
    if (!(image instanceof HTMLImageElement) || !image.dataset.homeOriginal) return false;
    const original = image.dataset.homeOriginal;
    delete image.dataset.homeOriginal;
    image.closest('picture')?.querySelectorAll('source').forEach(source => source.removeAttribute('srcset'));
    image.removeAttribute('srcset');
    image.src = original;
    return true;
}
document.addEventListener('error', event => {
    if (recoverHomeImage(event.target)) event.stopImmediatePropagation();
}, true);
document.querySelectorAll('img[data-home-original]').forEach(image => {
    if (image.complete && !image.naturalWidth) recoverHomeImage(image);
});
