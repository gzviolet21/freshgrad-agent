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

Save (`Ctrl+O`, `Enter`, `Ctrl+X`).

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

## Updating ShareLok Later (1 Command)
Whenever you push new commits to `main` (from Antigravity or Claude Code):

```bash
cd ~/freshgrad-agent && git pull origin main && cd deploy/gcp && sudo -E docker compose up -d --build
```

Check live logs anytime:
```bash
sudo docker logs -f sharelok-app --tail 100
```
