# Product image optimization

The dashboard accepts JPEG (including .jpg), PNG, WebP, AVIF, GIF, TIFF and BMP. Staff use the existing upload control. An Oscar ProductImage save schedules preview generation after the database transaction commits. This runs in the saving process and adds encoding time to uploads. WooCommerce downloads, Excel file references and raw storefront transfers use the same hook. The management command covers bulk inserts, restored media and retries.

Previews fit within 1600 × 1600 and use WebP quality 88. Smaller images keep their native dimensions. The encoder applies EXIF orientation, preserves alpha and RGB colour profiles, and converts profiled non-RGB images to sRGB. Animated or multipage sources use their first frame for previews. Full-size gallery links and Product JSON-LD continue to use the original file URL.

Storefront requests read a small index on the shared Django FileSystemStorage media volume. Encoding runs once per original revision. While a backfill is pending or an encode fails, an existing original supplies the image. A missing file uses the storefront placeholder. Existing Oscar/sorl thumbnails and their URLs continue to work for the dashboard. The new WebPs live under `MEDIA_ROOT/cache/product-images/v1/`. The key includes the stored filename, file identity, size and nanosecond change and modification times. Bump the recipe version for changes to geometry, quality or colour handling. Rerun the command after restoring media to a new filesystem.

The byte and pixel limits are 32 MiB and 24 million pixels per original. The production reverse proxy's request body limit also applies to uploads. The encoder checks dimensions before loading the full raster, processes one source at a time and limits AVIF decoder threads. Each derivative is staged on the same filesystem. The worker checks the source revision again and publishes the index after the WebPs. Concurrent backfills can do duplicate encoding work but publish complete files. Repeated runs reuse a complete set or repair missing or truncated derivatives.

## Deploy on the existing production server

Run in Bash after the reviewed change is on main, using the application account with write access to the checkout, static and media volumes. These commands use the existing Gunicorn unit and trusted shell-compatible environment file described in [production deployment](production-deployment.md).

```bash
set -e
read -r -p 'Installed Abdeen Gunicorn systemd unit > ' abdeen_web_unit
abdeen_checkout=$(systemctl show --property=WorkingDirectory --value "$abdeen_web_unit")
test -f "$abdeen_checkout/manage.py"
cd "$abdeen_checkout"
test "$(git branch --show-current)" = main
git pull --ff-only origin main

set -a
. /etc/abdeen/production.env
set +a
export DJANGO_SETTINGS_MODULE=config.settings_production
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c 'from PIL import features; assert all(features.check(x) for x in ("webp", "avif", "littlecms2")), "Install Pillow with WebP, AVIF and LittleCMS support"'
.venv/bin/python manage.py check --deploy
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart "$abdeen_web_unit"
systemctl is-active "$abdeen_web_unit"
```

This release requires no schema migration, CSS rebuild or search rebuild. The existing Nginx media alias serves the new files. Verify a generated URL from a product page returns HTTP 200 and Content-Type image/webp. The gallery's full-size link should still open the source.

## Audit, backfill and resume

Use the same directory, application account and exported production environment. The audit reads only catalogue image references. The media directory can also contain old imports, existing thumbnails and unrelated uploads.

```bash
# Measure encodings and disk space before writing. Dry-run includes actual encode time.
.venv/bin/python manage.py optimize_product_images --dry-run
df -h "${DJANGO_MEDIA_ROOT:-$PWD/var/production/media}"

# Process every catalogue image, one at a time. Safe to interrupt and rerun.
.venv/bin/python manage.py optimize_product_images

# Check a specific product (repeat --product-id to select more than one).
read -r -p 'Product ID > ' abdeen_product_id
.venv/bin/python manage.py optimize_product_images --dry-run --product-id "$abdeen_product_id"
.venv/bin/python manage.py optimize_product_images --product-id "$abdeen_product_id"

# Alternative for scheduled maintenance windows. Each batch processes at most 50 image records.
.venv/bin/python manage.py optimize_product_images --batch-size 50
read -r -p 'last_image_id from the previous batch > ' abdeen_image_cursor
.venv/bin/python manage.py optimize_product_images --batch-size 50 --after-id "$abdeen_image_cursor"
```

`original` and `optimized` compare the original bytes to the **largest** display preview. `saved` reports the transfer-size difference and can be negative for an already compact original. `all_variants` sums the bytes of all WebPs. Use it to estimate additional storage, allowing headroom for filesystem overhead, temporary files and future revisions. The original remains on disk. Shared references count once within a run. Already cached images contribute to byte totals and count as skipped.

Missing, unreadable and oversized sources are reported with product and image IDs. The command finishes the selected batch and returns nonzero if any failed. Restore the source from its existing backup or correct its permissions, then retry the reported product IDs. Worker-side generation failures also appear in the application log. A rollback to the previous application release can use the same database and media volume.
