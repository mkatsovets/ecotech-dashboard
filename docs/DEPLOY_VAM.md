# Deploying to V/AM (custom Docker container)

The app is one container: FastAPI + static page, SQLite on a persistent volume.
Image: built by GitHub Actions on every push to `main`, published to Docker Hub.

## 1. One-time: put the code on GitHub and get an image on Docker Hub

1. Docker Hub: create an access token (Account settings -> Security -> New access token,
   scope Read & Write). Nothing else is needed there: the repository is created by the first push.
2. Create an empty **private** repository on GitHub (for example `ecotech-dashboard`), no README.
3. In it: Settings -> Secrets and variables -> Actions -> add `DOCKERHUB_USERNAME` (your Docker Hub login)
   and `DOCKERHUB_TOKEN` (the token from step 1).
4. Push this project:
   ```powershell
   git remote add origin https://github.com/<owner>/ecotech-dashboard.git
   git push -u origin main
   ```
5. The `docker` workflow (Actions tab) runs the tests and publishes
   `docker.io/<DOCKERHUB_USERNAME>/ecotech-dashboard:latest`.
6. On Docker Hub make the repository **public** (a free account has one private repository;
   if you keep it private, add the registry credentials in V/AM). The image holds only code,
   configuration and the cooperative's report data, no secrets.

## 2. Create the environment in V/AM

1. **New environment -> Docker** tab -> **Select image** -> Docker Hub,
   image `<DOCKERHUB_USERNAME>/ecotech-dashboard`, tag `latest`.
2. **Volumes:** mount a volume on `/data` (this is where `ecotech.db` is stored; without it the
   database is lost on every redeploy).
3. **Variables** (container layer settings -> Variables; never put them in the image or the repository):
   - `ADMIN_PASSWORD`: password of the admin page `/admin` (user `admin`). Without it the admin
     side is disabled (503). Use a long random password.
   - `ANTHROPIC_API_KEY`: key for reading infographics with Claude. Optional: without it the
     admin form works, only the "recognise image" button is off.
   - `PORT=80` is the default in the image.
4. **Resources:** 1 node, ~256 MB RAM / 1 cloudlet range is enough.
5. **Public access:** the container listens on port 80, which is where the platform's shared load
   balancer sends HTTP, so the environment URL works as is. For a custom domain / HTTPS use the
   Let's Encrypt add-on or an NGINX load balancer layer in front.
6. Open the environment URL: the page must load and `/healthz` must return `{"status":"ok"}`.

### Troubleshooting

- *502 and `ps aux | grep uvicorn` shows nothing*: the process did not start. The image starts via
  `/app/start.sh` (not `sh -c "..."`, whose quoting the platform can break). Check `run.log` /
  `launcher.log` in the container log viewer, and run `cd /app && python -m uvicorn app.api:app --host 0.0.0.0 --port 80`
  in Web SSH to see the actual error.

- *502 "The server is not listening to the :80 port on its backend"*: the app listens on another
  port. Make sure the container variable `PORT` is `80` (older images had `8080`; edit the variable
  and restart the container) and look at the container log.
- *"The image is based on unsupported OS template for deploying it as a custom container"*:
  the base image must be built on an OS version the platform supports. The Dockerfile pins
  `python:3.12-slim-bookworm` (Debian 12) for this reason. If it is still refused, try
  `python:3.12-alpine` or deploy the same image on a **Docker Engine CE** node
  (the alternative the platform itself suggests).

## 3. Updating

Push to `main` -> wait for the green `docker` workflow -> in V/AM press **Redeploy** on the
container (tag `latest`). The volume with the database is kept.

## 4. Backup

Back up the `/data` volume (V/AM backup) or copy `/data/ecotech.db` periodically.
The database holds the FX cache and, once the admin side exists, every report entered through it.

## Admin side

Open `https://<your-env>/admin`: a login page asks for the password (`ADMIN_PASSWORD`; the login field is fixed to `admin`).
A successful login keeps you signed in for 12 hours (HttpOnly cookie); "Вийти" ends the session, and changing
`ADMIN_PASSWORD` signs everybody out. After 8 wrong passwords from one address login is blocked for 10 minutes. There you can:
add or edit a final report (type it, or upload the infographic and let Claude fill the form, then
check and save), paste the company's monthly chat messages, record UkrEnergo debt repayments,
and see the change log. Uploaded infographics are kept in `/data/uploads` as an audit trail.
Always use HTTPS for `/admin` (the password travels with every request).

Rows changed in the admin are never overwritten by the seed file, and rows deleted there do
not come back after a restart. The seed (`data/seed/eti1.yaml`, inside the image) only fills
what the admin has not touched.

## Known limits

- SQLite means exactly one running instance (do not scale horizontally).
- The page loads Plotly from the jsDelivr CDN; the browsers of the viewers need internet access.

## Analytics, ads, donation (optional)

Container variables (all off unless set; Google scripts load only after the visitor accepts the banner):
- `GA_ID`: Google Analytics 4 measurement id (`G-XXXXXXXXXX`).
- `ADSENSE_CLIENT`: AdSense publisher id (`ca-pub-...`); also serves `/ads.txt`. Without `ADSENSE_SLOT` AdSense auto ads are used.
- `ADSENSE_SLOT`: id of a display ad unit placed above the footer.
- `DONATE_URL`: donation link (default: the Monobank jar). The "Підтримати автора" button is always shown.
AdSense usually needs your own domain (not a `*.jelastic.com` one) and an approved site.

All of these variables are declared empty in the image (`ENV ... =""`), so V/AM lists them under Variables
after the first deploy: just fill in the values. Empty means the feature is off. A variable already
created by hand keeps its value.

`CONSENT_MODE`: empty = our own cookie banner (default). `google` = no own banner; set up Google's consent
message in AdSense (Privacy & messaging, EEA/UK only) and tags stay denied for EEA/UK until the visitor answers.
Switch only after AdSense has approved the site.

## Export, Telegram channel, social card

- **Export:** the small "Excel" button next to each table heading downloads one workbook with all tables
  (the same file every time); the sheet of the table whose button was pressed opens first. It uses the
  amount/share/date currently set on the page. Nothing to configure.
- **Telegram bot (optional, off while `TELEGRAM_BOT_TOKEN` is empty):** people press Start in the bot and get a
  message when you publish a new report. Setup: create a bot with @BotFather, set `TELEGRAM_BOT_TOKEN`,
  `TELEGRAM_BOT_USERNAME` (without @) and `PUBLIC_URL` (must be https), restart. On start the app registers its
  webhook (`/telegram/webhook`, protected by a secret derived from the token); `/admin` section 4 shows the
  subscriber count and webhook state and has a "connect webhook" button to retry. The site button
  "Сповіщати про нові звіти" appears only when the token and the username are both set. In `/admin` pick what to announce: a
  **final report** of the company (quarter or several months; the text also says when a quarter is locked) or a
  **month from the chat** (preliminary figures; reconciled months are worded differently). Both texts add the
  forecast of the next payout. Check the text, press "Надіслати підписникам" (confirmation, written to the audit log). Only the numeric chat id is
  stored (table `subscribers`); it is deleted on /stop or when the user blocks the bot. Messages are sent one by one
  (about 20 per second), so a few hundred subscribers take seconds.
- **Social card:** `PUBLIC_URL` (for example `https://ecotech-dashboard.pp.ua`) is used in the Open Graph tags and
  in the link inside the Telegram message; without it the address of the request is used. The picture is
  `app/static/og.png`, regenerate with `tools/make_og_image.py` (needs Pillow, not a runtime dependency).

## Content pages and AdSense review

The site serves static, server-rendered pages `/about`, `/how-it-works`, `/faq`, `/privacy` and `/sitemap.xml`
(numbers in the text come from `config/projects/*.yaml`). With `CONSENT_MODE=google` the AdSense script is a
static tag in `<head>` (after the consent defaults), so the AdSense crawler finds it in the page source.
After deploying: AdSense -> Sites -> the site -> "Request review".
