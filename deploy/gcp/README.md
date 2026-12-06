# \$0/mo 24/7 Hosting on Google Cloud Always Free (`e2-micro`)

This setup runs **ShareLok** (`Dockerfile` + persistent SQLite + automatic HTTPS via Caddy) 24/7 on Google Cloud's **Always Free** tier for **\$0/month**.

---

## Step 1: Create the Always Free VM in GCP Console
Open https://console.cloud.google.com/compute/instancesAdd and match these **exact** settings so billing stays **\$0**:

1. **Name**: `sharelok-bot`
2. **Region** *(CRITICAL — only these 3 regions are Always Free!)*:
   - `us-west1` (Oregon), **`us-central1` (Iowa)**, or `us-east1` (South Carolina)
3. **Machine configuration**:
   - Series: **E2** → Machine type: **`e2-micro`** (2 vCPU shared, 1 GB RAM)
4. **OS and Storage** *(CRITICAL — click Change!)*:
   - OS: **Ubuntu 24.04 LTS** (or Debian 12)
   - Boot disk type: **Standard persistent disk** *(NOT Balanced or SSD — only Standard PD up to 30 GB is Always Free!)*
   - Size: **30 GB**
5. **Networking / Firewall**:
   - Check **Allow HTTP traffic** (`80`)
   - Check **Allow HTTPS traffic** (`443`)
6. Click **Create**.

---

## Step 2: Run the 1-Command Bootstrap Inside VM SSH
Click **SSH** next to `sharelok-bot` in GCP Console, then run:

```bash
curl -fsSL https://raw.githubusercontent.com/gzviolet21/freshgrad-agent/main/deploy/gcp/setup_e2_micro.sh | bash
```

This automatically adds a **2 GB swapfile** (so `pymupdf` builds smoothly on 1 GB RAM), installs Docker, creates `/var/lib/freshgrad` for persistent SQLite storage, and clones the repo.

---

## Step 3: Paste Your Environment Variables from Railway
The bootstrap script prints your free automatic HTTPS domain (`<ip-with-dashes>.sslip.io`). Copy your Railway Variables into `~/freshgrad-agent/.env`:

```bash
nano ~/freshgrad-agent/.env
```

```env
TELEGRAM_BOT_TOKEN=...
GEMINI_API_KEY=...
RAPIDAPI_KEY=...
ADMIN_API_TOKEN=...
FANTASTIC_JOBS_API_KEY=...
JOOBLE_API_KEY=...
PUBLIC_BASE_URL=https://<your-ip-with-dashes>.sslip.io
DATABASE_PATH=/data/freshgrad.db
```

Save (`Ctrl+O`, `Enter`, `Ctrl+X`), then make it readable by you only:

```bash
chmod 600 ~/freshgrad-agent/.env
```

---

## Step 4: Start ShareLok (With Automatic Free HTTPS)
```bash
cd ~/freshgrad-agent/deploy/gcp
APP_DOMAIN=<your-ip-with-dashes>.sslip.io sudo -E docker compose up -d --build
```

Verify:
```bash
curl https://<your-ip-with-dashes>.sslip.io/health
```

> **Important**: Once GCP returns `{"status":"ok","telegram_configured":true}`, **pause/stop your Railway service** — Telegram only allows one active polling instance per bot token.

---

## Updating ShareLok Later

### Automatic (recommended)
Run once: `bash ~/freshgrad-agent/deploy/gcp/install_auto_deploy.sh`. Every 2 minutes it checks `origin/main`, and for a new commit it:

1. builds the commit as image `sharelok-app:<sha>` from a clean export (the checkout isn't touched yet),
2. runs the test suite inside that image (offline, no `.env`),
3. moves the checkout forward and starts the new image, waiting for the `/health` healthcheck,
4. if the new container never gets healthy, starts the previous image again and moves the checkout back.

A failed build, test run or healthcheck leaves the old version running and is retried after 30 minutes (or as soon as a newer commit lands). The last 3 images are kept for rollback. It also installs a daily 03:00 UTC SQLite backup to `~/sharelok-backups` (7 days, owner-only files).

```bash
tail -n 30 ~/sharelok-deploy.log      # deploy history, test output, rollbacks
```

### Manual
`APP_DOMAIN` must be set on every `docker compose up`, or Caddy falls back to plain HTTP on `:80` and HTTPS breaks. This reads it from `PUBLIC_BASE_URL` in `.env`:

```bash
cd ~/freshgrad-agent && git pull --ff-only origin main
APP_DOMAIN="$(grep '^PUBLIC_BASE_URL=' .env | tail -n 1 | cut -d= -f2- | tr -d "\"'" | sed -E 's#^https?://##; s#/.*$##')"
cd deploy/gcp && APP_DOMAIN="$APP_DOMAIN" docker compose up -d --build --wait
```

### Manual rollback
```bash
docker images sharelok-app                 # pick a previous <tag>
cd ~/freshgrad-agent/deploy/gcp
APP_DOMAIN=<your-ip-with-dashes>.sslip.io SHARELOK_TAG=<tag> docker compose up -d --no-build --wait
```

### One-time permission fix for VMs set up before Dec 2026
```bash
chmod 600 ~/freshgrad-agent/.env
chmod 700 ~/sharelok-backups && chmod 600 ~/sharelok-backups/*.db
sudo chown root:root /var/lib/freshgrad && sudo chmod 700 /var/lib/freshgrad
bash ~/freshgrad-agent/deploy/gcp/install_auto_deploy.sh   # re-installs the backup cron with docker cp
```

Check live logs anytime:
```bash
docker logs -f sharelok-app --tail 100
```
