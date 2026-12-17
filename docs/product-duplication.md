# Duplicate a watch

Open **Dashboard → Catalogue → Products → Actions → Duplicate**, or **Duplicate Product** in the editor. Save any source changes first. Confirm **Duplicate & Edit**. The copy opens in Oscar's editor with **Is public** off. Keep the temporary identifiers while saving work in progress. Normal Oscar field and category requirements still apply.

1. Check the name, description, model reference, specifications, categories, photos and SEO. Change the title to regenerate the slug, or supply a custom slug in SEO.
2. Replace the UPC and every partner SKU. In **Stock and pricing**, check the currency, price, regular price, quantities and **Available to order**. A tracked copy starts with zero units. Manual availability retains the source setting.
3. Confirm the review checkbox, select **Is public**, then save. First publication requires at least one stock record, all records visible to the editor, nonempty identifiers outside the reserved DRAFT- prefix and explicit review. An image is still needed for storefront visibility.
4. Check the new page as a guest and confirm the source is unchanged. Test first in staging with sample items. Try cancelling, double clicking, saving privately, attempting bulk publication and deleting a copied photo. Check both desktop and phone layouts.

## Data policy

Only standalone products with a product class are supported. Local inspection found 345 standalone products and no parents or variants. A copy never inherits a parent. Publishing through the editor unlocks normal Oscar workflows.

| Treatment | Fields and relationships |
| --- | --- |
| Copy | Product structure (standalone), product_class, description, meta_title, meta_description, is_discountable, categories including brand hierarchy, product_options. Separate through rows reference the same definitions. |
| Copy specifications | Independent attribute rows for text (including brand, gender, model_reference, movement, case, dial, strap, warranty and other watch facts), richtext, integer, float, boolean, date, datetime, option, multi_option, entity content type and object ID for reference data, file and image. Option records stay shared. |
| Copy media | ProductImage.original bytes, extension, caption and display_order. Equal orders are copied in primary key order. Oscar has no separate alt field here. File and image attributes also receive independent storage objects. |
| Copy stock | Each partner, price, regular_price, price_currency, low_stock_threshold, availability_only and is_available. Existing automatic offer rules apply normally after publication. |
| Generate | New primary keys and timestamps, title truncated to 248 characters plus a space and (Copy), UUID-based DRAFT- UPC and separate DRAFT- partner SKUs, Oscar title slug and ID-based URL, unique filenames and submission receipt. Oscar slugs alone need not be unique. |
| Reset | is_public false, priority zero, rating null, image code unset, num_allocated zero, num_in_stock zero for tracked stock or null for manual availability. |
| Exclude | Parent and child links, recommendations, import and legacy mappings, redirects, external IDs, provenance attributes, sensitive entity references, all range and offer assignments including Best Sellers and New Arrivals, orders, basket and wishlist lines, reviews, analytics, alerts, notifications, customer, inventory, fulfilment, audit and sales history. |

The service locks the saved source and stock records inside a durable transaction. The dashboard requires Oscar dashboard, product edit and creation access. Non-staff partners must manage every stock record. POST, CSRF and a signed user/product token with a one-hour lifetime protect the endpoint. Reload to start another copy. The unique receipt returns the same product on retries while it exists. It keeps first-publication review independent of editable identifiers. Pending copies cannot be bulk published or published via Django admin.

Media streams from the source storage into the destination FieldFile under a new UUID name. Placeholder basenames stay inside unique directories so the storefront still excludes them. No local path, re-encoding or thumbnail copying is involved. Existing image previews and Whoosh updates run after commit. A failed transaction deletes known new objects and logs errors. Storage cannot participate in a SQL transaction. A process crash, failed delete or backend failure before returning a filename may require manual orphan cleanup. Files embedded as links in rich text remain links. Existing public media URL access rules still apply.

## Production rollout

Use the reviewed systemd deployment procedure in production-deployment.md. No deployment has been performed. Take a verified database and media backup, review the additive migration plan and record the previous commit. Run as the deployment account once the reviewed commit is on origin/main. Stop if the plan includes unexpected migrations. The new table holds the review flag and submission UUID without changing Oscar's product table. No catalogue transfer, dependency change, CSS build or full reindex is needed for this change.

For this in-place checkout, use a maintenance window and drain traffic before stopping the service. A separate old checkout can run with the new empty table, as verified locally. Old workers sharing the checkout may pick up changed templates before their new tag library and static manifest are available. Never allow copies to be created while old workers still serve requests. The foreign key can briefly block writes to the product table during migration. If a step fails before startup, keep traffic drained and complete the migration and static collection or restore the previous release before starting workers.

```bash
set -euo pipefail
read -r -p 'Installed storefront systemd unit: ' abdeen_web_unit
read -r -p 'Reviewed production commit ID: ' abdeen_release
cd "$(systemctl show -p WorkingDirectory --value "$abdeen_web_unit")"
test -f manage.py
test "$(git branch --show-current)" = main
test -z "$(git status --porcelain)"
git fetch origin main
git merge-base --is-ancestor "$abdeen_release" origin/main
git merge-base --is-ancestor HEAD "$abdeen_release"
abdeen_previous=$(git rev-parse HEAD)
printf 'Record rollback commit %s\n' "$abdeen_previous"
sudo nginx -t
sudo systemctl stop "$abdeen_web_unit"
git merge --ff-only "$abdeen_release"
test "$(git rev-parse HEAD)" = "$(git rev-parse "${abdeen_release}^{commit}")"
set -a
. /etc/abdeen/production.env
set +a
export DJANGO_SETTINGS_MODULE=config.settings_production
.venv/bin/python manage.py check --deploy
.venv/bin/python manage.py migrate catalogue_dashboard 0001 --plan
read -r -p 'Verified backup and only the expected ProductCopy migration? Type yes: ' reviewed
test "$reviewed" = yes
.venv/bin/python manage.py migrate catalogue_dashboard 0001 --noinput
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl start "$abdeen_web_unit"
systemctl is-active "$abdeen_web_unit"
```

## Rollback

Suspend catalogue writes. Older code lacks the publication and basket guards and does not know about the receipt foreign key. If pending copies exist, keep the safeguards deployed and use a forward fix or reconcile the drafts before reverting. Never discard the table with active receipts. In the same deployment shell, inspect counts before changing versions.

```bash
.venv/bin/python manage.py shell -c 'from config.dashboard.catalogue.models import ProductCopy as C; print("Receipts", C.objects.count(), "Pending", C.objects.filter(pending=True).count())'
```

For a clean rollback with **zero receipts**, stop the service during schema reversal. If using a new shell, restore the recorded commit, unit, working directory and environment first.

```bash
test -z "$(git status --porcelain)"
.venv/bin/python manage.py migrate catalogue_dashboard zero --plan
sudo systemctl stop "$abdeen_web_unit"
.venv/bin/python manage.py shell -c 'from config.dashboard.catalogue.models import ProductCopy; import sys; sys.exit(int(ProductCopy.objects.exists()))'
.venv/bin/python manage.py migrate catalogue_dashboard zero --noinput
git switch --detach "$abdeen_previous"
.venv/bin/python manage.py check --deploy
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl start "$abdeen_web_unit"
systemctl is-active "$abdeen_web_unit"
```

If the receipt check stops rollback, restart the current service before investigating. A detached checkout must be reconciled with main before the next release. No rollback command deletes a catalogue product or media file.

## Verification and file inventory

Local SQLite baseline ran 527 tests with 22 failures, 3 errors and 1 skip. The final audit run executed 539 tests with the same 22 failure and 3 error entries by name and 2 skips. The existing failures concern recommendations, homepage and hero tests. SQLite skips the two row-locking tests. The isolated PostgreSQL 16 run passed 193 targeted tests across duplication, dashboard permissions, deletion, basket, purchase limits, pricing, search, catalogue, SEO, images and production settings. The production profile with synthetic environment values reported existing HSTS include-subdomains and preload warnings during check --deploy. Django check and makemigrations --check --dry-run passed.

Local Chrome used a disposable SQLite database, media directory, search index and a synthetic watch. Desktop editing changed the title, model number, UPC, SKU, price and photo. The guest page returned 200 with the revised SKU and price. The original retained its model, identifiers, price and file. Phone-width checks covered confirmation and the redirected editor. Screenshots are local review artifacts under outputs/product-copy/ (confirm.png, mobile.png, edit.png, edit-mobile.png and published.png).

The audit compared commit 287154d and the working tree using the same eight synthetic watches on PostgreSQL 16. The database contained a customer, an order, an order line and existing stock. The migration reversed and reapplied with identical row hashes before any copies existed. Chrome loaded the hashed JavaScript from collected static files with DEBUG off. A copy saved privately with permanent identifiers still required review. After publication it returned HTTP 200, had a Whoosh document, valid JSON-LD and a sitemap entry, and could be duplicated again. The new draft returned 404 and was absent from those outputs.

| Warm request | Before | After |
| --- | ---: | ---: |
| Homepage | 23 | 23 |
| Catalogue | 23 | 23 |
| Brand | 28 | 28 |
| Search | 11 | 11 |
| Product detail | 36 | 36 |
| Sitemap | 7 | 7 |
| Staff dashboard, one or eight rows | 20 | 20 |
| Partner dashboard, one or eight rows | 22 | 23 |
| Public product editor | 26 | 26 |
| Add to basket | 28 | 29 |
| Basket, one or eight lines | 20 / 34 | 20 / 34 |

The extra partner query loads permitted partner IDs once. Direct basket additions, stock alert creation and the two wishlist add routes check the draft receipt to block guessed IDs. Displaying a public basket requires no receipt lookup. Private products share one pending-ID lookup per strategy. The original canonical tag, JSON-LD and sitemap matched the baseline byte for byte. Local results do not measure live traffic, lock contention or external Google processing.

Modified files

- config/catalogue/admin.py
- config/catalogue/views.py
- config/dashboard/catalogue/apps.py
- config/dashboard/catalogue/views.py
- config/partner/strategy.py
- config/settings.py
- templates/oscar/dashboard/catalogue/product_list.html
- templates/oscar/dashboard/catalogue/product_row_actions.html
- templates/oscar/dashboard/catalogue/product_update.html

New files

- config/catalogue/middleware.py
- config/dashboard/catalogue/duplication.py
- config/dashboard/catalogue/models.py
- config/dashboard/catalogue/migrations/__init__.py
- config/dashboard/catalogue/migrations/0001_initial.py
- config/dashboard/catalogue/templatetags/__init__.py
- config/dashboard/catalogue/templatetags/product_copy.py
- config/test_product_duplication.py
- docs/product-duplication.md
- static/abdeen/js/duplicate-product.js
- templates/oscar/dashboard/catalogue/duplicate_button.html
- templates/oscar/dashboard/catalogue/duplicate_modal.html
