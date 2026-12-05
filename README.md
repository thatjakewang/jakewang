# jakewang.dev

Personal project site and its backend, served as one app from one origin: the
home page at `/`, the Tesla dashboard at `/mytesla/` (rendered server-side from
the database), and Markdown articles under `/kintone/`. The only API is
`/api/tesla/*`, and it is write-only — iPhone Shortcuts log records there with
an API key.

Mostly not a traffic-facing site: there is no analytics. Every response is
`noindex` except the home page and the articles under `/kintone/`, which
search engines may index; `/sitemap.xml` lists them. `/robots.txt` turns the AI training crawlers away,
lets AI search (OAI-SearchBot, PerplexityBot) in, and points to the sitemap.

## Stack

- **FastAPI** — web framework (pages *and* API)
- **Jinja2** — server-rendered page shells
- **PostgreSQL** + **SQLAlchemy** (driver: **psycopg 3**) — storage
- **uvicorn** — ASGI server
- **python-frontmatter** + **Markdown** + **Pygments** — the articles

## Authentication

One credential, one direction: `x-api-key` on the write endpoints, used
by iPhone Shortcuts. Everything the site serves to a browser is public, so
there is no login, no session, and no user table.

There used to be a browser login — a signed session cookie and an scrypt
password hash — built for private pages that were never added. It guarded
nothing, so it went. Reintroducing it means bringing back `itsdangerous`,
`python-multipart`, a session middleware, and two required secrets in `.env`;
worth knowing before adding a page that needs it.

```env
SHORTCUT_API_KEY=<the key your Shortcuts send>
```

A request without the header — or with the wrong one — gets a JSON 401 before
the payload is even validated.

## Project Layout

```text
app/
  main.py          # FastAPI app: static mount, page routes, middleware, rate limiter
  config.py        # pydantic-settings configuration (.env)
  database.py      # engine + per-request session
  dependencies.py  # x-api-key verification (the only credential)
  templating.py    # the Jinja environment, its globals, and the number filters
  utils.py         # row serialization, response envelope, date helpers
  tesla.py         # the writes and their undo, and the queries behind the dashboard
  posts.py         # Markdown articles: parsing, validation, category routes
posts/             # the articles, one folder per category (posts/kintone/*.md)
templates/         # Jinja page shells (base, about, dashboard, article list + page, error) and shared macros
static/            # The JS/CSS the browser gets, plus favicons and article images — no build step
tests/             # pytest: period maths, write rules, article parsing, response headers and error pages
schema.sql         # reference DDL for rebuilding the database
```

The dashboard is rendered server-side: `/mytesla/` calls `get_dashboard()`,
which resolves twelve queries in one session, and Jinja prints the numbers
straight into the HTML. The page
ships one small script of its own, `static/js/tesla.js` for the period
switch, the chart's view switch and its hover readout; the only other scripts on the site are `static/js/nav.js` for the
mobile menu and `static/js/theme.js` for the light and dark themes (light by
default; the header's toggle switches, and the choice is kept in the browser). Nothing needs a redeploy when new
records land, and nothing needs a second round trip either. It is KPI figures,
tables and one chart.

The period switch (`This month` / `Last 90 days` / `Last 12 months`) is a
client-side toggle: `get_period_summary()` queries every window up front (plus
the prior month for the comparison), all of them are rendered, and
`static/js/tesla.js` only shows the selected one. The URL never changes.

The Monthly Cost chart shows charging and other costs for the last twelve
calendar months as stacked columns. It is plain HTML and CSS — the template
sets each bar's height as a percentage — so it renders without JavaScript and
needs no chart library, which the Content-Security-Policy would not load from
another host anyway. An `All costs` / `Charging only` switch changes the view: the second
draws charging against its own axis, so one large expense such as insurance
doesn't flatten every other month. Both views are rendered up front, like the
periods. The same numbers are in a table under the chart.

A period's total cost covers its calendar window. Its distance and per-km
figures cover the span between two odometer readings — the last one before the
window and the last one inside it — and count only the costs recorded in that
span, so numerator and denominator always describe the same stretch of driving.
The panel prints the reading dates it used.

### Articles

An article is a Markdown file under `posts/<category>/` with `title`, `date`
and `category` in its front matter; `slug`, `tags`, `description`,
`updated`, `image` and `image_alt` are optional. The meta description defaults to the opening sentences of the first
paragraph, up to 160 characters.
`image` is the name of a file in `static/images/posts/` (for example
`image: kyoto.jpg`): it is shown under the article's title and replaces the
site-wide share image in that article's link preview, and `image_alt` describes
it. To replace an image, use a new file name — the old one is cached for a year.
A category can name a default image in `CATEGORIES`, shown on each of its
articles that sets none; every Kintone article shows the share image this way.
`updated` is the date of the last revision: it is shown beside the publish
date and feeds the sitemap's `lastmod` and the JSON-LD `dateModified`. Categories
are declared in `CATEGORIES` in `app/posts.py` (currently just `kintone`), and
each gets a list page and one page per article. Under each article is a
"Related posts" list: up to three others in the category that the body doesn't
already link to, those sharing the most tags first, then the newest. A file that fails validation is
logged and skipped rather than breaking the list. Files are re-read when they
change, so publishing is `git pull` — no restart.

The home page, article list and article pages are the only indexable responses: their
routes send `X-Robots-Tag: all` and pass `indexable` to the template, which
drops the `noindex` meta tag and adds a canonical link and a meta description.
Article pages also carry schema.org JSON-LD (`BlogPosting` and
`BreadcrumbList`), and indexable pages carry Open Graph tags for link
previews, using one share image (`static/images/share.png`, drawn from
`share.svg` beside it) unless an article sets an `image` of its own. Every page has the Google Search Console verification tag.
Everything else, including a 404 under `/kintone/`, keeps the site-wide
`noindex, nofollow`. Canonical links and the sitemap
are built from `SITE_URL`, never from the request's hostname.

## Environment Variables

All configuration is loaded via `pydantic-settings` from `.env` (or environment variables). Create a `.env` file with the following (defaults exist for some):

```env
DATABASE_URL=postgresql://user:password@host:port/dbname
SHORTCUT_API_KEY=your_api_key
APP_TIMEZONE=Asia/Taipei
SITE_URL=https://jakewang.dev
```

`DATABASE_URL` and `SHORTCUT_API_KEY` have no defaults — a deployment that
forgot either fails to boot instead of running against the wrong database or
an open write API. `APP_TIMEZONE` and `SITE_URL` fall back to the values above.

## Setup & Run

```bash
uv venv --seed -p 3.12 .venv  # or: python3.12 -m venv .venv (--seed adds pip)
source .venv/bin/activate
pip install -r requirements.lock   # fully pinned; use requirements.txt for top-level only
uvicorn app.main:app --reload
```

Python is **3.12**, because that is what the Droplet runs (Ubuntu 24.04's
system Python). `.python-version`, ruff's `target-version` and the CI job all
follow it. Code that needs a newer Python would pass on a newer local
interpreter and then fail in production, so move all of them, and the server,
together.

The site is then at **http://localhost:8000** and the API under `/api/`.

Interactive API docs (`/docs`, `/redoc`, `/openapi.json`) are disabled on purpose —
see `app/main.py`. Use the endpoint tables below as the reference.

Dependencies: `requirements.txt` lists the ten packages this app actually
chose; `requirements.lock` is the fully pinned set — those ten plus everything
they pull in — and is what gets installed. Regenerate it after changing a pin:

```bash
uv pip compile requirements.txt -o requirements.lock \
    --python-version 3.12 --python-platform x86_64-unknown-linux-gnu
```

The two flags resolve for the Droplet, not for the machine you run it on.
Without them, a lock compiled on a Mac leaves out `greenlet`, which SQLAlchemy
needs only on Linux x86_64. The lock still installs fine on a Mac.

Keeping them current is automated, but nothing merges by itself:

- **Every Monday, `.github/workflows/deps.yml`** runs `pip-audit` on the lock
  and fails (GitHub emails you) on any known vulnerability. It also runs
  `.github/scripts/upgrade-deps.sh`, which moves every pin in
  `requirements.txt` and `requirements-dev.txt` to the newest versions that
  resolve together and recompiles the lock. If anything changed and the lint
  and tests pass, it pushes the result to `deps/weekly-upgrade` and opens an
  issue with a one-click link to open the pull request. You open it, CI runs
  on it, and merging deploys. Run it any time from the Actions tab.
- **Dependabot** (`.github/dependabot.yml`) opens PRs for new versions of the
  GitHub Actions the workflows use. It cannot do the Python side, because it
  does not read `requirements.lock`.

There is a small test suite, and GitHub Actions runs it together with the
linter on every push and pull request (`.github/workflows/deploy.yml`). A push
to `main` that fails either one is not deployed. To run them locally first:

```bash
pip install -r requirements-dev.txt   # pytest and ruff; local only, never on the server
pytest tests
ruff check .                          # rules are in ruff.toml
```

The tests need no database — they cover the period date windows, the odometer
span, the write rules, and article parsing, all without a query.

### Frontend assets

There is no build step and no Node.js anywhere: `static/` holds the actual
JavaScript and CSS the browser receives, and editing a file there is the whole
deployment. esbuild used to minify sources from a `frontend/` directory into
committed `.min.*` files; that saved ~3KB gzipped per first visit and cost a
rebuild-and-commit step on every change, so it was dropped along with Chart.js.

Assets are served with a one-year `Cache-Control` and a `?v=<mtime>`
cache-buster, so an edit reaches browsers on the next page load.

## Deployment

The site lives at `/var/www/jakewang`, served by uvicorn behind nginx and
managed by systemd. uvicorn needs `--proxy-headers` (and
`--forwarded-allow-ips`), or the rate limiter counts every request as coming
from the proxy's IP.

The server's own config (nginx site, systemd unit, sudoers rule) is copied in
[`deploy/`](deploy/README.md), along with the steps to rebuild the Droplet from
scratch and `deploy/check-drift.sh`, which compares those copies with what is
live.

The database is backed up every night: an encrypted `pg_dump` on the Droplet,
collected into the private `jakewang-backups` repo. See
[deploy/README.md](deploy/README.md#backups) for how it works, and that repo's
README for the key and for restoring.

Two accounts on the Droplet, neither of them root:

- **`www-data` runs the app.** Set by the drop-in
  `/etc/systemd/system/jakewang.service.d/run-as.conf` (`User=`/`Group=`). It can
  read the code and `.env` but write none of it, so a bug in the app cannot
  rewrite the app.
- **`deploy` owns the code.** `/var/www/jakewang` (including `.git` and `.venv`)
  belongs to it, `.env` is `deploy:www-data` mode 640, and its only sudo right
  is `systemctl restart jakewang` (`/etc/sudoers.d/jakewang-deploy`). Do
  `git pull` and `pip install` as `deploy`, never as root, or root-owned files
  appear that the next automatic deploy cannot overwrite.

### Automatic (push to `main`)

Deploying is `git push` to `main`. Once the lint and tests pass, the `deploy`
job in `.github/workflows/deploy.yml` SSHes into the Droplet as `deploy` and:

1. fetches and fast-forwards `/var/www/jakewang` to the pushed commit
   (`git merge --ff-only`). If the server's checkout has local edits or has
   diverged, it stops instead of overwriting them. Fix the server, then re-run;
2. runs `pip install -r requirements.lock` only when the lock file changed;
3. restarts the `jakewang` service and checks that it is active;
4. curls `https://jakewang.dev/health`, retrying for about 30 seconds, and
   fails the run if it never answers ok.

Watch it with `gh run watch`. It can also be started by hand from the Actions
tab (**Run workflow**), which redeploys the current `main`.

It reads four repository secrets: `DEPLOY_HOST`, `DEPLOY_USER`,
`DEPLOY_SSH_KEY` (a private key used for nothing else, whose public half is in
`/home/deploy/.ssh/authorized_keys` on the Droplet) and `DEPLOY_KNOWN_HOSTS` (the output
of `ssh-keyscan <host>`). An optional `DEPLOY_PORT` defaults to 22. If the
Droplet is rebuilt or its host key changes, update `DEPLOY_KNOWN_HOSTS`, or
every deploy fails at the SSH step.

Schema migrations are **not** part of it. Run them by hand as described in
[Database Schema & Migrations](#database-schema--migrations).

### Manual

The same steps by hand, for when Actions is unavailable. Log in as root, then
switch to `deploy` first:

```bash
sudo -iu deploy
cd /var/www/jakewang
git pull
source .venv/bin/activate
pip install -r requirements.lock   # only when the lock changed
sudo systemctl restart jakewang
```

Then verify, in this order:

```bash
systemctl status jakewang --no-pager
curl -fsS https://jakewang.dev/health    # {"status":"ok","database":"ok"}
```

...and open `/mytesla/` in a browser. The dashboard is rendered server-side, so
a missing number means a query that failed while rendering — there is no
client-side fetch to inspect in the console, and the page is either right or
visibly wrong. Finish by logging one record from Shortcuts, which is the only
thing that writes.

To roll back, `git revert` the bad commit and push; the revert deploys like any
other commit. Every commit is deployable on its own.

What this deployment does **not** need:

- **A build step.** `static/` is served exactly as committed — no Node, no npm,
  no bundler. Editing a file under `static/` is the whole frontend deployment.
- **More than two secrets.** `.env` needs `DATABASE_URL` and
  `SHORTCUT_API_KEY`. It is read once at startup, so editing it means a restart.

One thing to watch: **`pip install` never removes anything.** When a dependency
leaves `requirements.lock`, the old package stays in the venv, and the
environment quietly drifts from the file that is supposed to describe it:

uv is not installed on the Droplet. To see what has drifted, and remove it as
`deploy`:

```bash
cd /var/www/jakewang
comm -23 <(.venv/bin/pip freeze | sort) <(grep -E '^[A-Za-z]' requirements.lock | sort)
.venv/bin/pip uninstall -y <package> ...
.venv/bin/pip check                  # must say "No broken requirements found"
sudo systemctl restart jakewang
```

The venv was last brought back in line on 2026-12-05. That removed ten
leftovers (Flask, gunicorn, psycopg 3 and their dependencies) and showed that
the lock itself was missing `greenlet`, hence the platform flags above.

## Database Schema & Migrations

`schema.sql` is the reference DDL for every table the API uses. Rebuild an empty
database with:

```bash
psql "$DATABASE_URL" -f schema.sql
```

Schema changes are delivered as migration scripts in `migrations/`, a
directory that only exists while a script is pending. The workflow:

1. Deploy code that works with both the old and the new schema (see
   [Deployment](#deployment)).
2. Run the script on the production server. `DATABASE_URL` lives in `.env`,
   which the app reads at startup but never exports into the shell — activating
   the venv does *not* set it. Pull it out with the same parser the app uses;
   `source .env` breaks on any line that is not exactly `KEY=value`:

   ```bash
   cd /var/www/jakewang
   source .venv/bin/activate
   export DATABASE_URL="$(python -c "from dotenv import dotenv_values; print(dotenv_values('.env')['DATABASE_URL'])")"
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/<script_name>.sql
   ```

3. Update `schema.sql` to match, then delete the script — git history keeps the
   record. Applied so far: `add_tesla_recent_columns.py` (2026-06-03),
   `add_odometer_readings.py` (2026-06), `drop_payment_method.py` (by 2026-06-28),
   `drop_daily_expenses.py` (2026-08-28),
   `add_data_integrity_constraints.sql` (by 2026-08-29).

No migrations are pending.

To check whether a constraint-adding migration has already been applied, list
what the tables actually carry:

```bash
psql "$DATABASE_URL" -c "SELECT conrelid::regclass AS tbl, conname
  FROM pg_constraint WHERE contype = 'c' ORDER BY 1, 2;"
```

## Endpoints

**The API is write-only.** It exists so iPhone Shortcuts can log records (and
take the last one back); the
dashboard reads nothing over HTTP, because it is rendered server-side from the
same queries. Those read endpoints existed while the page fetched its own data
and were removed once nothing called them — the queries live on as plain
functions in `app/tesla.py`, called by `get_dashboard()`.

### Public

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check (pings the DB; 503 if unreachable) |
| GET | `/robots.txt` | Allows search engines and AI search, blocks the AI training crawlers, names the sitemap |
| GET | `/sitemap.xml` | The home page, article lists and articles, on the canonical origin |

> Note: all tables carry an `id` (SERIAL) column, which is what the writes return.

> Rate limiting: pages and the API are capped at 600 requests/minute per client
> IP (in-memory, via slowapi); `/health`, `/robots.txt` and `/sitemap.xml` are exempt. Static
> assets and 404s are not counted — slowapi only limits requests that match a
> route — so throttle those in nginx if it ever matters. Behind a reverse proxy,
> run uvicorn with `--proxy-headers` (and `--forwarded-allow-ips`) so the real
> client IP is used.

### Protected (Header: `x-api-key`)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/tesla/charging-records` | Create a charging record |
| POST | `/api/tesla/car-expenses` | Create a car expense |
| POST | `/api/tesla/odometer` | Log a total-odometer reading |
| DELETE | `/api/tesla/charging-records/latest` | Delete the last charging record logged |
| DELETE | `/api/tesla/car-expenses/latest` | Delete the last car expense logged |
| DELETE | `/api/tesla/odometer/latest` | Delete the last odometer reading logged |

**Retries are safe.** A `POST` identical to a record created in the last two
minutes returns that record's `id` and inserts nothing, so a Shortcut that
timed out and ran again does not log the charge twice. Two genuinely identical
records (the same toll twice) have to be logged more than two minutes apart.

### POST `/api/tesla/charging-records`

```json
{
  "charge_date": "2026-05-09",
  "provider": "Tesla Supercharger",
  "amount": 150,
  "kwh": 30.5
}
```

Response includes `id`:

```json
{
  "status": "success",
  "message": "Charging record created",
  "data": { "id": 123, "charge_date": "2026-05-09", "provider": "...", "amount": 150, "kwh": 30.5 }
}
```

### POST `/api/tesla/car-expenses`

```json
{
  "date": "2026-05-09",
  "item": "Insurance",
  "amount": 25000
}
```

Response includes `id`:

```json
{
  "status": "success",
  "message": "Car expense created",
  "data": { "id": 45, "date": "2026-05-09", "item": "Insurance", "amount": 25000 }
}
```

### POST `/api/tesla/odometer`

```json
{
  "reading_km": 23120,
  "reading_date": "2026-06-09"
}
```

`reading_date` is optional (defaults to today). The dashboard's cost-per-km
automatically follows the latest reading.

An odometer only counts up, so a reading lower than an earlier-dated one, or
higher than a later-dated one, is refused with a 422 — it is a typo, and one
bad reading would skew every per-km figure.

### DELETE `/api/tesla/<resource>/latest`

Removes the most recently *inserted* record of that kind (highest `id`,
whatever date it carries) and returns it, so the Shortcut can show what went.
404 when the table is empty. This is the undo for a mistyped entry; unlike the
writes it is not retry-safe — calling it twice deletes two records.

```json
{
  "status": "success",
  "message": "Odometer reading deleted",
  "data": { "id": 88, "reading_km": 2312, "reading_date": "2026-06-09" }
}
```

## Pages

| Path | Description |
|------|-------------|
| `/` | Home — every article from every category, newest first |
| `/about/` | About and résumé — unlisted: nothing links to it, and it is `noindex` and absent from the sitemap. Edit the `{% set %}` blocks at the top of `templates/about.html` |
| `/mytesla/` | Tesla cost dashboard, server-rendered |
| `/kintone/` | Kintone articles, newest first |
| `/kintone/<slug>/` | One article |

## Caching

`Cache-Control` is set by one middleware in `app/main.py`, by kind of response:

| Kind | max-age | Why |
|------|---------|-----|
| `/static/*` | 1 year | URLs carry a `?v=<mtime>` cache-buster, so this is safe |
| HTML pages | 60s | The dashboard's numbers are rendered into them; articles follow the same window |

Only `GET`s that return 200 get a window at all, so the API's writes never do.
Requests carrying `x-api-key` are never marked publicly cacheable either, nor
is any response that sets a cookie. Nothing on the site is private any more, so
there is no `no-store` tier left.

The same middleware sets the security headers, including a
`Content-Security-Policy` that only allows same-origin scripts, styles and
images. An article that embeds an image or script from another host needs that
policy widened in `app/main.py`.

There is **no CORS layer**: pages and API share an origin, so nothing
cross-origin happens. Adding one back would quietly re-open the write API to
other sites — don't, unless something genuinely needs to call it from elsewhere.
