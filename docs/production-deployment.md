# Contabo production configuration

This prepares configuration only. No VPS changes, database creation, migrations,
data transfer, media copy or catalogue replacement were performed by this task.
Local development still uses `config.settings`, SQLite and `manage.py runserver`.

## Required environment

Use `DJANGO_SETTINGS_MODULE=config.settings_production` explicitly for **every**
production command and in the Gunicorn service. The WSGI and ASGI entry points
default to production settings when the variable is absent. For a direct local
WSGI or ASGI invocation, set `DJANGO_SETTINGS_MODULE=config.settings`.

Copy `.env.production.example` to a private location outside the checkout, such as
`/etc/abdeen/production.env`. Restrict permissions to the service account/root
(`chmod 600`). Fill it on the server; never commit real values. Django does not
automatically load dotenv files. Supply variables through your service manager
or explicitly export them in the command shell. If using a trusted shell env
file, quote values containing spaces or shell metacharacters:

```bash
set -a
. /etc/abdeen/production.env
set +a
```

Systemd `EnvironmentFile=` and shell files have different quoting rules. Choose
one loader and verify it; never source untrusted env files. Commands below assume
the variables have already been exported and the working directory is the app
checkout. None of these commands logs a secret or password.

| Variable | Requirement/default |
| --- | --- |
| `DJANGO_SECRET_KEY` | Required, independent random key, at least 50 characters. No development fallback. Generate using a password manager or `secrets.token_urlsafe(64)` and store privately. |
| `DJANGO_ALLOWED_HOSTS` | Required comma-separated bare domains/IPs. Include the actual public VPS IP during initial testing, e.g. `203.0.113.10,example.com,www.example.com`. Replace these documentation addresses. No scheme, port or `*`. Bracket IPv6 addresses. |
| `DJANGO_PASSWORD_RESET_HOST` | Optional bare hostname that serves this Django storefront. Include it explicitly in `DJANGO_ALLOWED_HOSTS`. If omitted, reset emails use the Django Site domain. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated full origins, e.g. `http://203.0.113.10` initially, then `https://example.com,https://www.example.com`. Include a port for nonstandard ports. No paths/trailing slash. Empty is valid for same-origin requests. This does not enable CORS. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Required. Use a dedicated PostgreSQL database/role; no embedded credentials or SQLite fallback. |
| `DB_HOST`, `DB_PORT` | Defaults `127.0.0.1`, `5432`. Keep PostgreSQL private, not publicly exposed. |
| `DB_CONN_MAX_AGE` | Default 60 seconds; connection health checks enabled. Oscar's `ATOMIC_REQUESTS=True` is retained, as is the COD view's existing transaction handling. |
| `DB_SSLMODE` | Default `prefer` for local PostgreSQL. Remote PostgreSQL should use verified TLS with appropriate CA provisioning (`verify-full`). Nginx HTTPS does not encrypt database connections. |
| `DJANGO_STATIC_ROOT` | Absolute, dedicated collected-static directory. Default `<checkout>/var/production/static`. Example `/srv/abdeen/static`. |
| `DJANGO_MEDIA_ROOT` | Absolute, dedicated upload directory. Default `<checkout>/var/production/media`. Example `/srv/abdeen/media`. **Does not use or copy local development images automatically.** |
| `DJANGO_SEARCH_INDEX_PATH` | Absolute, dedicated Whoosh directory. Default `<checkout>/var/production/whoosh_index`. Example `/srv/abdeen/search`. Keep private and writable by the service account. |
| `DJANGO_HTTPS_ENABLED` | Default `true`. Explicitly set `false` only for temporary HTTP/IP testing. Controls SSL redirect, secure session/CSRF cookies and HSTS together. |
| `DJANGO_TRUST_PROXY_HEADERS` | Default `true` for the Nginx setup below. Only safe when Gunicorn is inaccessible to untrusted clients and Nginx overwrites `X-Forwarded-Proto`. Set false if no trusted proxy is present. |
| `DJANGO_HSTS_SECONDS` | Default 3600 when HTTPS is enabled; forced to zero in HTTP mode. Start short while testing TLS, then increase deliberately. |
| `DJANGO_HSTS_INCLUDE_SUBDOMAINS`, `DJANGO_HSTS_PRELOAD` | Default false. Keep off until every affected subdomain supports HTTPS and a separate preload decision has been made. Do not preload an IP test deployment. |

Static, media and search paths must be separate, nonoverlapping absolute
directories. The checkout root, filesystem roots and development `media`/`static`
roots are rejected. Production deployment must provision these directories with
the application user as owner. Nginx needs read/traverse permission for static
and media only; do not serve the checkout, environment file, backups or index.
Uploaded files are mode 0644, directories 0755; application/environment secrets
belong outside these public directories.

## HTTP/IP test stage

Set `DJANGO_HTTPS_ENABLED=false`, the real IP in `DJANGO_ALLOWED_HOSTS`, and the
matching HTTP origin if needed. Django will not force HTTPS or require secure
cookies during this stage. HTTP traffic is unencrypted: use it for temporary
smoke testing with test credentials, not real customer checkout.

The production profile always has `DEBUG=False`. Static and media must be served
by Nginx, not Django's development file-serving URLs.

Example Nginx **HTTP test** server template (review and install separately):

```nginx
server {
    listen 80 default_server;
    server_name _;
    return 444;
}
server {
    listen 80;
    server_name 203.0.113.10 example.com www.example.com;
    client_max_body_size 20m;

    location /static/ {
        alias /srv/abdeen/static/;
        autoindex off;
        add_header X-Content-Type-Options nosniff always;
    }
    location /media/ {
        alias /srv/abdeen/media/;
        autoindex off;
        add_header X-Content-Type-Options nosniff always;
    }
    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

Use matching aliases if environment paths differ. Keep file locations static:
never pass uploaded media to an interpreter or enable directory listing. Keep
Gunicorn bound to loopback (or a private Unix socket). Firewall its port and
PostgreSQL; expose only the intended Nginx HTTP/HTTPS ports. Never copy a client's
`X-Forwarded-Proto` unchanged to Django.

## Startup commands for a later authorized deployment

### ARD discovery on the HTTPS storefront

The public HTML head links to `/.well-known/ard.json`. The existing catch-all
Django proxy serves this path unless a static, dotfile, or ACME location takes
precedence. In that case add the following exact location to the storefront's
HTTPS server, using the same upstream and proxy headers as its application location.
Keep the existing HTTP certificate challenge handler for `/.well-known/acme-challenge/`.

```nginx
location = /.well-known/ard.json {
    proxy_pass http://127.0.0.1:8001;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Real-IP $remote_addr;
}
```

At rollout, run `nginx -t`, check certificate renewal with the site's ACME
client dry run, and verify the canonical HTTPS manifest returns 200,
`application/json`, public caching and no cookie. The catalogue URL in the
entry must resolve directly to public HTML.

The local validation used JSON Schema Draft 2020-12, selecting
`#/$defs/ArdManifest` inside the official entry schema at revision
`03063a3c15a16ddf26e9772211b73fec1883590a`
(SHA-256 `b97545500e1d4f2771ac71e7d00b5065d66b552e688c68788fac8bb1692f4109`).
Lighthouse checks the discovery locations and manifest contents. Its media-type
check can warn about `text/html`, the actual type of the catalogue.
[Pinned schema](https://github.com/ards-project/ard-spec/blob/03063a3c15a16ddf26e9772211b73fec1883590a/spec/schemas/ard-entry.schema.json) ·
[Lighthouse ARD audit](https://github.com/GoogleChrome/lighthouse/blob/main/core/audits/agentic/ard-schema.js)

### Application startup

```bash
# On the server in its own virtualenv, after review:
.venv/bin/python -m pip install -r requirements.txt
npm ci
npm run build:css

# These validate configuration. They do not migrate/import data.
.venv/bin/python manage.py check --settings=config.settings_production
.venv/bin/python manage.py check --deploy --settings=config.settings_production

# Writes only the configured STATIC_ROOT; execute during deployment, not locally
# against production paths. Static assets are not product media.
.venv/bin/python manage.py collectstatic --noinput --settings=config.settings_production

# Run in a managed service with the private environment supplied:
.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8001 --workers 2 \
  --timeout 60 --error-logfile -
```

Supply the environment through a service manager for persistent operation; do
not rely on a temporary interactive shell. Set its `WorkingDirectory` to the
checkout and its environment module to `config.settings_production`.

No data-migration command is prescribed or executed here. PostgreSQL provisioning,
schema migrations, transfer of the 350 products and their media, and updating
the Django Site domain require a separately reviewed data migration plan and
backup. The server cannot serve the catalogue from an empty PostgreSQL database.

After the database/media have been populated through that later approved plan:

```bash
.venv/bin/python manage.py rebuild_index --noinput --settings=config.settings_production
```

Whoosh's existing backend is preserved; the index is not a database or media
backup. Keep indexing as a single controlled writer; rebuild after catalogue
or stock/category changes. The current application disables automatic save-time
index writes. Search directory ownership must allow the app to read the index
and the indexing command to replace it.

## HTTPS transition

Install and verify the certificate in Nginx, add its TLS listener and an HTTP to
HTTPS redirect, then set `DJANGO_HTTPS_ENABLED=true` and change trusted origins to
HTTPS. Keep Nginx's `$scheme` header override on the TLS listener. Restart Gunicorn
with the updated environment and run `check --deploy` again. HSTS and secure
cookies are enabled only in this mode. Once TLS is stable, consider raising HSTS
to 31536000; subdomains and preload remain opt-in. Rollback of HSTS takes time
because browsers retain it.

An HTTP-only profile intentionally produces Django deployment warnings for SSL
redirect, secure cookies and HSTS. Do not silence those checks; eliminate them
by completing the HTTPS transition.

The default HTTPS profile intentionally retains `security.W005` and
`security.W021`: subdomain HSTS and preload remain disabled until their wider
impact is confirmed. They are not silenced and do not require enabling those
options prematurely.

## Existing behavior and email

Oscar apps/authentication, COD order placement, regular-price discounts, the
availability-only stock policy, fixed 2.00 JOD shipping and the search backend
are inherited unchanged. All 350 local catalogue products remain unavailable;
this profile does not enable products or import data.

Existing email variables remain supported: `EMAIL_BACKEND`, `EMAIL_HOST`,
`EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`,
`EMAIL_USE_SSL`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL`, `SERVER_EMAIL`, and
`ABDEEN_ORDER_NOTIFICATION_EMAILS`. The example intentionally has no merchant
recipients. Set the actual recipients explicitly before taking orders. Configure
SMTP credentials privately; do not enable both TLS and SSL. Console email is the
inherited default and does not deliver order confirmations. Console messages can
contain order details, so restrict service-log access. No real email is sent by
the configuration tests.

## Checks and limitations

Configuration tests run under the development test runner with disposable
SQLite/search data; they validate environment parsing, proxy redirects/HSTS,
HTTP cookies, origins, paths and preservation of Oscar configuration. They do
not claim a PostgreSQL connection or server deployment has been tested.

Local verification for this change: 225 configuration/business regression tests
passed; development and production system checks passed; Gunicorn's
`--check-config` passed; `pip check` passed. Production `check --deploy` completed
with the deliberate warnings described above (two in HTTPS mode, four in HTTP
mode). No migrations or production PostgreSQL connections were run. The local
SQLite database checksum remained identical.

```bash
.venv/bin/python manage.py test config.test_settings_production config.test_checkout \
  config.test_shipping config.test_accounts config.test_sale_pricing \
  config.test_product_detail config.test_basket catalogue_import.tests --noinput
```

Reference: Django's [deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/),
[proxy/security settings](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header),
and [PostgreSQL requirements](https://docs.djangoproject.com/en/5.2/ref/databases/#postgresql-notes).

For releases that introduce or rebuild catalogue WebP previews, follow the [product image deployment and backfill commands](product-image-optimization.md).

## Agentic browsing release on an existing installation

Use the installed storefront service, its existing TLS configuration and its production environment file. This release changes Django routes, templates and two existing JavaScript files. It needs `collectstatic`. The diff introduces no migrations, index changes, dependencies or Tailwind classes.

### Enable the Chrome trial

1. Sign in to the Chrome Origin Trials console, open **WebMCP**, choose **Register**, and enter `https://abdeenwatches.com` as the web origin. Select first-party usage, leave subdomain matching off for the apex storefront, accept the terms and copy the issued token. Register a separate HTTPS staging origin if it needs an unflagged trial. ChromeStatus records desktop experimentation from M149 with an extension through M162. Check the issued token's expiry and the console before each renewal. [WebMCP trial](https://developer.chrome.com/origintrials/#/view_trial/4163014905550602241) · [ChromeStatus](https://chromestatus.com/feature/5117755740913664)
2. In the canonical TLS virtual host, deliver the following response header on the HTML pages that expose tools. Replace the placeholder with the issued token. Put the directive alongside the existing effective `add_header` directives so Nginx header inheritance preserves security headers, including HSTS. If an HTML location defines its own headers, include the trial header there too. [Chrome token integration](https://developer.chrome.com/docs/web-platform/origin-trials)

   ```nginx
   add_header Origin-Trial "PASTE_ISSUED_FIRST_PARTY_TOKEN_HERE" always;
   ```
3. Use the exact ARD proxy location above only if the catch-all does not reach Django. Preserve the existing HTTP `/.well-known/acme-challenge/` handler. The registration token applies to browser tools. The discovery documents work independently.
4. For a selective rollout, set `ABDEEN_WEBMCP_SEARCH_ENABLED` and `ABDEEN_WEBMCP_PRODUCT_DETAILS_ENABLED` independently to `true` or `false` in the service environment. Both default to `true`. Restart the application after changes and invalidate any cached storefront HTML containing stale annotations.

### Release commands

After review and merge, run in Bash as the existing deploy account. Enter the installed unit and reviewed commit ID when prompted. Supply the production environment to the unit as in the existing deployment. Install the reviewed Nginx configuration before its syntax check.

```bash
set -euo pipefail
read -r -p 'Installed storefront systemd unit: ' abdeen_web_unit
read -r -p 'Reviewed production commit ID: ' abdeen_release
abdeen_checkout=$(systemctl show -p WorkingDirectory --value "$abdeen_web_unit")
test -f "$abdeen_checkout/manage.py"
cd "$abdeen_checkout"
test "$(git branch --show-current)" = main
test -z "$(git status --porcelain)"
git fetch origin main
git merge-base --is-ancestor "$abdeen_release" origin/main
git merge --ff-only "$abdeen_release"
test "$(git rev-parse HEAD)" = "$(git rev-parse "${abdeen_release}^{commit}")"
set -a
. /etc/abdeen/production.env
set +a
export DJANGO_SETTINGS_MODULE=config.settings_production
.venv/bin/python manage.py check --deploy
sudo nginx -t
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart "$abdeen_web_unit"
systemctl is-active "$abdeen_web_unit"
sudo systemctl reload nginx
# On a Certbot-managed host, exercise the installed renewal configuration.
sudo certbot renew --dry-run
origin=https://abdeenwatches.com
curl -fsS -D - "$origin/llms.txt"
curl -fsS -D - "$origin/.well-known/ard.json"
curl -fsS -D - -o /dev/null "$origin/catalogue/"
curl -fsS "$origin/catalogue/" | grep 'rel="ard"'
```

Expect direct 200 discovery responses, the correct text/JSON media types, public one-hour caching and no Set-Cookie. Check the catalogue HTML response for the issued Origin-Trial header. In an unflagged, eligible Chrome build, verify **Application → Frames → top → Origin Trials** reports a valid WebMCP token. Inspect search on the catalogue, both tools on a public product, and neither on basket and login. Complete an ordinary search on production-like Safari. On rollback, disable the affected tool, restart the same unit and refresh any HTML caches. Pin and redeploy the prior reviewed release with its matching static assets if a code rollback is required.
