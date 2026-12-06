document.querySelectorAll('input[type="file"][data-max-bytes]').forEach(input => {
    function validateSelection() {
        const file = input.files[0];
        const limit = Number(input.dataset.maxBytes);
        let message = '';
        if (file && !file.name.toLowerCase().endsWith('.mp4')) {
            message = 'Upload an MP4 video.';
        } else if (file && file.size > limit) {
            message = `Video files must be ${limit / (1024 * 1024)} MB or smaller.`;
        }
        input.setCustomValidity(message);
        if (message) input.reportValidity();
    }
    input.addEventListener('change', validateSelection);
    // Browsers may emit cancel when a resized file is reselected at the same path.
    input.addEventListener('cancel', validateSelection);
});
