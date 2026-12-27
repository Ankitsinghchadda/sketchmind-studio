# SketchMind Studio — Local & Free Cloud Deployment Guide

## 1. Run Locally on Your Mac (₹0 Fixed Cost)
```bash
cd sketchmind-studio
chmod +x start-local.sh
./start-local.sh
```
Open **http://localhost:5173**. The backend runs at **http://127.0.0.1:8000**.

## 2. Modal Serverless GPUs ($30/mo Free Credits, ₹0 Idle Storage < 1 TiB)
- **Primary (default):** LTX-2.5 22B distilled (`native 1080p @ 24fps + audio`, no local enhancer needed):
  ```bash
  modal deploy gpu-worker/modal_ltx25_worker.py
  ```
  Set the printed URL in `backend/.env` as `MODAL_LTX25_ENDPOINT_URL`.
- **Backup (₹0 idle):** Wan 2.2 14B (`modal_wan22_worker.py`) remains available as `MODAL_ENDPOINT_URL`.
- Both workers scale to `0` GPUs when idle (`scaledown_window=20s` on LTX-2.5).

## 3. Free 24/7 Cloud Deploy — Oracle Cloud Always Free ARM VM + Caddy HTTPS
Recommended for **2–3 users** (up to 4 ARM OCPUs, 24 GB RAM, 200 GB permanent disk, 10 TB/mo egress — ₹0/month forever).

1. Provision an **Ubuntu 24.04 ARM (VM.Standard.A1.Flex)** instance and open TCP ports `80` and `443` in your VCN Security List and VM firewall.
2. Point a DNS `A` record (e.g. `studio.yourdomain.com`) at the VM's public IP (or use `<ip>.nip.io` while testing).
3. Install Docker & Docker Compose, copy this repo to the VM, and configure `backend/.env` from `backend/.env.example`:
   - `STUDIO_PASSWORD=<strong shared password>` (protects `/api/*` and `/media/*` with an `HttpOnly` cookie session)
   - `LOCK_SETTINGS=true` (hides Settings & API Keys in the UI and blocks `POST /api/settings` so only `.env` changes them)
   - `MONTHLY_BUDGET_USD=30` (hard stop before exceeding your budget)
   - `APP_ORIGINS=https://studio.yourdomain.com`
   - `GEMINI_API_KEY`, `MODAL_LTX25_ENDPOINT_URL`, `MODAL_AUTH_TOKEN`
4. Launch with automatic Let's Encrypt HTTPS:
   ```bash
   STUDIO_DOMAIN=studio.yourdomain.com docker compose --profile https up -d --build
   ```
5. Verify health: `curl https://studio.yourdomain.com/api/health`.

## 4. Instant 5-Minute Free Share — Cloudflare Tunnel on Your Mac
If you want 1–2 friends testing immediately with zero VM setup (runs while your Mac is awake):
```bash
# Build frontend once and run backend serving it, OR tunnel localhost:5173
brew install cloudflared
cloudflared tunnel --url http://127.0.0.1:8080
```
Make sure `STUDIO_PASSWORD` is set in `backend/.env` before sharing the public `trycloudflare.com` URL.
