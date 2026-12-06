(() => {
    const film = document.querySelector('.abdeen-film');
    const header = document.querySelector('.abdeen-film-header');
    const video = film.querySelector('video');
    const sound = film.querySelector('.abdeen-film-sound');
    const still = film.querySelector('.abdeen-film-still');
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    const clips = Array.from(film.querySelectorAll('[data-film-src]'), element => element.dataset);
    const poster = film.querySelector('img');
    const phone = matchMedia('(max-width: 767px)');
    const failed = new Set();
    let current = 0;
    let attempt = 0;
    let stillRequested = false;
    video.disablePictureInPicture = true;

    function recoverPoster() {
        const fallback = clips[current].fallback;
        if (fallback && poster.getAttribute("src") !== fallback) {
            film.querySelector("picture source").removeAttribute("srcset");
            poster.removeAttribute("srcset");
            poster.src = fallback;
        }
    }
    poster.addEventListener("error", recoverPoster);
    if (poster.complete && !poster.naturalWidth) recoverPoster();

    const dots = film.querySelector('.abdeen-film-dots');
    if (clips.length > 1) {
        clips.forEach((clip, index) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.setAttribute('aria-label', `Play video ${index + 1} of ${clips.length}: ${clip.title}`);
            button.addEventListener('click', () => {
                if (current === index) return;
                current = index;
                playCurrent();
            });
            dots.append(button);
        });
    }

    function updateHeader() {
        header.classList.toggle('is-over-film', film.getBoundingClientRect().bottom > header.offsetHeight);
    }
    updateHeader();
    window.addEventListener('scroll', updateHeader, {passive: true});
    window.addEventListener('resize', updateHeader);

    function showPoster() {
        attempt++;
        video.hidden = true;
        video.pause();
        video.muted = true;
        sound.hidden = true;
        still.hidden = true;
        dots.hidden = true;
        if (video.hasAttribute('src')) {
            video.removeAttribute('src');
            video.load();
        }
    }

    function playCurrent() {
        if (clips.length > 1) {
            dots.hidden = false;
            dots.querySelector('[aria-current]')?.removeAttribute('aria-current');
            const activeDot = dots.children[current];
            activeDot.setAttribute('aria-current', 'true');
            dots.scrollLeft = activeDot.offsetLeft - (dots.clientWidth - activeDot.offsetWidth) / 2;
        }
        const clip = clips[current];
        const source = phone.matches && clip.mobileSrc && !failed.has(clip.mobileSrc)
            ? clip.mobileSrc : clip.filmSrc;
        const playback = ++attempt;
        if (poster.getAttribute('src') !== clip.poster || poster.srcset !== (clip.srcset || '')) {
            film.querySelector('picture source').srcset = clip.portrait || clip.srcset || clip.poster;
            poster.dataset.homeOriginal = clip.original || "";
            poster.srcset = clip.srcset || '';
            poster.src = clip.poster;
        }
        video.classList.remove('is-playing');
        video.hidden = false;
        video.src = source;
        video.play().catch(error => {
            if (playback !== attempt || error.name === 'AbortError') return;
            if (error.name === 'NotSupportedError') skipFailed();
            else showPoster();
        });
    }

    function advance() {
        for (let step = 0; step < clips.length; step++) {
            current = (current + 1) % clips.length;
            const clip = clips[current];
            if (!failed.has(clip.filmSrc) || (phone.matches && clip.mobileSrc && !failed.has(clip.mobileSrc))) {
                playCurrent();
                return;
            }
        }
        showPoster();
    }

    function skipFailed() {
        if (!video.hasAttribute('src')) return;
        const src = video.getAttribute('src');
        failed.add(src);
        if (src === clips[current].mobileSrc && !failed.has(clips[current].filmSrc)) {
            playCurrent();
        } else {
            advance();
        }
    }

    function applyMotionPreference() {
        if (motion.matches || stillRequested || navigator.connection?.saveData) {
            showPoster();
            return;
        }
        failed.clear();
        playCurrent();
    }

    video.addEventListener('ended', advance);
    video.addEventListener('playing', () => {
        video.classList.add('is-playing');
        sound.hidden = false;
        still.hidden = false;
    });
    video.addEventListener('error', () => { if (video.error) skipFailed(); });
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
    // Let the selected poster decode and reach the screen before autoplay
    // claims bandwidth. A broken poster must still allow video playback.
    poster.decode().catch(() => {}).then(() => requestAnimationFrame(() => requestAnimationFrame(() => {
        motion.addEventListener('change', applyMotionPreference);
        applyMotionPreference();
    })));
})();
