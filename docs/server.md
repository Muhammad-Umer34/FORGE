# Running the builder on a server

Postponed: the AWS step was put off, so nothing in `infra/` has been run. This is the list to work through when a
server exists.

1. A machine with Docker. Install gVisor (`runsc`) and set `BUILDER_SITE_RUNTIME=runsc`.
2. Two names that point at it: one for the studio (`BUILDER_DOMAIN`) and a wildcard for previews
   (`*.BUILDER_PREVIEW_DOMAIN`). sslip.io gives both for free: `studio.<ip>.sslip.io` and `<ip>.sslip.io`.
3. `.env` with the model key, `BUILDER_INVITE_CODE`, `BUILDER_TEAM_EMAILS`, both domains, and the `SMTP_` settings
   (email confirmation and password reset).
4. `docker build -t builder-site:latest templates/react`, then
   `docker compose -f infra/docker-compose.yml --env-file .env up -d --build`.

Check before strangers use it:

- The API sees each visitor's own address and not the proxy's. Otherwise five wrong passwords from anyone lock that
  account for everyone (B-032).
- HTTPS. The compose file serves plain HTTP; add Traefik's Let's Encrypt resolver and set the cookie to secure
  (it turns on by itself when `BUILDER_WEB_ORIGIN` starts with https).
- The Docker sandbox has only unit tests behind it. Build one site with `BUILDER_SANDBOX=docker` and read the log.
- The previews read `dist/` from the API's data volume. With the Docker sandbox the build output is inside the site's
  container, so copy `dist/` out after the final build (one `docker cp` in `lib/queue/worker.py`).
- The egress proxy's allow-list (`infra/squid.conf`): npm only. Add the Supabase host when Phase 2 goes live.
- Move the database to Postgres (`lib/db.py` says how) if more than a handful of people use it at once.
- Stopping the machine keeps everything as long as the `data` volume is kept.
