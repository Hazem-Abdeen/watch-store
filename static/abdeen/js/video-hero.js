(() => {
    const film = document.querySelector('.abdeen-film');
    const header = document.querySelector('.abdeen-film-header');
    const video = film.querySelector('video');
    const sound = film.querySelector('.abdeen-film-sound');
    const still = film.querySelector('.abdeen-film-still');
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    let stillRequested = false;
    video.disablePictureInPicture = true;

    function updateHeader() {
        header.classList.toggle('is-over-film', film.getBoundingClientRect().bottom > header.offsetHeight);
    }
    updateHeader();
    window.addEventListener('scroll', updateHeader, {passive: true});
    window.addEventListener('resize', updateHeader);

    function showPoster() {
        video.hidden = true;
        video.pause();
        video.muted = true;
        sound.hidden = true;
        still.hidden = true;
        if (video.hasAttribute('src')) {
            video.removeAttribute('src');
            video.load();
        }
    }

    function applyMotionPreference() {
        if (motion.matches || stillRequested) {
            showPoster();
            return;
        }
        video.hidden = false;
        video.src = video.dataset.src;
        video.play().catch(error => {
            if (error.name !== 'AbortError') showPoster();
        });
    }

    video.addEventListener('playing', () => {
        sound.hidden = false;
        still.hidden = false;
    });
    video.addEventListener('error', showPoster);
    function updateSoundIcon() {
        sound.setAttribute('aria-pressed', String(!video.muted));
    }
    video.addEventListener('volumechange', updateSoundIcon);
    sound.addEventListener('click', () => {
        video.muted = !video.muted;
        updateSoundIcon();
    });
    still.addEventListener('click', () => {
        stillRequested = true;
        showPoster();
        film.querySelector('.abdeen-film-cta')?.focus();
    });
    motion.addEventListener('change', applyMotionPreference);
    applyMotionPreference();
})();
