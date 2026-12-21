# cPanel Passenger deployment

MarketingIQ can run on cPanel's Python/Passenger application manager through a narrow WSGI
compatibility layer. The application itself remains FastAPI/ASGI; `marketingiq_wsgi.py` adapts
the guarded production ASGI application to the WSGI callable Passenger expects.

Do not use `passenger_wsgi.py` as MarketingIQ's startup file. CloudLinux/cPanel may generate that
filename as its own loader wrapper, so using the same name for application code can make the
generated wrapper recursively load itself.

The current MarketingIQ API uses ordinary HTTP request/response routes and has no WebSocket routes.
If WebSockets are added later, use a native ASGI deployment instead of the WSGI adapter for those
features.

## cPanel application values

For the Barmageyat deployment shown in cPanel, use:

```text
Python version: 3.12.14
Application root: marketingiq
Application URL: marketingiq.barmageyat.net
Application startup file: marketingiq_wsgi.py
Application Entry point: application
```

The resulting application root is expected to be under the account home directory, for example
`/home/<cpanel-user>/marketingiq`. Use the exact home path shown by cPanel rather than assuming a
username.

## Repository files

The application root must contain the repository checkout, including:

```text
marketingiq_wsgi.py
pyproject.toml
src/
migrations/
alembic.ini
```

If cPanel creates a `passenger_wsgi.py` wrapper in the application root, leave that generated file
under cPanel's control rather than replacing it with repository application code.

Install the project into the Python 3.12 virtual environment created by cPanel:

```bash
python -m pip install --upgrade pip
python -m pip install .
```

The project dependency set includes `a2wsgi`, which exposes the FastAPI application as the WSGI
callable named `application`.

## Startup behavior

Passenger loads `marketingiq_wsgi.py` through cPanel's generated wrapper. The module immediately
runs the guarded `marketingiq.api.production:create_production_app` factory so invalid production
configuration still fails closed during startup.

The `a2wsgi.ASGIMiddleware` adapter itself is created lazily inside the Passenger worker on the
first request. This avoids carrying adapter event-loop/thread state across Passenger's pre-fork
worker creation while preserving the same WSGI entrypoint.

Production startup requires:

- `APP_ENV=production`;
- a valid database URL and non-example auth secret;
- declared backup strategy and retention;
- a recorded restore rehearsal date;
- valid optional integration configuration when those integrations are enabled.

The Passenger entrypoint does not run Alembic migrations, create backups, install cron jobs, or send
outbound messages.

## Environment variables

Configure production environment variables through cPanel's Python application environment-variable
controls or another hosting-supported secret mechanism. Do not commit a production `.env` file.

Before application startup, the required core configuration includes:

```text
APP_ENV=production
MARKETINGIQ_PROJECT_ROOT=/home/<cpanel-user>/<application-root>
DATABASE_URL=mysql+pymysql://USER:PASSWORD@HOST:3306/DATABASE?charset=utf8mb4
AUTH_SECRET=<at-least-32-random-characters>
DATABASE_BACKUP_STRATEGY=provider_managed
DATABASE_BACKUP_RETENTION_DAYS=7
DATABASE_RESTORE_TEST_DATE=YYYY-MM-DD
```

`MARKETINGIQ_PROJECT_ROOT` should point to the directory containing both `alembic.ini` and
`migrations/`. The schema readiness check also falls back to the process working directory and
the source checkout, but setting this value explicitly avoids depending on Passenger's working
directory when the package is installed into a virtual environment.

Do not enter a fake restore-test date merely to satisfy startup. Complete the restore rehearsal
first and record its actual successful date.

## Database compatibility gate

Do not run `alembic upgrade head` on the hosting database until its actual engine/version has been
identified with:

```sql
SELECT VERSION();
```

The current hosted CI migration chain is validated on MySQL 8.0.46. A MariaDB server may be
protocol-compatible through PyMySQL but must be validated separately before production migration.

## First administrator

After `alembic upgrade head` succeeds, create the first organization administrator from the cPanel
Terminal inside the application's virtual environment:

```bash
MARKETINGIQ_ADMIN_PASSWORD='<at-least-12-characters>' \
  python -m marketingiq.jobs.create_admin --email you@example.com \
  --org-name "Barmageyat" --org-slug barmageyat
```

Then sign in at `https://marketingiq.barmageyat.net/`.

## Scheduled jobs (cron)

Automation only runs when cPanel **Cron Jobs** call the job modules. Cron does not see the
`SetEnv` values from `.htaccess`, so each line loads them first. Replace the paths if your
application root differs:

```bash
*/15 * * * * cd /home/<cpanel-user>/<application-root> && . /home/<cpanel-user>/virtualenv/<application-root>/3.12/bin/activate && eval "$(python -m marketingiq.jobs.print_htaccess_env)" && python -m marketingiq.jobs.run_company_discovery >> /home/<cpanel-user>/logs/miq-discovery.log 2>&1
*/15 * * * * cd /home/<cpanel-user>/<application-root> && . /home/<cpanel-user>/virtualenv/<application-root>/3.12/bin/activate && eval "$(python -m marketingiq.jobs.print_htaccess_env)" && python -m marketingiq.jobs.run_automation_policies >> /home/<cpanel-user>/logs/miq-automation.log 2>&1
*/15 * * * * cd /home/<cpanel-user>/<application-root> && . /home/<cpanel-user>/virtualenv/<application-root>/3.12/bin/activate && eval "$(python -m marketingiq.jobs.print_htaccess_env)" && python -m marketingiq.jobs.run_follow_ups >> /home/<cpanel-user>/logs/miq-follow-ups.log 2>&1
*/10 * * * * cd /home/<cpanel-user>/<application-root> && . /home/<cpanel-user>/virtualenv/<application-root>/3.12/bin/activate && eval "$(python -m marketingiq.jobs.print_htaccess_env)" && python -m marketingiq.jobs.run_mailbox_engagement >> /home/<cpanel-user>/logs/miq-mailbox.log 2>&1
*/5 * * * * cd /home/<cpanel-user>/<application-root> && . /home/<cpanel-user>/virtualenv/<application-root>/3.12/bin/activate && eval "$(python -m marketingiq.jobs.print_htaccess_env)" && python -m marketingiq.jobs.run_campaign_agent >> /home/<cpanel-user>/logs/miq-agent.log 2>&1
*/20 * * * * cd /home/<cpanel-user>/<application-root> && . /home/<cpanel-user>/virtualenv/<application-root>/3.12/bin/activate && eval "$(python -m marketingiq.jobs.print_htaccess_env)" && python -m marketingiq.jobs.run_marketing_employee >> /home/<cpanel-user>/logs/miq-employee.log 2>&1
```

Each deploy adds the campaign agent, reply detection (mailbox) and follow-up jobs if they are
missing, and reports whether `IMAP_HOST`, `IMAP_USERNAME` and `IMAP_PASSWORD` are set.

The campaign agent job advances agent runs while the agent page is closed and sends approved
emails at the recipient's working hour; without it, approved emails go out only while the agent
page is open.

Each job only acts on rules that are due, so a 15-minute cron interval is safe; the jobs take a
database lock so overlapping runs are skipped.

## Meetings and calendars (Google and Microsoft 365)

Each user connects their own calendar on the **Meetings** page. Free times come from it, and
meetings booked on their booking page (`/book/<link>`) or scheduled from a reply are created in it
with a Google Meet or Microsoft Teams link; the calendar sends the invitation and reminders.

The platform needs one OAuth app per provider (set once, used by every customer):

| Setting | Where to get it |
|---|---|
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | Google Cloud Console → APIs & Services: enable the Google Calendar API, configure the OAuth consent screen (scopes `calendar.events`, `calendar.freebusy`, `openid`, `email`), create an OAuth client of type *Web application*. |
| `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET` | Microsoft Entra admin center → App registrations: new registration for *accounts in any organizational directory and personal Microsoft accounts*, add a *Web* platform, create a client secret, add delegated Graph permissions `Calendars.ReadWrite`, `User.Read`, `offline_access`. |
| `MICROSOFT_OAUTH_TENANT` | Optional; default `common` (any account). Use your tenant ID to allow only your organization. |
| `CALENDAR_TOKEN_KEY` | Optional Fernet key for encrypting calendar tokens; derived from `AUTH_SECRET` when not set. |

Redirect URIs to register (the Meetings page shows them too):

- Google: `<MARKETINGIQ_PUBLIC_URL>/api/v1/calendar/oauth/google/callback`
- Microsoft: `<MARKETINGIQ_PUBLIC_URL>/api/v1/calendar/oauth/microsoft/callback`

Google keeps an app in *Testing* status to listed test users and expires their access after
7 days; publish the consent screen (*In production*) for lasting connections. Calendar scopes are
"sensitive", so Google shows an "unverified app" notice until the app passes verification.
Changing the domain means adding the new redirect URIs in both consoles.

## Verification

After cPanel reports the application as started and the database schema is current, verify:

```text
https://marketingiq.barmageyat.net/health/live
https://marketingiq.barmageyat.net/health/ready
```

Both should return HTTP 200, and `/` should load the sign-in page. Production `/docs` should
return 404.

The production security headers should still be present through Passenger because they are emitted
by the underlying FastAPI application.

## Native ASGI alternative

Where the host provides a persistent ASGI process, the preferred native entrypoint remains:

```bash
uvicorn 'marketingiq.api.production:create_production_app' --factory
```

The Passenger adapter exists specifically for WSGI-only shared-hosting environments.

## Product name, domain and homepage

The public homepage is served at `/` and the signed-in app at `/app` (old `/#/...` links are
forwarded). The product's identity comes from settings, so renaming the product or moving it to
its own domain needs no code change. Add any of these in cPanel "Setup Python App", then Restart:

| Setting | Default | Used for |
|---|---|---|
| `APP_NAME` | `MarketingIQ` | Name on the homepage, sign-in, sidebar and page titles |
| `APP_TAGLINE` | `The outbound agent that does its homework` | Page title and footer |
| `APP_OWNER` | `Barmageyat` | "A product of …" and the copyright line |
| `APP_OWNER_URL` | `https://barmageyat.net` | Owner link in the footer |
| `APP_CONTACT_URL` | `https://barmageyat.net/get-in-touch/` | "Request access" buttons (`https://` or `mailto:`) |
| `APP_PRIVACY_URL` | `https://barmageyat.net/privacy/` | Privacy link in the footer |
| `MARKETINGIQ_PUBLIC_URL` | — | The public address; also used in unsubscribe links |

When moving to a new domain: point the domain at the app in cPanel, update
`MARKETINGIQ_PUBLIC_URL` (unsubscribe links in emails already sent keep working only while the
old address still reaches the app, so keep the old subdomain pointing here or redirecting).
