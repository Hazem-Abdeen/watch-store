# Editorial categories and premium storefront alerts

## Shop by Gender

`templates/oscar/home.html` includes `oscar/partials/home/categories.html`
immediately after the hero. The partial takes the public root categories from
Oscar's menu and links each card to its collection using `category.get_absolute_url`.
If neither collection is available, it offers a link to browse all watches.

Each card places one catalogue photograph on a charcoal or champagne display
surface. The collection name and “Explore Collection” sit at the lower left.
The cards stack below 640px. Keyboard focus outlines the entire link. Hover
magnifies the watch slightly and moves the arrow when motion is enabled.

## Featured watches

| Card | Catalogue model | UPC | Optional template context |
| --- | --- | --- | --- |
| Men | Santa Barbara Polo SB.8.10011-5 | 8682308372748 | `men_watch_photo_url` |
| Women | Daniel Klein DK.1.14104-3 | 8682308357707 | `women_watch_photo_url` |

Both defaults use the original catalogue WebP under Django's `MEDIA_URL`.
These hand-picked portrait photos have transparent backgrounds and show the
whole watch. The current selections require no dashboard setup.

To change a pick, open a watch in the corresponding collection and use
**View full size** to get its original photo URL. Pass that URL in the
template context named above, or update the media-relative path beside the
model name in `categories.html`. Update the selection if a replacement
catalogue photo has a new filename. The collection URL comes from Oscar
independently of the photo.

## Messages

The actual shared message path is the local
`templates/oscar/partials/alert_messages.html`, which includes
`templates/oscar/partials/messages/alert.html`. It is already loaded by the
storefront layout and used by basket, catalogue, checkout, and account pages.
Its existing accessibility and dismissal behavior are retained.

`static/abdeen/css/messages.css` refines that component globally within
`#main-content`: restrained green/slate/amber/red states, more comfortable
spacing, 12px corners, larger icons, subtle shadows, and circular close-button
focus/hover treatment. Inline errors retain the same accessible field links.
Dashboard/email presentation is unchanged.

The local `templates/oscar/basket/messages/addition.html` extends Oscar's
original template and wraps `block.super` with a decorative bag/check icon.
Oscar retains its translated singular/plural message text, safe HTML tags,
message triggers, basket validation, CSRF, redirects, and database operations.
No new alert JavaScript was needed: existing Oscar/Bootstrap dismissal and the
project's existing accessibility enhancement remain in use.

## Build and test

CSS was rebuilt as part of this change. When editing `assets/styles/homepage.css`
again, run:

```sh
npm run build:css
```

This writes `static/abdeen/css/tailwind.css` (generated and gitignored).
`messages.css` is loaded directly and does not require compilation. Replacing
images needs no CSS rebuild. Include the usual static collection step when
deploying changes to an environment that uses collected static files.

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py test --noinput
```

`config.test_homepage_categories` covers the collection links, empty state,
catalogue media URLs, and individual photo overrides.

Browser checks use a temporary copy of the local SQLite DB. Start the existing
test fixture server, then run both scripts with Playwright available:

```sh
.venv/bin/python tests/browser/messages_preview.py
# Separate terminal:
node tests/browser/messages.cjs
node tests/browser/categories-and-basket.cjs
node tests/browser/categories-and-basket.cjs --categories-only
```

For a temporary Playwright installation, set `PLAYWRIGHT_MODULE` to its module
directory. Both scripts use `/usr/bin/google-chrome` by default; `CHROME_PATH`
can override it. The combined script expects at least one purchasable watch
in the homepage product carousels. Use `--categories-only` to check the
collection cards on a sold-out catalogue. It checks the real collection
routes, keyboard and pointer interactions, image loading and failure, reduced
motion, and the layout at widths from 320px to 1440px.

Screenshots are written to `/tmp/abdeen-editorial-screenshots/` (categories,
actual add-to-basket confirmations, and fallback) and
`/tmp/abdeen-message-screenshots/` (all alert states, login, checkout layout).
`SCREENSHOT_DIR` overrides either script's output directory.

For a manual check, open the homepage at each target width, follow each category
card, add an available product to the basket, dismiss its confirmation, and
submit an invalid voucher or login to inspect the error styling. Production
pages display only genuine Django/Oscar messages; sample messages exist solely
in the test fixture.

## Files from the earlier storefront alert and category overlay work

- `templates/oscar/partials/home/categories.html`
- `templates/oscar/basket/messages/addition.html`
- `assets/styles/homepage.css`
- `static/abdeen/css/tailwind.css` (rebuilt, gitignored)
- `static/abdeen/css/messages.css`
- `static/abdeen/js/homepage.js`
- `config/test_homepage_categories.py`
- `config/test_messages.py`
- `config/tests.py`
- `tests/browser/categories-and-basket.cjs`
- `docs/homepage-categories-and-alerts.md`
- `docs/storefront-messages.md`
