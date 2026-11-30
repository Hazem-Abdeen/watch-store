# Abdeen Watches URL migration

The domain stayed at `abdeenwatches.com`. WooCommerce published product permalinks using WordPress `post_name`. The Oscar importer generated new slugs from product titles, and Oscar adds its own primary key to each product and category URL. The subsequent Excel catalogue replacement removed the original product and `CatalogueSource` rows. The previous URL configuration had no translation between these addresses and published neither a sitemap nor canonical links. Google could continue to display an indexed WooCommerce sitelink even when its target returned 404.

## Local mapping audit

The export contains 731 published, password-free products. The replacement catalogue contains 350 products. Of the original 731, **252 have an exact, public Oscar destination**, 39 match a product currently hidden by the storefront image rule, and 440 have no confirmed replacement. The resolver reads the current database on each request. Publishing a genuine image, changing an Oscar slug or taking a product offline takes effect without regenerating redirect rules.

| Exported URL type | Local outcome |
| --- | --- |
| 731 original product permalinks | 252 redirect to the exact product in one hop. The other 479 return 404. |
| 14 additional distinct historical product slugs | One redirects and 13 return 404. The current permalink has priority when a historical slug was reused. |
| `/shop/`, `/product/`, `/product-category/`, `/product-tag/` | All four redirect to the Oscar catalogue index. |
| 25 WooCommerce categories | 23 map to the public catalogue or the corresponding category. Sergio Tacchini and Uncategorized have no public equivalent. Four additional flat Casio subcategory aliases also resolve. |
| 52 WooCommerce tags | 23 have matching collections. The other 29 return 404. |
| 57 published WordPress pages | Five redirect (shop, cart, account, old homepage and store locator). Oscar already owns `/checkout/` and applies its basket and authentication rules. The other 51 have no local equivalent. |
| 4 posts and 8 portfolio items | All 12 return 404. The audit identifies them by the exported ID and slug. |

The complete local list contains **586 distinct unmatched URLs**, including historical aliases and editorial entries. The export omits WordPress permalink settings, access logs and Search Console data. Editorial GUIDs contain theme-development hosts, so the report uses the WordPress query URL for those entries. Additional indexed paths and query variants can be reconciled against live logs and Search Console. [Unmatched URL report](seo-unmatched-urls.csv)

## How a destination is selected

- The portable inventory preserves the WordPress source ID, original slug, original SKU and historical slugs. Its builder reads SQL literals and verifies the SQL checksum recorded by the replacement review. Only review records marked verified supply replacement SKUs. The underlying review matched unique SKUs or brand and manufacturer references, checked specifications, and verified image provenance.
- The resolver first checks the imported `CatalogueSource` identity and its stock record. Without that mapping, it checks the reviewed replacement SKU and unique original SKU against Oscar UPCs, partner SKUs and Excel import records. Conflicting candidates, ambiguous slugs, unpublished products and products without a storefront image receive 404. An out-of-stock public watch retains its URL.
- The final destination comes from the live object's `get_absolute_url()`. For example, the misspelled original `/product/ducato-corse-full-black-leather-for-men/` and `/?p=1020` both reach the Ducati Corse DTWGB2019401. Category redirects match the full public tree, including Men, Women and nested Casio collections. The routing code stores no deployment-specific Oscar IDs.
- An archive page number is accepted only if the current listing has that page, using storefront-visible search results and Oscar's configured page size. Page one points to the collection root. Later pages point directly to `?page=N`. The old page size is unavailable, so numbers preserve position within the equivalent collection. Known price and date sorts retain their meaning. Unsupported filters and invalid, repeated or conflicting page numbers receive 404.
- WordPress product ID, product slug, taxonomy and published page queries work at both `/` and `/index.php`. A product search preserves its query at Oscar search. Obsolete content selectors receive 404. `/wp-sitemap.xml` and `/sitemap_index.xml` point to the new sitemap. The store-locator link lands on the existing store information section.

## Search signals and navigation

`/sitemap.xml` lists the homepage, catalogue index, public categories, public ranges, image-bearing public product details and published public flatpages for the site. Private customer pages, basket, checkout, dashboard, admin and search results are excluded. `/robots.txt` identifies the sitemap and leaves the old product and collection paths crawlable.

Indexable pages use the HTTPS apex origin in canonical links. Listings link to each subsequent page and give each page its own canonical, title and description. Previous-page links to page one use the clean collection URL. Tracking parameters drop out of canonicals. Free-text search and sorting or arbitrary filter combinations carry a noindex directive. Product JSON-LD uses the displayed name, catalogue image, brand and customer-facing SKU where available. Prices, currency and availability come from Oscar's purchase strategy. [Google pagination guidance](https://developers.google.com/search/docs/specialty/ecommerce/pagination-and-incremental-page-loading) · [Google product structured data guidance](https://developers.google.com/search/docs/appearance/structured-data/product-snippet)

## Local verification

Run in the development checkout with its virtual environment. The tests use disposable SQLite and Whoosh data. The audit runs SELECT queries and writes only the requested CSV files.

```bash
.venv/bin/python manage.py check
.venv/bin/python manage.py test config.test_seo_migration config.test_image_visibility \
  config.test_settings_production config.test_homepage_categories config.test_homepage_carousels \
  config.test_catalogue.CataloguePresentationTests.test_pagination_preserves_query_sort_and_multiple_facets --noinput
mkdir -p outputs
.venv/bin/python manage.py audit_legacy_urls \
  --output outputs/woo-url-audit.csv --unmatched outputs/seo-unmatched-urls.csv
```

To reproduce the shipped inventory from the original local evidence, run the following commands in the checkout containing the private export and the replacement review.

```bash
inventory_copy=$(mktemp)
.venv/bin/python manage.py build_legacy_url_inventory \
  --sql import-data/woocommerce_catalog.sql \
  --review var/catalogue-replacement/ready-350/images.json --output "$inventory_copy"
cmp catalogue_import/data/woocommerce_urls.json "$inventory_copy"
```

An HTTP crawl using copies of the local database and index checked every URL in the audit and all 279 sitemap entries. All 279 returned 200 with a matching canonical, unique title and unique description. All 252 product pages returned parseable Product JSON-LD. All 305 distinct internal catalogue links found in those pages resolved directly. The original SQL and replacement review reproduced the checked-in inventory byte for byte.

All 44 focused tests passed, including the 12 migration tests. The full suite ran 433 tests and reported 36 failures and 8 errors. Running the original checkout at `734d769` separately produced the same failures and errors by test name across its 421 tests. PyCharm also reports static inspection warnings on the dynamic Oscar URL registration, existing catalogue request fixtures and the Haystack form override. The override has the same signature as the installed Haystack method.

## Production deployment

Run the following in Bash on the server **after the reviewed changes have been merged to `origin/main`**. These commands assume the existing Git checkout, virtual environment, Gunicorn systemd service and trusted shell-compatible environment file described in the deployment documentation. The service name is specific to the server. Enter its installed unit name to use systemd's actual working directory. This is a code and template release. The shipped inventory supplies all historical data needed at runtime. [Existing production configuration](production-deployment.md)

```bash
set -e
read -r -p 'Existing Abdeen Gunicorn systemd unit > ' abdeen_web_unit
abdeen_checkout=$(systemctl show --property=WorkingDirectory --value "$abdeen_web_unit")
test -n "$abdeen_checkout"
test -f "$abdeen_checkout/manage.py"
cd "$abdeen_checkout"
test "$(git branch --show-current)" = main
git pull --ff-only origin main

set -a
. /etc/abdeen/production.env
set +a
export DJANGO_SETTINGS_MODULE=config.settings_production
.venv/bin/python manage.py check --deploy

abdeen_audit=$(mktemp -d)
.venv/bin/python manage.py audit_legacy_urls \
  --output "$abdeen_audit/redirects.csv" --unmatched "$abdeen_audit/unmatched.csv"
printf 'Production URL reports are in %s\n' "$abdeen_audit"
sudo systemctl restart "$abdeen_web_unit"
systemctl is-active "$abdeen_web_unit"
```

Compare the production audit with the local counts above to identify catalogue or visibility differences. The existing reverse proxy must pass a legacy request's original path, query, validated store host and scheme through to Django for the app to combine host, HTTPS and path changes in one redirect. An upstream redirect that fires first can add a hop. The following checks exercise the public edge and select a product actually present in the production audit.

```bash
old_product=$(.venv/bin/python -c 'import csv, sys; print(next(r["woo_url"] for r in csv.DictReader(open(sys.argv[1])) if r["kind"] == "product" and r["oscar_destination"]))' "$abdeen_audit/redirects.csv")
for origin in https://abdeenwatches.com http://abdeenwatches.com https://www.abdeenwatches.com; do
  curl -sS -L --max-redirs 1 -o /dev/null -w '%{http_code} %{num_redirects} %{url_effective}\n' "$origin$old_product"
done
curl -sS -D - -o /dev/null 'https://abdeenwatches.com/product-category/for-women/'
curl -sS -o /dev/null -w '%{http_code}\n' 'https://abdeenwatches.com/shop/page/999999/'
curl -fsS 'https://abdeenwatches.com/robots.txt'
curl -fsS -o /dev/null -w '%{http_code}\n' 'https://abdeenwatches.com/sitemap.xml'
```

Expect one redirect and a 200 at the HTTPS apex for each product request, a 301 to the live Women's collection, a 404 for the invalid page and a 200 for the sitemap. If the proxy returns an intermediate WooCommerce URL, update the matching proxy rule to pass those legacy requests through before the general host or scheme redirect. Keep the HTTPS upgrade for other traffic.

## Google Search Console after deployment

1. Open the verified `abdeenwatches.com` property and submit `https://abdeenwatches.com/sitemap.xml` in **Sitemaps**. Once Google reads it successfully, retire any obsolete WooCommerce sitemap submission. A path migration on the same domain uses the existing property and skips Change of Address. [Google site-move guide](https://developers.google.com/search/docs/crawling-indexing/site-move-with-url-changes) · [Change of Address scope](https://support.google.com/webmasters/answer/9370220)
2. Use **URL Inspection** on an old product, its new destination, a gender collection, a working page two and an intentionally removed URL. On new destinations, check that crawling is allowed and the declared canonical matches. After recrawling, compare Google's selected canonical. Request indexing for a few important new destinations. [URL Inspection](https://support.google.com/webmasters/answer/9012289)
3. Monitor **Page indexing** and **Performance**. Old mapped paths should move into *Page with redirect*. Review unexpected 404s against the CSV, Search Console's example URLs, server logs and backlinks. Add a mapping when there is evidence of a relevant public replacement. Compare impressions and clicks for the old and new URL paths over time. [Google site-move monitoring](https://developers.google.com/search/docs/crawling-indexing/site-move-with-url-changes)
4. Keep permanent redirects for at least a year, and longer for URLs that still receive traffic or backlinks. Google regenerates sitelinks automatically as it processes the new destinations and navigation. [Google site-move guide](https://developers.google.com/search/docs/crawling-indexing/site-move-with-url-changes) · [Google sitelinks guidance](https://developers.google.com/search/docs/appearance/sitelinks)

## Changed files

| Area | Project files |
| --- | --- |
| Routing and catalogue views | [config/urls.py](../config/urls.py), [config/legacy_urls.py](../config/legacy_urls.py), [config/homepage.py](../config/homepage.py), [config/catalogue/views.py](../config/catalogue/views.py), [config/settings.py](../config/settings.py) |
| Historical identities and reports | [catalogue_import/legacy.py](../catalogue_import/legacy.py), [catalogue_import/data/woocommerce_urls.json](../catalogue_import/data/woocommerce_urls.json), [build_legacy_url_inventory.py](../catalogue_import/management/commands/build_legacy_url_inventory.py), [audit_legacy_urls.py](../catalogue_import/management/commands/audit_legacy_urls.py) |
| Sitemap, metadata and product images | [config/seo.py](../config/seo.py), [catalogue_import/templatetags/seo_tags.py](../catalogue_import/templatetags/seo_tags.py), [catalogue_import/visibility.py](../catalogue_import/visibility.py) |
| Page templates | [templates/oscar/base.html](../templates/oscar/base.html), [templates/oscar/home.html](../templates/oscar/home.html), [templates/flatpages/default.html](../templates/flatpages/default.html), [templates/oscar/partials/seo_head.html](../templates/oscar/partials/seo_head.html), [templates/oscar/offer/range.html](../templates/oscar/offer/range.html) |
| Catalogue templates | [browse.html](../templates/oscar/catalogue/browse.html), [category.html](../templates/oscar/catalogue/category.html), [detail.html](../templates/oscar/catalogue/detail.html), [browse_pagination.html](../templates/oscar/catalogue/partials/browse_pagination.html) |
| Tests | [config/test_seo_migration.py](../config/test_seo_migration.py), [config/test_catalogue.py](../config/test_catalogue.py) |
| Handoff | [Unmatched WooCommerce URLs](seo-unmatched-urls.csv) and this runbook |
